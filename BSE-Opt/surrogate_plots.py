"""
Training-statistics plots for train_surrogate.py (--plots DIR). Requires matplotlib.

Writes five PNG figures:
  1_accuracy.png               cross-validated R^2 of every output (and the feasibility AUC)
  2_predicted_vs_optimized.png cross-validated prediction vs optimized value, one panel per variable
  3_learning_curves.png        held-out R^2 vs number of training runs, with a rough projection
  4_training_curves.png        training loss and early-stopping validation score of the ensemble networks
  5_feasibility.png            predicted feasibility vs the most telling parameter, and the ROC curve
"""

from __future__ import annotations

import math
import os

import numpy as np

# reference palette (light mode) and chart tokens
SURF, TXT, TXT2, GRID, AX = "#ffffff", "#191919", "#666666", "#e8e8e8", "#bdbdbd"
BLUE, BLUE_L, ORANGE, REF = "#257de0", "#84b9f3", "#f47230", "#9c9c9c"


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
    return written
