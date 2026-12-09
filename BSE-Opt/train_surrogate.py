#!/usr/bin/env python3
"""
BSE Surrogate Model - train a predictive model from Optimization Sampler results
=================================================================================

Trains a predictive (surrogate) model that maps the Sample Parameters of an optimization study (e.g. span,
width, depth, f'c, loads) to the optimized geometric variables, and saves it as a .bsemodel.json file that
the Grasshopper "Predictive Model" component (Beam Shape Explorer > Optimization) evaluates directly.

The model file contains:
  * an ensemble of neural networks (scikit-learn MLPRegressor) for the variables; the spread of the ensemble is
    reported as the uncertainty of each prediction
  * a neural network for the total cost (objective), trained on log(cost)
  * a neural network classifier for the probability that a feasible design exists, trained on all runs
  * the input/output scaling, the variable bounds (slider Min/Max), the training range of every parameter, and
    the cross-validated accuracy (R^2) of every output

Usage:
    python BSE-Opt/train_surrogate.py results.csv --out beam.bsemodel.json

Several result files can be combined (they must have the same columns). The bounds are read from the study's
.meta.json next to the first CSV, if it exists, otherwise from the data. Requires numpy, pandas and scikit-learn.

With --plots DIR it also saves training-statistics figures (accuracy, predicted vs optimized, learning curves,
training curves, feasibility) and a diagram of the model's networks as PNG files in DIR; this needs matplotlib.
A diagram of an existing model file can be drawn with: python BSE-Opt/surrogate_plots.py model.bsemodel.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
import warnings

import numpy as np

try:
    import pandas as pd
    from sklearn.model_selection import KFold
    from sklearn.neural_network import MLPClassifier, MLPRegressor
    from sklearn.metrics import r2_score, roc_auc_score
except ImportError as err:  # pragma: no cover
    raise SystemExit(f"{err}. Install the training requirements: python -m pip install numpy pandas scikit-learn")

FORMAT = "bse-surrogate"
FORMAT_VERSION = 1


# ============================================================================ data


def load_results(paths):
    frames = [pd.read_csv(p) for p in paths]
    cols = list(frames[0].columns)
    for p, f in zip(paths[1:], frames[1:]):
        if list(f.columns) != cols:
            raise SystemExit(f"{p} has different columns than {paths[0]}; only results of the same study can be combined.")
    return pd.concat(frames, ignore_index=True)


def load_bounds(meta_path):
    """Slider bounds {name: (lo, hi)} from a results or plan .meta.json."""
    if not meta_path or not os.path.exists(meta_path):
        return {}, {}
    with open(meta_path, encoding="utf-8") as fh:
        meta = json.load(fh)

    def bounds(items):
        out = {}
        for d in items or []:
            lo = d.get("lo", d.get("min")); hi = d.get("hi", d.get("max"))
            if lo is not None and hi is not None:
                out[d["name"]] = (float(min(lo, hi)), float(max(lo, hi)))
        return out
    return bounds(meta.get("parameters")), bounds(meta.get("variables"))


# ============================================================================ scaling


class TargetTransform:
    """value -> (log if positive and wide-ranging) -> scaled to [0, 1] by the variable bounds."""

    def __init__(self, names, data, bounds, log_mode="auto"):
        self.names = names
        self.log, self.lo, self.hi = [], [], []
        for j, name in enumerate(names):
            col = data[:, j]
            lo, hi = bounds.get(name, (float(np.min(col)), float(np.max(col))))
            use_log = False
            if log_mode == "auto":
                use_log = lo > 0 and hi / lo >= 20
            elif log_mode == "all":
                use_log = lo > 0
            if use_log:
                lo, hi = math.log(lo), math.log(hi)
            if hi - lo <= 0:
                hi = lo + 1.0
            self.log.append(use_log); self.lo.append(lo); self.hi.append(hi)
        self.lo = np.array(self.lo); self.hi = np.array(self.hi); self.log = np.array(self.log)

    def forward(self, y):
        t = np.where(self.log, np.log(np.maximum(y, 1e-300)), y)
        return (t - self.lo) / (self.hi - self.lo)

    def inverse(self, z):
        t = self.lo + np.clip(z, 0.0, 1.0) * (self.hi - self.lo)
        return np.where(self.log, np.exp(t), t)

    def to_json(self):
        return [{"name": n, "log": bool(l), "lo": float(a), "hi": float(b)}
                for n, l, a, b in zip(self.names, self.log, self.lo, self.hi)]


def standardizer(a):
    mean = a.mean(axis=0)
    scale = a.std(axis=0)
    scale = np.where(scale > 0, scale, 1.0)
    return mean, scale


# ============================================================================ networks


def export_mlp(model):
    """Weights of a fitted scikit-learn MLP as JSON-friendly lists (row = input, column = unit)."""
    layers = []
    n = len(model.coefs_)
    for i, (w, b) in enumerate(zip(model.coefs_, model.intercepts_)):
        act = model.activation if i < n - 1 else model.out_activation_
        layers.append({"weights": w.tolist(), "biases": b.tolist(), "activation": act})
    return {"layers": layers}


def forward_mlp(net, x):
    """Same evaluation as the Grasshopper component (used to check the export)."""
    a = x
    for layer in net["layers"]:
        a = a @ np.array(layer["weights"]) + np.array(layer["biases"])
        act = layer["activation"]
        if act == "relu":
            a = np.maximum(a, 0)
        elif act == "tanh":
            a = np.tanh(a)
        elif act == "logistic":
            a = 1 / (1 + np.exp(-a))
    return a


def regressor(hidden, seed, alpha):
    return MLPRegressor(hidden_layer_sizes=hidden, activation="relu", alpha=alpha, learning_rate_init=1e-3,
                        max_iter=3000, early_stopping=True, n_iter_no_change=30, random_state=seed)


# ============================================================================ main


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Train a BSE predictive model (.bsemodel.json) from Optimization Sampler results.",
                                 formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    ap.add_argument("results", nargs="+", help="results CSV file(s) from bse_optimization_sampler.py")
    ap.add_argument("--out", default=None, help="model file to write (default: <first CSV>.bsemodel.json)")
    ap.add_argument("--meta", default=None, help="study .meta.json with the slider bounds (default: next to the first CSV)")
    ap.add_argument("--ensemble", type=int, default=5, help="number of networks in the variable ensemble")
    ap.add_argument("--hidden", default="128,128,64", help="hidden layer sizes")
    ap.add_argument("--alpha", type=float, default=1e-3, help="L2 regularization")
    ap.add_argument("--log", choices=["auto", "none", "all"], default="auto",
                    help="log-transform positive variables: auto = those spanning a factor of 20 or more (e.g. As)")
    ap.add_argument("--cv-folds", type=int, default=5, help="folds for the cross-validated accuracy report (0 = skip)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--plots", default=None, metavar="DIR",
                    help="also save training-statistics figures (PNG) in this folder (needs matplotlib)")
    ap.add_argument("--no-learning-curve", action="store_true",
                    help="with --plots: skip the learning curve, which trains extra networks on subsets of the runs")
    args = ap.parse_args(argv)
    if args.plots:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import importlib.util
        if importlib.util.find_spec("matplotlib") is None:  # fail before the long training, not after
            raise SystemExit("--plots needs matplotlib: python -m pip install matplotlib")
    warnings.filterwarnings("ignore")
    hidden = tuple(int(v) for v in args.hidden.split(",") if v.strip())
    t0 = time.time()

    df = load_results(args.results)
    P = [c for c in df.columns if c.startswith("param:")]
    X = [c for c in df.columns if c.startswith("x:")]
    if not P:
        raise SystemExit("The results have no param: columns. A predictive model needs Sample Parameters as inputs.")
    if not X:
        raise SystemExit("The results have no x: columns (variables).")
    pnames = [c[len("param:"):] for c in P]
    xnames = [c[len("x:"):] for c in X]

    meta_path = args.meta or os.path.splitext(args.results[0])[0] + ".meta.json"
    pbounds, xbounds = load_bounds(meta_path)
    print(f"Loaded {len(df)} runs from {len(args.results)} file(s); bounds from "
          f"{meta_path if pbounds or xbounds else 'the data (no .meta.json found)'}")

    feasible = (df["feasible"] == 1).to_numpy(copy=True) if "feasible" in df else np.ones(len(df), bool)
    if "gh_errors" in df:
        feasible = feasible & df["gh_errors"].fillna("").astype(str).str.strip().eq("").to_numpy()
    finite_params = np.isfinite(df[P].values.astype(float)).all(axis=1)
    df_all = df[finite_params]
    F = df[feasible & np.isfinite(df[P + X].values.astype(float)).all(axis=1)].reset_index(drop=True)
    print(f"  {len(F)} feasible run(s) for the variable and cost models; {len(df_all)} run(s) for the feasibility model")
    if len(F) < 20:
        raise SystemExit("Too few feasible runs to train a model (at least 20 needed).")

    A = F[P].values.astype(float)
    mean, scale = standardizer(A)
    As = (A - mean) / scale
    tt = TargetTransform(xnames, F[X].values.astype(float), {n: xbounds[n] for n in xnames if n in xbounds}, args.log)
    Z = tt.forward(F[X].values.astype(float))

    # ---- cross-validated accuracy (one network per fold, the same settings as the final ensemble members)
    cv = {}
    Yhat = None
    if args.cv_folds >= 2:
        pred = np.zeros_like(Z)
        for k, (tr, te) in enumerate(KFold(args.cv_folds, shuffle=True, random_state=args.seed).split(As)):
            pred[te] = regressor(hidden, args.seed + k, args.alpha).fit(As[tr], Z[tr]).predict(As[te])
        Yhat = tt.inverse(pred)
        Y = F[X].values
        cv = {n: float(r2_score(Y[:, j], Yhat[:, j])) for j, n in enumerate(xnames)}
        print("  cross-validated R^2: " + ", ".join(f"{n} {v:.2f}" for n, v in cv.items()))

    # ---- final models
    members, fitted = [], []
    for k in range(max(1, args.ensemble)):
        net = regressor(hidden, args.seed + 100 + k, args.alpha).fit(As, Z)
        fitted.append(net)
        members.append(export_mlp(net))
        print(f"  trained ensemble member {k + 1}/{args.ensemble}", flush=True)

    objective = None
    cv_obj = None
    if "objective" in F and (F["objective"] > 0).all():
        yo = np.log(F["objective"].values.astype(float))
        omean, oscale = float(yo.mean()), float(yo.std() or 1.0)
        if args.cv_folds >= 2:
            po = np.zeros_like(yo)
            for k, (tr, te) in enumerate(KFold(args.cv_folds, shuffle=True, random_state=args.seed).split(As)):
                po[te] = regressor(hidden, args.seed + 50 + k, args.alpha).fit(As[tr], (yo[tr] - omean) / oscale).predict(As[te]) * oscale + omean
            cv_obj = float(r2_score(yo, po))
            print(f"  objective (log cost) cross-validated R^2: {cv_obj:.2f}")
        net = regressor(hidden, args.seed + 200, args.alpha).fit(As, (yo - omean) / oscale)
        objective = {"network": export_mlp(net), "log": True, "mean": omean, "scale": oscale, "cv_r2": cv_obj}

    feasibility = None
    auc, pf = None, None
    yf = feasible[finite_params]
    if 0 < yf.sum() < len(yf):
        Af = (df_all[P].values.astype(float) - mean) / scale
        if args.cv_folds >= 2:
            pf = np.zeros(len(yf))
            for k, (tr, te) in enumerate(KFold(args.cv_folds, shuffle=True, random_state=args.seed).split(Af)):
                c = MLPClassifier(hidden_layer_sizes=(64, 64), alpha=1e-3, max_iter=2000, early_stopping=True, random_state=args.seed + k)
                pf[te] = c.fit(Af[tr], yf[tr]).predict_proba(Af[te])[:, 1]
            auc = float(roc_auc_score(yf, pf))
            print(f"  feasibility cross-validated AUC: {auc:.3f}")
        clf = MLPClassifier(hidden_layer_sizes=(64, 64), alpha=1e-3, max_iter=2000, early_stopping=True, random_state=args.seed + 300).fit(Af, yf)
        feasibility = {"network": export_mlp(clf), "cv_auc": auc}

    model = {
        "format": FORMAT,
        "version": FORMAT_VERSION,
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": [os.path.abspath(p) for p in args.results],
        "training_runs": int(len(F)),
        "parameters": [{"name": n, "mean": float(m), "scale": float(s),
                        "train_min": float(A[:, j].min()), "train_max": float(A[:, j].max()),
                        "lo": pbounds.get(n, (None, None))[0], "hi": pbounds.get(n, (None, None))[1]}
                       for j, (n, m, s) in enumerate(zip(pnames, mean, scale))],
        "variables": tt.to_json(),
        "variable_cv_r2": cv,
        "ensemble": members,
        "objective": objective,
        "feasibility": feasibility,
        "settings": {"hidden": list(hidden), "alpha": args.alpha, "ensemble": args.ensemble, "log": args.log},
    }

    # ---- check that the exported weights reproduce scikit-learn's predictions
    for net, m in zip(fitted, members):
        err = np.max(np.abs(forward_mlp(m, As[:200]) - net.predict(As[:200]).reshape(-1, len(xnames))))
        if err > 1e-9:
            raise SystemExit(f"Internal error: the exported network does not reproduce scikit-learn ({err:.2e}).")
    out = args.out or os.path.splitext(args.results[0])[0] + ".bsemodel.json"
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(model, fh, separators=(",", ":"))
    print(f"Wrote {os.path.abspath(out)} ({os.path.getsize(out) / 1e6:.1f} MB) in {time.time() - t0:.0f} s")

    if args.plots:
        from surrogate_plots import make_plots
        r2 = dict(cv)
        if cv_obj is not None:
            r2["cost (log)"] = cv_obj
        stats = {
            "n_runs": len(F), "names": xnames, "pnames": pnames, "r2": r2, "auc": auc,
            "Y": F[X].values.astype(float), "Yhat": Yhat, "log_axes": list(tt.log), "nets": fitted, "patience": 30,
            "feas_params": df_all[P].values.astype(float) if pf is not None else None,
            "feas_labels": yf if pf is not None else None, "feas_prob": pf,
            "model": model,
        }
        if not args.no_learning_curve and len(F) >= 100:
            stats["learning"] = learning_curve(As, Z, tt, F[X].values.astype(float), xnames,
                                               np.log(F["objective"].values) if objective else None, hidden, args.alpha, args.seed)
        written = make_plots(args.plots, stats)
        print(f"Saved {len(written)} figure(s) in {os.path.abspath(args.plots)}: " + ", ".join(written))
    return 0


def learning_curve(As, Z, tt, Y, names, log_cost, hidden, alpha, seed, splits=2):
    """Held-out R^2 for growing training subsets (a fixed 20% test set per split)."""
    n = len(As)
    n_test = max(20, n // 5)
    pool = n - n_test
    sizes = sorted(set(int(round(v)) for v in np.geomspace(min(150, pool // 8), pool, 6)))
    curves = {k: np.zeros(len(sizes)) for k in names + (["cost"] if log_cost is not None else [])}
    print(f"  learning curve: {len(sizes)} training sizes x {splits} split(s)", flush=True)
    for s in range(splits):
        idx = np.random.default_rng(seed + s).permutation(n)
        te, rest = idx[:n_test], idx[n_test:]
        for i, size in enumerate(sizes):
            tr = rest[:size]
            pred = tt.inverse(regressor(hidden, seed + 400 + s, alpha).fit(As[tr], Z[tr]).predict(As[te]).reshape(len(te), -1))
            for j, name in enumerate(names):
                curves[name][i] += r2_score(Y[te, j], pred[:, j]) / splits
            if log_cost is not None:
                m, sd = log_cost[tr].mean(), log_cost[tr].std() or 1.0
                po = regressor(hidden, seed + 500 + s, alpha).fit(As[tr], (log_cost[tr] - m) / sd).predict(As[te]) * sd + m
                curves["cost"][i] += r2_score(log_cost[te], po) / splits
    return {"sizes": sizes, "curves": {k: v.tolist() for k, v in curves.items()}}


if __name__ == "__main__":
    sys.exit(main())
