"""
Training-statistics plots for train_surrogate.py (--plots DIR). Requires matplotlib.

Writes five PNG figures:
  1_accuracy.png               cross-validated R^2 of every output (and the feasibility AUC)
  2_predicted_vs_optimized.png cross-validated prediction vs optimized value, one panel per variable
  3_learning_curves.png        held-out R^2 vs number of training runs, with a rough projection
  4_training_curves.png        training loss and early-stopping validation score of the ensemble networks
  5_feasibility.png            predicted feasibility vs the most telling parameter, and the ROC curve
  6_model_diagram.png          diagram of the networks in the model file

The diagram can also be drawn for an existing model file, without retraining:

    python BSE-Opt/surrogate_plots.py study/beam.bsemodel.json --out study/beam_diagram.png
"""

from __future__ import annotations

import math
import os

import numpy as np

# reference palette (light mode) and chart tokens
SURF, TXT, TXT2, GRID, AX = "#ffffff", "#191919", "#666666", "#e8e8e8", "#bdbdbd"
BLUE, BLUE_L, ORANGE, REF = "#257de0", "#84b9f3", "#f47230", "#9c9c9c"
RED, NEUTRAL = "#ec4647", "#d9d9d9"   # diverging pair (weight sign) and its neutral midpoint


def _setup():
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError as err:
        raise SystemExit("--plots needs matplotlib: python -m pip install matplotlib") from err
    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 9, "text.color": TXT, "axes.labelcolor": TXT2, "axes.edgecolor": AX,
        "xtick.color": TXT2, "ytick.color": TXT2, "axes.facecolor": SURF, "figure.facecolor": SURF, "axes.grid": True,
        "grid.color": GRID, "grid.linewidth": 0.8, "axes.spines.top": False, "axes.spines.right": False,
        "axes.titlesize": 10, "axes.titleweight": "bold", "axes.titlecolor": TXT, "lines.linewidth": 1.6,
        "lines.solid_capstyle": "round", "lines.solid_joinstyle": "round", "savefig.dpi": 200, "axes.axisbelow": True})
    return plt


def _n(v):
    """Integer with a thin space as thousands separator, e.g. 2 437."""
    return f"{int(v):,}".replace(",", "\u2009")


def _title(fig, title, sub):
    fig.text(0.012, 0.985, title, fontsize=13, fontweight="bold", va="top", color=TXT)
    fig.text(0.012, 0.945, sub, fontsize=9, va="top", color=TXT2)


def _grid(n, cols):
    rows = max(1, math.ceil(n / cols))
    return rows, min(cols, n)


def accuracy(plt, out, r2, auc, n_runs):
    fig, ax = plt.subplots(figsize=(8, 0.42 * len(r2) + 1.8))
    fig.subplots_adjust(left=0.15, right=0.95, top=1 - 1.05 / (0.42 * len(r2) + 1.8), bottom=0.5 / (0.42 * len(r2) + 1.8) + 0.06)
    order = sorted(r2, key=r2.get)
    vals = [r2[k] for k in order]
    ax.barh(order, vals, color=BLUE, height=0.62, edgecolor=SURF, linewidth=1.5)
    for i, v in enumerate(vals):
        ax.text(max(v, 0) + 0.012, i, f"{v:.2f}", va="center", fontsize=8.5, color=TXT)
    ax.set_xlim(min(0, min(vals)) - 0.02, 1.0)
    ax.axvline(0, color=AX, lw=0.8)
    ax.set_xlabel("Cross-validated R²  (1.0 = perfect)")
    ax.grid(axis="y", visible=False)
    sub = f"Cross-validation on {_n(n_runs)} feasible runs, same network settings as the model file."
    if auc is not None:
        sub += f" Feasibility classifier: AUC = {auc:.3f}."
    _title(fig, "How well each output is predicted", sub)
    fig.savefig(os.path.join(out, "1_accuracy.png"))
    plt.close(fig)


