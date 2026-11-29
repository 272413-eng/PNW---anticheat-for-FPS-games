"""Sanity checks: data loading + resampler reproduces the official features at 64 fps."""
import sys

import numpy as np

from xguardian.data import load_split, describe
from xguardian.resample import resample


def main():
    for split in ("A", "B", "C"):
        d = load_split(split, keep_ref=True)
        print(describe(d, split))
        feats, names = resample(d, 64)
        ref = d["ref_feats"]                         # vx, vy, ax, ay, angle_change
        mine = feats[..., 3:].astype(np.float64)
        err = np.abs(mine - ref).max()
        print(f"  64 fps feature max |diff| vs official = {err:.2e}  shape={feats.shape}")
        assert err < 1e-4, "resampler does not reproduce official features"
        assert (feats[..., 1] == d["fire"]).all() and (feats[..., 2] == d["kill"]).all()
        for fps in (60, 32, 30, 16):
            f, _ = resample(d, fps, seed=0)
            print(f"  {fps:>4} fps -> {f.shape[1]} frames/sample, "
                  f"fires kept {f[..., 1].sum() / d['fire'].sum():.3f}, "
                  f"kills kept {f[..., 2].sum() / d['kill'].sum():.3f}, "
                  f"zero-velocity frac {((f[..., 3] == 0) & (f[..., 4] == 0)).mean():.3f}")
    print("OK")


if __name__ == "__main__":
    sys.exit(main())
