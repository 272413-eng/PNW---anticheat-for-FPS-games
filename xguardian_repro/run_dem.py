"""Downsampling / upsampling on logs rebuilt from the RAW .dem files (tools/dem_extract.py output).

Two routes on exactly the same eliminations:
  csv : official dataset x,y (already int pixels)          -> resample -> features
  dem : raw float pitch/yaw from the demo's tick log        -> resample -> Algorithm-1 int() -> features
Both are fed to the authors' released model (trained on 64-tick split A). For downsampling with
mode=hold the two routes must be identical (int() commutes with picking ticks); they differ only when
interpolating (upsampling to 128 / linear), where the dem route interpolates the true float angles.

    python run_dem.py --samples D:/xguardian_raw/samples --fps 128,64,32,16 --seeds 0,1,2
"""
import argparse
import glob
import os

import numpy as np
import pandas as pd

from run_pretrained import AuthorsModel, fmt
from xguardian.data import load_split


def load_dem_samples(samples_dir):
    off = {s: load_split(s) for s in "BC"}
    parts = []
    for f in sorted(glob.glob(os.path.join(samples_dir, "*.npz"))):
        with np.load(f) as z:
            parts.append({k: z[k] for k in z.files})
    if not parts:
        raise SystemExit("no samples yet")
    cat = {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}
    split, row = cat["split"], cat["row"]

    def take(key):
        return np.concatenate([off[s][key][row[split == s]] for s in "BC"])
    order = np.concatenate([np.flatnonzero(split == s) for s in "BC"])
    # global match code across B/C
    mnames = np.concatenate([off[s]["match_names"][off[s]["match_code"][row[split == s]]] for s in "BC"])
    codes, _ = pd.factorize(mnames)
    common = dict(tick0=take("tick0"), kill=take("kill"), label=take("label"), steamid=take("steamid"),
                  kill_num=take("kill_num"), match_code=codes.astype(np.int64))
    csv = dict(common, x_ext=take("x_ext"), y_ext=take("y_ext"), fire=take("fire"))
    dem = dict(common, x_ext=cat["x_f"][order], y_ext=cat["y_f"][order], fire=cat["fire"][order], quantize=True)
    qc = dict(xy_match=float(cat["ok_xy"].mean()), fire_match=float(cat["ok_fire"].mean()), n_demos=len(parts))
    return csv, dem, qc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--samples", default="D:/xguardian_raw/samples")
    ap.add_argument("--fps", default="128,64,60,48,32,30,24,20,16,12,8")
    ap.add_argument("--seeds", default="0,1,2")
    ap.add_argument("--up-mode", default="linear", choices=["linear", "cubic"])
    ap.add_argument("--out", default="runs/dem_authors")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    csv, dem, qc = load_dem_samples(a.samples)
    pm = pd.DataFrame(dict(s=csv["steamid"], m=csv["match_code"], y=csv["label"])).drop_duplicates(["s", "m"])
    print(f"{qc['n_demos']} demos, {len(csv['label'])} eliminations, {len(pm)} player-matches "
          f"({int(pm.y.sum())} cheaters); demo vs CSV: x,y identical {qc['xy_match']:.4f}, "
          f"isFiring identical {qc['fire_match']:.4f}")
    M = AuthorsModel("global")
    rows = []
    for seed in [int(s) for s in a.seeds.split(",")]:
        for fps in [float(f) for f in a.fps.split(",")]:
            res = {}
            for route, d in (("csv", csv), ("dem", dem)):
                p, frames = M.elimination_scores(d, fps, up_mode=a.up_mode, seed=seed * 1000 + 3)
                res[route] = p
                r = dict(route=route, seed=seed, test_fps=fps, frames=frames, **M.evaluate(d, p))
                rows.append(r)
                print(f"seed {seed} {route} {fps:6g} fps | {fmt(r)}", flush=True)
            print(f"   max |p_csv - p_dem| = {np.abs(res['csv'] - res['dem']).max():.2e}", flush=True)
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(a.out, "results.csv"), index=False)
    print(f"-> {a.out}/results.csv")


if __name__ == "__main__":
    main()