def predicted_vs_optimized(plt, out, names, Y, Yhat, r2, log_axes):
    rows, cols = _grid(len(names), 3)
    fig, axs = plt.subplots(rows, cols, figsize=(3.4 * cols, 3.05 * rows + 0.6), squeeze=False)
    fig.subplots_adjust(left=0.07, right=0.98, top=1 - 0.85 / (3.05 * rows + 0.6), bottom=0.06, wspace=0.28, hspace=0.42)
    for j, n in enumerate(names):
        ax = axs.flat[j]
        y, yh = Y[:, j], Yhat[:, j]
        ax.scatter(y, yh, s=7, color=BLUE, alpha=0.28, linewidths=0)
        lo, hi = min(y.min(), yh.min()), max(y.max(), yh.max())
        ax.plot([lo, hi], [lo, hi], color=REF, lw=1, ls=(0, (4, 3)))
        if log_axes[j]:
            ax.set_xscale("log"); ax.set_yscale("log")
        ax.set_title(f"{n}   R² = {r2[n]:.2f}", loc="left")
        ax.set_xlabel("optimized (from the runs)", fontsize=8)
        ax.set_ylabel("predicted", fontsize=8)
    for ax in list(axs.flat)[len(names):]:
        ax.set_visible(False)
    sub = "Cross-validated predictions (each run predicted by a model that did not see it). Dashed line = perfect prediction."
    if any(log_axes):
        sub += " Log-transformed variables on log axes."
    _title(fig, "Predicted vs optimized value of each variable", sub)
    fig.savefig(os.path.join(out, "2_predicted_vs_optimized.png"))
    plt.close(fig)


def learning_curves(plt, out, sizes, curves, n_runs):
    from scipy.optimize import curve_fit
    names = list(curves)
    rows, cols = _grid(len(names), 5)
    fig, axs = plt.subplots(rows, cols, figsize=(2.4 * cols, 2.55 * rows + 0.8), sharey=True, squeeze=False)
    fig.subplots_adjust(left=0.06, right=0.985, top=1 - 0.95 / (2.55 * rows + 0.8), bottom=0.12 if rows > 1 else 0.2,
                        wspace=0.12, hspace=0.45)
    ns = np.array(sizes, float)
    far = 5 * ns[-1]
    model = lambda n, a, b, c: a - b * np.power(n, -c)
    lo = min(-0.15, min(min(v) for v in curves.values()) - 0.05)
    for ax, n in zip(axs.flat, names):
        v = np.array(curves[n])
        ax.plot(ns, v, color=BLUE, marker="o", ms=4.5, mec=SURF, mew=1.2, zorder=3)
        if len(ns) >= 4:
            try:
                p, _ = curve_fit(model, ns, v, p0=[v[-1] + 0.05, 1, 0.5], bounds=([-1, 0, 0.05], [1, 1e3, 2]), maxfev=20000)
                xx = np.geomspace(ns[-1], far, 40)
                ax.plot(xx, model(xx, *p), color=BLUE_L, ls=(0, (4, 3)), lw=1.6)
                ax.annotate(f"{model(far, *p):.2f}", (far, model(far, *p)), xytext=(-2, 6), textcoords="offset points",
                            ha="right", fontsize=8, color=TXT2)
            except Exception:
                pass
        ax.annotate(f"{v[-1]:.2f}", (ns[-1], v[-1]), xytext=(0, -13), textcoords="offset points", ha="center", fontsize=8, color=TXT)
        ax.set_xscale("log")
        ticks = [t for t in (10, 30, 100, 300, 1000, 3000, 10000, 30000, 100000) if ns[0] * 0.8 <= t <= far * 1.2]
        ax.set_xticks(ticks)
        ax.set_xticklabels([f"{t // 1000}k" if t >= 1000 else str(t) for t in ticks])
        ax.minorticks_off()
        ax.set_ylim(lo, 1.0)
        ax.set_title(n, loc="left")
    for ax in list(axs.flat)[len(names):]:
        ax.set_visible(False)
    for ax in axs[-1]:
        ax.set_xlabel("feasible training runs")
    for ax in axs[:, 0]:
        ax.set_ylabel("held-out R²")
    _title(fig, "Learning curves: accuracy vs number of training runs",
           f"Solid = measured on a fixed 20% held-out set. Dashed = fitted projection to {_n(far)} runs (rough). "
           f"This study has {_n(n_runs)} feasible runs.")
    fig.savefig(os.path.join(out, "3_learning_curves.png"))
    plt.close(fig)


