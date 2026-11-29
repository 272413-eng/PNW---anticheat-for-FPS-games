"""Single XGuardian run.

Paper-faithful baseline (64 tick, global windowing as in the official code):
    python run_xguardian.py --out runs/paper_ABC --windowing global

Downsampled run, e.g. 30 fps video-like signal:
    python run_xguardian.py --out runs/fps30 --train-fps 30

Train on 64-tick server data, test the same model on video-like rates:
    python run_xguardian.py --out runs/cross64 --train-fps 64 --extra-test-fps 60,30,24,16

Quick smoke test:
    python run_xguardian.py --out runs/smoke --limit 1500 --max-epochs 3 --agg-max-epochs 5
"""
import argparse

from xguardian.pipeline import Config, run

PROFILES = {
    # exact hyper-parameters from the paper / official code
    "paper": dict(batch_size=256, max_epochs=500, patience=50, lr_patience=20,
                  agg_max_epochs=500, agg_patience=50),
    # ~5-10x faster, for sweeps (bigger batch, shorter patience)
    "fast": dict(batch_size=1024, max_epochs=80, patience=12, lr_patience=5,
                 agg_max_epochs=300, agg_patience=30),
}


def floats(s):
    return [float(x) for x in s.split(",") if x.strip()] if s else []


def build_parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", required=True)
    p.add_argument("--profile", choices=PROFILES, default="paper")
    p.add_argument("--splits", default="ABC", help="train/val/test split order, e.g. ABC, BCA")
    p.add_argument("--train-fps", type=float, default=64.0)
    p.add_argument("--val-fps", type=float, default=None)
    p.add_argument("--test-fps", type=float, default=None)
    p.add_argument("--extra-test-fps", type=floats, default=[])
    p.add_argument("--mode", choices=["hold", "linear", "cubic"], default="hold")
    p.add_argument("--up-mode", choices=["linear", "cubic"], default="linear", help="for fps > 64")
    p.add_argument("--phase", choices=["random", "zero"], default="random")
    p.add_argument("--flags", choices=["or", "sample"], default="or")
    p.add_argument("--features", default=None,
                   help="comma list, default tick,isFiring,isKilling,velocity_x,velocity_y,"
                        "acceleration_x,acceleration_y,angle_change")
    p.add_argument("--window", type=int, default=6)
    p.add_argument("--windowing", choices=["per_sample", "global"], default="per_sample")
    p.add_argument("--match-fit", choices=["train", "val"], default="train")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--limit", type=int, default=0)
    # optional overrides of the profile
    for name in ("batch_size", "max_epochs", "patience", "lr_patience", "agg_max_epochs", "agg_patience"):
        p.add_argument("--" + name.replace("_", "-"), type=int, default=None)
    return p


def config_from_args(a):
    kw = dict(PROFILES[a.profile])
    for name in ("batch_size", "max_epochs", "patience", "lr_patience", "agg_max_epochs", "agg_patience"):
        v = getattr(a, name)
        if v is not None:
            kw[name] = v
    return Config(out_dir=a.out, splits=a.splits, train_fps=a.train_fps, val_fps=a.val_fps,
                  test_fps=a.test_fps, extra_test_fps=a.extra_test_fps, mode=a.mode, up_mode=a.up_mode, phase=a.phase,
                  flags=a.flags, features=a.features.split(",") if a.features else None,
                  window=a.window, windowing=a.windowing, match_fit=a.match_fit, seed=a.seed,
                  limit=a.limit, **kw)


if __name__ == "__main__":
    run(config_from_args(build_parser().parse_args()))
