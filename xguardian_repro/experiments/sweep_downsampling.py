"""Downsampling study: how does XGuardian's accuracy depend on the sampling rate of the aim trajectory?

Two experiment families (both write one row per evaluation to <out>/results.csv):

  matched  - train, val and test all at the same fps (a model built for that rate).
             One full training per (fps, seed).
  cross    - train/val at 64 tick (server data), test the same model at every fps
             (e.g. server-trained model applied to trajectories reconstructed from video).
             One training per seed.

Examples
  python experiments/sweep_downsampling.py --out runs/sweep_fast --profile fast --seeds 0,1,2
  python experiments/sweep_downsampling.py --out runs/sweep_paper --profile paper --family matched \
         --fps 64,32,16
  python experiments/plot_sweep.py runs/sweep_fast
"""
import argparse
import gc
import json
import os
import sys

import pandas as pd
import torch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from run_xguardian import PROFILES  # noqa: E402
from xguardian.pipeline import Config, run  # noqa: E402

DEFAULT_FPS = "128,64,60,48,32,30,24,20,16,12,8"


def flatten(family, seed, train_fps, key, res, summary):
    test_fps = float(key.split("@")[1])
    row = dict(family=family, seed=seed, train_fps=train_fps, test_fps=test_fps,
               split=key.split("@")[0], frames=res["frames_per_sample"],
               epochs_grucnn=summary["epochs_grucnn"], minutes=summary["minutes"])
    for lvl in ("match", "elimination"):
        for k, v in res[lvl].items():
            row[f"{lvl}_{k}"] = v
    row["window_roc_auc"] = res["window_roc_auc"]
    return row


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--fps", default=DEFAULT_FPS)
    ap.add_argument("--seeds", default="0")
    ap.add_argument("--family", choices=["matched", "cross", "both"], default="both")
    ap.add_argument("--profile", choices=PROFILES, default="fast")
    ap.add_argument("--mode", choices=["hold", "linear", "cubic"], default="hold")
    ap.add_argument("--up-mode", choices=["linear", "cubic"], default="linear")
    ap.add_argument("--phase", choices=["random", "zero"], default="random")
    ap.add_argument("--flags", choices=["or", "sample"], default="or")
    ap.add_argument("--windowing", choices=["per_sample", "global"], default="per_sample")
    ap.add_argument("--window", type=int, default=6)
    ap.add_argument("--splits", default="ABC")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()

    fps_list = [float(x) for x in a.fps.split(",")]
    seeds = [int(s) for s in a.seeds.split(",")]
    os.makedirs(a.out, exist_ok=True)
    res_path = os.path.join(a.out, "results.csv")
    common = dict(mode=a.mode, up_mode=a.up_mode, phase=a.phase, flags=a.flags, windowing=a.windowing, window=a.window,
                  splits=a.splits, limit=a.limit, **PROFILES[a.profile])

    jobs = []
    for seed in seeds:
        if a.family in ("cross", "both"):
            jobs.append(("cross", seed, 64.0, dict(extra_test_fps=[f for f in fps_list if f != 64.0])))
        if a.family in ("matched", "both"):
            for f in fps_list:
                if a.family == "both" and f == 64.0:
                    continue   # identical to the cross run's 64->64 evaluation
                jobs.append(("matched", seed, f, {}))

    for i, (family, seed, f, extra) in enumerate(jobs, 1):
        run_dir = os.path.join(a.out, f"{family}_fps{f:g}_seed{seed}")
        mpath = os.path.join(run_dir, "metrics.json")
        if not os.path.exists(mpath):
            print(f"\n===== job {i}/{len(jobs)}: {family} train_fps={f:g} seed={seed}", flush=True)
            run(Config(out_dir=run_dir, train_fps=f, seed=seed, **common, **extra))
            gc.collect()
            torch.cuda.empty_cache()
        with open(mpath) as fh:
            summary = json.load(fh)
        rows = []
        for key, res in summary["results"].items():
            if not key.startswith("test@"):
                continue
            fam = family
            if family == "cross" and abs(float(key.split("@")[1]) - 64.0) < 1e-9:
                fam = "both"   # 64->64 belongs to both curves
            rows.append(flatten(fam, seed, f, key, res, summary))
        df = pd.DataFrame(rows)
        if os.path.exists(res_path):
            old = pd.read_csv(res_path)
            old = old[~((old.seed == seed) & (old.train_fps == f) &
                        (old.family.isin([family, "both"] if family == "cross" else [family])))]
            df = pd.concat([old, df], ignore_index=True)
        df.sort_values(["family", "seed", "train_fps", "test_fps"]).to_csv(res_path, index=False)
    print(f"\nresults -> {res_path}")


if __name__ == "__main__":
    main()