def training_curves(plt, out, nets, patience):
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 4.2))
    fig.subplots_adjust(left=0.08, right=0.98, top=0.78, bottom=0.14, wspace=0.25)
    for net in nets:
        a1.plot(np.arange(1, len(net.loss_curve_) + 1), net.loss_curve_, color=BLUE, alpha=0.55, lw=1.3)
        vs = getattr(net, "validation_scores_", None)
        if vs:
            a2.plot(np.arange(1, len(vs) + 1), vs, color=BLUE, alpha=0.55, lw=1.3)
            b = int(np.argmax(vs))
            a2.plot(b + 1, vs[b], "o", color=BLUE, ms=5, mec=SURF, mew=1.2, zorder=3)
    a1.set_yscale("log")
    a1.set_title("Training loss", loc="left"); a1.set_xlabel("epoch"); a1.set_ylabel("loss (scaled squared error)")
    a2.set_title("Validation score (early-stopping hold-out)", loc="left"); a2.set_xlabel("epoch")
    a2.set_ylabel("R² on 10% hold-out, all variables")
    scores = [s for net in nets for s in (getattr(net, "validation_scores_", None) or [])]
    if scores:
        a2.set_ylim(max(0, min(scores) - 0.05), max(scores) + 0.03)
    a2.annotate("dot = best epoch (weights kept)", (0.98, 0.05), xycoords="axes fraction", ha="right", fontsize=8, color=TXT2)
    _title(fig, f"Training of the {len(nets)} ensemble network" + ("s" if len(nets) != 1 else ""),
           f"Each line is one network. Training stops when the hold-out score has not improved for {patience} epochs; "
           "the best weights are kept.")
    fig.savefig(os.path.join(out, "4_training_curves.png"))
    plt.close(fig)


def feasibility(plt, out, pnames, params, feasible, prob, auc):
    from sklearn.metrics import roc_auc_score, roc_curve
    # the parameter that on its own best separates feasible from infeasible runs
    sep = [abs(roc_auc_score(feasible, params[:, j]) - 0.5) for j in range(params.shape[1])]
    j = int(np.argmax(sep))
    x = params[:, j]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 4.3), gridspec_kw={"width_ratios": [1.6, 1]})
    fig.subplots_adjust(left=0.07, right=0.98, top=0.78, bottom=0.14, wspace=0.25)
    a1.scatter(x[feasible], prob[feasible], s=8, color=BLUE, alpha=0.35, linewidths=0, label="feasible run")
    a1.scatter(x[~feasible], prob[~feasible], s=9, color=ORANGE, alpha=0.6, linewidths=0, label="infeasible run")
    a1.axhline(0.5, color=REF, lw=1, ls=(0, (4, 3)))
    a1.text(x.max(), 0.52, "0.5 = warning threshold", ha="right", fontsize=8, color=TXT2)
    a1.legend(loc="lower right", frameon=False, fontsize=8, markerscale=2, borderaxespad=1.2)
    a1.set_xlabel(f"{pnames[j]} (Sample Parameter that best separates the two)")
    a1.set_ylabel("predicted probability feasible")
    a1.set_title("Predicted feasibility (cross-validated)", loc="left")
    fpr, tpr, _ = roc_curve(feasible, prob)
    a2.plot(fpr, tpr, color=BLUE)
    a2.plot([0, 1], [0, 1], color=REF, lw=1, ls=(0, (4, 3)))
    a2.set_title(f"ROC curve   AUC = {auc:.3f}", loc="left")
    a2.set_xlabel("false positive rate"); a2.set_ylabel("true positive rate"); a2.set_aspect("equal")
    _title(fig, "Feasibility model",
           f"Trained on all {_n(len(feasible))} runs ({_n(feasible.sum())} feasible, {_n((~feasible).sum())} infeasible).")
    fig.savefig(os.path.join(out, "5_feasibility.png"))
    plt.close(fig)


