"""Plot metrics vs. sampling rate from a sweep's results.csv (mean ± std over seeds).

    python experiments/plot_sweep.py runs/sweep_fast [--metrics match_roc_auc,match_cheater_f1,...]
"""
import argparse
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

SERIES = {  # categorical slots 1 and 2 of the reference palette, fixed order
    "matched": ("train = test fps", "#257de0"),
    "cross": ("train 64 tick → test fps", "#f47230"),
}
TEXT, TEXT2, GRID = "#191919", "#666666", "#e6e6e6"
DEFAULT_METRICS = ["match_roc_auc", "match_tpr_at_fpr10", "match_pr_auc", "elimination_roc_auc",
                   "match_accuracy", "match_true_fpr"]
LABELS = {
    "match_roc_auc": "Player-match ROC-AUC", "match_pr_auc": "Player-match PR-AUC",
    "match_cheater_f1": "Cheater F1 (match)", "match_accuracy": "Accuracy (match)",
    "match_true_fpr": "False-positive rate (match)", "match_f1_w": "Weighted F1 (paper)",
    "match_cheater_recall": "Cheater recall (match)", "match_cheater_precision": "Cheater precision",
    "elimination_roc_auc": "Elimination ROC-AUC", "window_roc_auc": "Window ROC-AUC",
    "match_tpr_at_fpr10": "Cheaters caught at 10% FPR", "match_tpr_at_fpr05": "Cheaters caught at 5% FPR",
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sweep_dir")
    ap.add_argument("--metrics", default=",".join(DEFAULT_METRICS))
    a = ap.parse_args()
    df = pd.read_csv(os.path.join(a.sweep_dir, "results.csv"))
    tpr_csv = os.path.join(a.sweep_dir, "results_tpr.csv")   # from experiments/eval_saved.py
    if os.path.exists(tpr_csv):
        t = pd.read_csv(tpr_csv)
        t["family"] = t.family.where(~((t.family == "cross") & (t.test_fps == t.train_fps)), "both")
        new = [c for c in t.columns if c.startswith("match_tpr_at_fpr") and c not in df.columns]
        df = df.merge(t[["family", "seed", "train_fps", "test_fps"] + new],
                      on=["family", "seed", "train_fps", "test_fps"], how="left")
    metrics = a.metrics.split(",")

    curves = {}
    for fam in SERIES:
        sub = df[df.family.isin([fam, "both"])]
        if sub.empty:
            continue
        curves[fam] = sub.groupby("test_fps")[metrics].agg(["mean", "std"]).sort_index()
    n_seeds = df.seed.nunique()

    ncol = 3
    nrow = (len(metrics) + ncol - 1) // ncol
    fig, axes = plt.subplots(nrow, ncol, figsize=(4.2 * ncol, 3.2 * nrow), squeeze=False)
    for ax, m in zip(axes.flat, metrics):
        for fam, g in curves.items():
            label, color = SERIES[fam]
            x = g.index.values
            mu, sd = g[(m, "mean")].values, g[(m, "std")].fillna(0).values
            ax.fill_between(x, mu - sd, mu + sd, color=color, alpha=0.15, linewidth=0)
            ax.plot(x, mu, color=color, linewidth=2, marker="o", markersize=5,
                    markeredgecolor="white", markeredgewidth=1.5, label=label)
        ax.set_title(LABELS.get(m, m), fontsize=10, color=TEXT, loc="left")
        ax.set_xscale("log", base=2)
        ticks = [t for t in sorted(df.test_fps.unique()) if t not in (32, 64)]   # avoid 30/32, 60/64 overlap
        ax.set_xticks(ticks)
        ax.set_xticklabels([f"{t:g}" for t in ticks], fontsize=8, color=TEXT2)
        ax.minorticks_off()
        ax.tick_params(axis="y", labelsize=8, colors=TEXT2)
        ax.grid(True, color=GRID, linewidth=0.8)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        for s in ("left", "bottom"):
            ax.spines[s].set_color(GRID)
        ax.set_xlabel("sampling rate [fps]  (unlabeled points: 32, 64 = server tick)", fontsize=8, color=TEXT2)
    for ax in list(axes.flat)[len(metrics):]:
        ax.axis("off")
    handles, labels = axes.flat[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", ncol=len(labels), frameon=False, fontsize=9,
               bbox_to_anchor=(0.5, 1.0))
    fig.suptitle(f"XGuardian vs. trajectory sampling rate (mean ± std, {n_seeds} seed(s))",
                 y=1.05, fontsize=11, color=TEXT)
    fig.tight_layout()
    out = os.path.join(a.sweep_dir, "downsampling.png")
    fig.savefig(out, dpi=150, bbox_inches="tight", facecolor="white")
    table = {fam: g.xs("mean", axis=1, level=1).round(3) for fam, g in curves.items()}
    for fam, t in table.items():
        print(f"\n== {fam}: {SERIES[fam][0].replace('→', '->')}\n{t.to_string()}")
        t.to_csv(os.path.join(a.sweep_dir, f"summary_{fam}.csv"))
    print(f"\nplot -> {out}")


if __name__ == "__main__":
    main()
