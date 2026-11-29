"""Loading the official XGuardian CS2 dataset (Design/dataset/*_cleaned.csv).

Each elimination window ("sample") = 96 consecutive ticks (kill at index 63, i.e. -63/+32).
We store raw signals per sample as dense arrays and cache them in .npz.

Because the CSV keeps velocity/acceleration of the first row (computed from ticks that
were trimmed away), we can back-integrate the 2 preceding ticks exactly:
    x[-1] = x[0] - vx[0],  vx[-1] = vx[0] - ax[0],  x[-2] = x[-1] - vx[-1]
so the extended trajectory has 98 points (t0-2 ... t0+95) and features recomputed on it
are bit-identical to the official ones (verified in check_features.py).
"""
import os

import numpy as np
import pandas as pd

L = 96          # ticks per elimination window in the official dataset
KILL_IDX = 63   # position of isKilling tick
EXT = 2         # reconstructed history ticks
SCREEN_W, SCREEN_H = 1920, 1080

SPLIT_FILES = {
    "A": "Train_cleaned.csv",
    "B": "Validation_cleaned.csv",
    "C": "Test_cleaned.csv",
}

DEFAULT_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "data", "zenodo", "Design", "dataset")
DEFAULT_CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                 "data", "cache")

USECOLS = ["steamid", "tick", "kill_num", "match_id", "isFiring", "isKilling", "x", "y",
           "isCheater", "velocity_x", "velocity_y", "acceleration_x", "acceleration_y",
           "angle", "angle_change"]


def _load_csv(path):
    df = pd.read_csv(path, usecols=USECOLS, low_memory=False,
                     dtype={"steamid": "float64", "match_id": object})
    n = len(df)
    if n % L:
        raise ValueError(f"{path}: {n} rows is not a multiple of {L}")
    N = n // L
    key = df[["steamid", "kill_num", "match_id"]]
    starts = key.iloc[::L].reset_index(drop=True)
    # every block of 96 rows must be one sample
    for c in key.columns:
        blk = key[c].to_numpy().reshape(N, L)
        if not (blk == blk[:, :1]).all():
            raise ValueError(f"{path}: samples are not contiguous 96-row blocks ({c})")
    tick = df["tick"].values.reshape(N, L).astype(np.int64)
    if not (np.diff(tick, axis=1) == 1).all():
        raise ValueError(f"{path}: tick gaps inside a sample")
    kill = df["isKilling"].values.reshape(N, L).astype(bool)
    if not (kill.sum(1) == 1).all() or not kill[:, KILL_IDX].all():
        raise ValueError(f"{path}: unexpected kill position")

    x = df["x"].values.reshape(N, L).astype(np.float64)
    y = df["y"].values.reshape(N, L).astype(np.float64)
    vx = df["velocity_x"].values.reshape(N, L)
    vy = df["velocity_y"].values.reshape(N, L)
    ax = df["acceleration_x"].values.reshape(N, L)
    ay = df["acceleration_y"].values.reshape(N, L)

    # back-integrate 2 earlier ticks
    xm1 = x[:, 0] - vx[:, 0]
    xm2 = xm1 - (vx[:, 0] - ax[:, 0])
    ym1 = y[:, 0] - vy[:, 0]
    ym2 = ym1 - (vy[:, 0] - ay[:, 0])
    x_ext = np.concatenate([xm2[:, None], xm1[:, None], x], axis=1)
    y_ext = np.concatenate([ym2[:, None], ym1[:, None], y], axis=1)

    fire = df["isFiring"].values.reshape(N, L).astype(bool)
    label = df["isCheater"].values.reshape(N, L)[:, 0].astype(np.int64)

    match_codes, match_uni = pd.factorize(starts["match_id"])
    return dict(
        x_ext=x_ext.astype(np.float32),
        y_ext=y_ext.astype(np.float32),
        tick0=tick[:, 0],                         # tick of first official row
        fire=fire,
        kill=kill,
        label=label,
        steamid=starts["steamid"].values.astype(np.float64),
        kill_num=starts["kill_num"].values.astype(np.int64),
        match_code=match_codes.astype(np.int64),
        match_names=np.array([str(m) for m in match_uni], dtype="U"),
        # official features (for validation of the resampler)
        ref_feats=np.stack([vx, vy, ax, ay, df["angle_change"].values.reshape(N, L)],
                           axis=-1).astype(np.float64),
    )


def load_split(split, data_dir=DEFAULT_DATA_DIR, cache_dir=DEFAULT_CACHE_DIR, keep_ref=False):
    """Return dict of arrays for split 'A' (train), 'B' (val) or 'C' (test)."""
    os.makedirs(cache_dir, exist_ok=True)
    cache = os.path.join(cache_dir, f"split_{split}.npz")
    if not os.path.exists(cache):
        d = _load_csv(os.path.join(data_dir, SPLIT_FILES[split]))
        np.savez_compressed(cache, **d)
    with np.load(cache, allow_pickle=False) as z:
        d = {k: z[k] for k in z.files}
    if not keep_ref:
        d.pop("ref_feats", None)
    return d


def describe(d, name=""):
    N = len(d["label"])
    pm = len(set(zip(d["steamid"].tolist(), d["match_code"].tolist())))
    cheat_pm = len({(s, m) for s, m, l in zip(d["steamid"], d["match_code"], d["label"]) if l})
    return (f"{name}: {N} eliminations ({int(d['label'].sum())} cheating), "
            f"{pm} player-matches ({cheat_pm} cheater), {len(d['match_names'])} matches")