def _mix(c1, c2, t):
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def _shown(n, limit=10, keep=4):
    """Indices of the units drawn for a layer of n units (the rest are summarized by an ellipsis)."""
    return list(range(n)) if n <= limit else list(range(keep)) + [None] + list(range(n - keep, n))


def _block_chain(ax, x0, width, y, items, title, note):
    """A compact network drawn as boxes joined by arrows, fitted into [x0, x0 + width]."""
    ax.text(x0, y + 0.075, title, fontsize=9.5, fontweight="bold", color=TXT, va="bottom")
    ax.text(x0, y + 0.045, note, fontsize=8, color=TXT2, va="bottom")
    gap = 0.022
    w = (width - gap * (len(items) - 1)) / len(items)
    x = x0
    for i, (label, sub) in enumerate(items):
        ax.add_patch(matplotlib_patches().FancyBboxPatch((x, y - 0.035), w, 0.07, boxstyle="round,pad=0.004,rounding_size=0.008",
                                                        facecolor="#f4f4f4", edgecolor=AX, linewidth=0.8))
        ax.text(x + w / 2, y + 0.010, label, ha="center", va="center", fontsize=8.5 if len(label) < 8 else 7.5, color=TXT, fontweight="bold")
        ax.text(x + w / 2, y - 0.018, sub, ha="center", va="center", fontsize=7, color=TXT2)
        if i < len(items) - 1:
            ax.annotate("", xy=(x + w + gap, y), xytext=(x + w, y),
                        arrowprops=dict(arrowstyle="-|>", color=REF, lw=0.9, shrinkA=1, shrinkB=1))
        x += w + gap


def matplotlib_patches():
    import matplotlib.patches as mpatches
    return mpatches


def model_diagram(plt, path, model, note=None):
    """Draws the networks of a .bsemodel.json (as a dict): the variable ensemble in detail, cost and feasibility as blocks."""
    mpatches = matplotlib_patches()
    pars, vars_ = model["parameters"], model["variables"]
    members = model["ensemble"]
    net = members[0]["layers"]
    sizes = [len(net[0]["weights"])] + [len(layer["biases"]) for layer in net]
    acts = [layer["activation"] for layer in net]
    r2 = model.get("variable_cv_r2") or {}

    fig_w, fig_h, ax_h = 12.5, 8.6, 0.9
    fig = plt.figure(figsize=(fig_w, fig_h))
    ax = fig.add_axes([0.0, 0.0, 1.0, ax_h])
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
    aspect = (fig_h * ax_h) / fig_w        # one y unit in x units, so circles stay round
    radius = 0.0115

    # ---- columns of the variable network
    left, right, top, bottom = 0.20, 0.80, 0.86, 0.36
    cols = len(sizes)
    xs = [left + (right - left) * c / (cols - 1) for c in range(cols)]
    pos = []
    for c, n in enumerate(sizes):
        shown = _shown(n)
        k = len(shown)
        ys = [top - (top - bottom) * (i + 0.5) / k for i in range(k)] if k > 1 else [(top + bottom) / 2]
        pos.append([(u, xs[c], y) for u, y in zip(shown, ys)])

    # ensemble: copies of the network behind it
    pad = 0.035
    for e in range(min(len(members), 4) - 1, 0, -1):
        off = 0.008 * e
        ax.add_patch(mpatches.FancyBboxPatch((left - pad + off, bottom - pad - off), right - left + 2 * pad, top - bottom + 2 * pad,
                                             boxstyle="round,pad=0,rounding_size=0.012", facecolor="#f7f7f7",
                                             edgecolor="#e2e2e2", linewidth=0.8, zorder=0))
    ax.add_patch(mpatches.FancyBboxPatch((left - pad, bottom - pad), right - left + 2 * pad, top - bottom + 2 * pad,
                                         boxstyle="round,pad=0,rounding_size=0.012", facecolor=SURF, edgecolor=AX, linewidth=0.9, zorder=0))

    # connections of network 1, coloured by sign and weighted by size, per layer
    for c, layer in enumerate(net):
        W = np.array(layer["weights"])
        pairs = [(a, b) for a in pos[c] if a[0] is not None for b in pos[c + 1] if b[0] is not None]
        mags = np.array([abs(W[a[0], b[0]]) for a, b in pairs])
        top_mag = mags.max() if len(mags) and mags.max() > 0 else 1.0
        for (a, b), m in sorted(zip(pairs, mags), key=lambda t: t[1]):
            r = m / top_mag
            w = W[a[0], b[0]]
            ax.plot([a[1], b[1]], [a[2], b[2]], color=_mix(NEUTRAL, BLUE if w >= 0 else RED, r ** 0.8),
                    lw=0.3 + 1.9 * r, alpha=0.35 + 0.6 * r, zorder=1, solid_capstyle="round")

    # units
    for c, column in enumerate(pos):
        face = "#f4f4f4" if 0 < c < cols - 1 else "#e8f1fc"
        for u, x, y in column:
            if u is None:
                ax.text(x, y, "\u22ee", ha="center", va="center", fontsize=13, color=TXT2, zorder=3)
            else:
                ax.add_patch(mpatches.Ellipse((x, y), 2 * radius * aspect, 2 * radius, facecolor=face, edgecolor=TXT2,
                                              linewidth=0.9, zorder=3))
        if c == 0:
            head, sub = f"{sizes[0]} inputs", "standardized"
        elif c == cols - 1:
            head, sub = f"{sizes[-1]} outputs", "scaled to the variable bounds"
        else:
            head, sub = f"{sizes[c]} units", acts[c - 1].replace("relu", "ReLU").replace("logistic", "sigmoid")
        ax.text(xs[c], top + 0.08, head, ha="center", fontsize=9, fontweight="bold", color=TXT)
        ax.text(xs[c], top + 0.057, sub, ha="center", fontsize=7.5, color=TXT2)

    # input and output labels
    for (u, x, y) in pos[0]:
        if u is None:
            continue
        p = pars[u]
        ax.text(x - 0.022, y + 0.006, p["name"], ha="right", va="center", fontsize=8.5, color=TXT, fontweight="bold")
        ax.text(x - 0.022, y - 0.016, f"{p['train_min']:.3g} to {p['train_max']:.3g}", ha="right", va="center", fontsize=7, color=TXT2)
    for (u, x, y) in pos[-1]:
        if u is None:
            continue
        v = vars_[u]
        lo, hi = (math.exp(v["lo"]), math.exp(v["hi"])) if v.get("log") else (v["lo"], v["hi"])
        ax.text(x + 0.022, y + 0.006, v["name"] + ("  (log)" if v.get("log") else ""), ha="left", va="center", fontsize=8.5,
                color=TXT, fontweight="bold")
        extra = f"   R\u00b2 {r2[v['name']]:.2f}" if v["name"] in r2 else ""
        ax.text(x + 0.022, y - 0.016, f"{lo:.3g} to {hi:.3g}{extra}", ha="left", va="center", fontsize=7, color=TXT2)

    ax.text(left - pad, bottom - pad - 0.05,
            f"\u00d7 {len(members)} networks with the same layout: Variables = their mean, Uncertainty = their spread. "
            "Connections are shown for network 1, between the units drawn.", fontsize=8.5, color=TXT2)

    # legend for the connection encoding (sign = colour, size = width), in one row
    lx, ly = left - pad, bottom - pad - 0.088
    for col, lab, lw in ((BLUE, "strong positive weight", 2.1), (RED, "strong negative weight", 2.1), (NEUTRAL, "weak weight", 0.6)):
        ax.plot([lx, lx + 0.035], [ly, ly], color=col, lw=lw, solid_capstyle="round")
        ax.text(lx + 0.044, ly, lab, va="center", fontsize=8, color=TXT)
        lx += 0.2

    # ---- the cost and feasibility networks as block chains
    def chain(layers, n_in, out_label, out_sub):
        items = [(str(n_in), "inputs")]
        for layer in layers[:-1]:
            items.append((str(len(layer["biases"])), layer["activation"].replace("relu", "ReLU")))
        items.append((out_label, out_sub))
        return items

    y_row = 0.09
    obj, feas = model.get("objective"), model.get("feasibility")
    if obj:
        caption = "Predicted Cost" + (f"; cross-validated R\u00b2 {obj['cv_r2']:.2f}" if obj.get("cv_r2") is not None else "")
        _block_chain(ax, 0.04, 0.43, y_row, chain(obj["network"]["layers"], sizes[0], "cost", "log, rescaled"),
                     "Cost network", caption)
    if feas:
        caption = "Feasibility (probability a feasible design exists)" + (f"; AUC {feas['cv_auc']:.3f}" if feas.get("cv_auc") is not None else "")
        _block_chain(ax, 0.53, 0.43, y_row, chain(feas["network"]["layers"], sizes[0], "P(feasible)", "sigmoid"),
                     "Feasibility network", caption)

    n_weights = sum(len(l["weights"]) * len(l["biases"]) + len(l["biases"]) for l in net)
    _title(fig, f"Predictive model: {sizes[0]} Sample Parameters \u2192 {sizes[-1]} variables",
           f"Trained on {_n(model.get('training_runs', 0))} feasible runs ({model.get('created', '')}). "
           f"Each variable network has {_n(n_weights)} weights; the input ranges are the training ranges, "
           "the output ranges the variable bounds.")
    if note:
        fig.text(0.012, 0.912, note, fontsize=9, fontweight="bold", va="top", color=TXT)
    fig.savefig(path)
    plt.close(fig)


def make_plots(out, stats):
    """stats: dict assembled by train_surrogate.py. Missing parts (e.g. no cross-validation) are skipped."""
    plt = _setup()
    os.makedirs(out, exist_ok=True)
    written = []
    if stats.get("r2"):
        accuracy(plt, out, stats["r2"], stats.get("auc"), stats["n_runs"]); written.append("1_accuracy.png")
    if stats.get("Yhat") is not None:
        predicted_vs_optimized(plt, out, stats["names"], stats["Y"], stats["Yhat"], stats["r2"], stats["log_axes"])
        written.append("2_predicted_vs_optimized.png")
    if stats.get("learning"):
        learning_curves(plt, out, stats["learning"]["sizes"], stats["learning"]["curves"], stats["n_runs"])
        written.append("3_learning_curves.png")
    if stats.get("nets"):
        training_curves(plt, out, stats["nets"], stats.get("patience", 30)); written.append("4_training_curves.png")
    if stats.get("feas_prob") is not None:
        feasibility(plt, out, stats["pnames"], stats["feas_params"], stats["feas_labels"], stats["feas_prob"], stats["auc"])
        written.append("5_feasibility.png")
    if stats.get("model"):
        model_diagram(plt, os.path.join(out, "6_model_diagram.png"), stats["model"])
        written.append("6_model_diagram.png")
    return written


def main(argv=None):
    import argparse
    import json
    ap = argparse.ArgumentParser(description="Draw a diagram of a predictive model (.bsemodel.json from train_surrogate.py).")
    ap.add_argument("model", help="the .bsemodel.json file")
    ap.add_argument("--out", default=None, help="image to write: .png, .svg or .pdf (default: <model>_diagram.png)")
    ap.add_argument("--note", default=None, help="extra text added to the diagram's subtitle")
    args = ap.parse_args(argv)
    try:
        with open(args.model, encoding="utf-8") as fh:
            model = json.load(fh)
    except (OSError, ValueError) as err:
        raise SystemExit(f"Could not read {args.model} as a model file: {err}")
    if not isinstance(model, dict) or model.get("format") != "bse-surrogate":
        raise SystemExit(f"{args.model} is not a BSE predictive model file.")
    out = args.out or os.path.splitext(os.path.splitext(args.model)[0])[0] + "_diagram.png"
    model_diagram(_setup(), out, model, args.note)
    print(f"Wrote {os.path.abspath(out)}")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
