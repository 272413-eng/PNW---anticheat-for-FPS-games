"""Parse raw CS2 .dem files (from the XGuardian raw archive) and rebuild the elimination windows
from the demo's own tick log, so that downsampling / upsampling can be done on the raw float
pitch/yaw before the authors' Algorithm-1 pixel conversion.

For every elimination window of the official dataset (splits B/C) whose match is among the demos, we
take the attacker's pitch/yaw on ticks t0-2 ... t0+95 (t0 = first tick of the official window,
kill at t0+63), weapon_fire events of the attacker, and store

    x_f = (yaw + 180) / 360 * 1920            (float, Algorithm 1 before int())
    y_f = 1080 - (pitch + 90) / 180 * 1080    (float; int(y_f) == official y)

plus a validation of int(x_f), int(y_f), isFiring against the official CSV.

    python tools/dem_extract.py --zips D:/xguardian_raw/zips --out D:/xguardian_raw/samples [--watch]
"""
import argparse
import glob
import os
import re
import sys
import time
import zipfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from xguardian.data import load_split  # noqa: E402

W, H = 1920, 1080


def official_index(splits="BC"):
    """match_id -> list of (split, row) of official samples."""
    idx, data = {}, {}
    for s in splits:
        d = load_split(s)
        data[s] = d
        names = d["match_names"][d["match_code"]]
        for i, m in enumerate(names):
            idx.setdefault(str(m), []).append((s, i))
    return idx, data


def extract_dem(zpath, tmpdir):
    zf = zipfile.ZipFile(zpath)
    dems = [i for i in zf.infolist() if i.filename.lower().endswith(".dem")]
    if len(dems) != 1:
        raise ValueError(f"expected 1 .dem in {zpath}, got {[i.filename for i in zf.infolist()]}")
    dst = os.path.join(tmpdir, "current.dem")        # fixed name: never trust member paths
    with zf.open(dems[0]) as s, open(dst, "wb") as o:
        while True:
            b = s.read(8 << 20)
            if not b:
                break
            o.write(b)
    return dst


def process(zpath, idx, data, out_dir, tmpdir):
    from demoparser2 import DemoParser
    base = os.path.basename(zpath)
    mm = re.match(r"^(g\d+-(?:[a-z]-)?\d+)_", base)
    mid = mm.group(1)
    samples = idx.get(mid, [])
    if not samples:
        return None
    dem = extract_dem(zpath, tmpdir)
    p = DemoParser(dem)
    ticks = p.parse_ticks(["pitch", "yaw"])
    fires = p.parse_event("weapon_fire")
    os.remove(dem)

    ticks["sid_f"] = ticks["steamid"].astype(np.float64)
    by_player = {sid: g.set_index("tick")[["pitch", "yaw"]].sort_index()
                 for sid, g in ticks.groupby("sid_f")}
    fires["sid_f"] = fires["user_steamid"].astype(np.float64)
    fire_set = set(zip(fires["sid_f"].values.tolist(), fires["tick"].values.tolist()))

    rows = dict(split=[], row=[], x_f=[], y_f=[], fire=[], ok_xy=[], ok_fire=[])
    missing = 0
    for split, i in samples:
        d = data[split]
        sid, t0 = float(d["steamid"][i]), int(d["tick0"][i])
        g = by_player.get(sid)
        tt = np.arange(t0 - 2, t0 + 96)
        if g is None or not np.isin(tt, g.index.values).all():
            missing += 1
            continue
        pv = g.loc[tt]
        pitch = pv["pitch"].values.astype(np.float64)
        yaw = pv["yaw"].values.astype(np.float64)
        x_f = (yaw + 180.0) / 360.0 * W
        y_f = H - (pitch + 90.0) / 180.0 * H
        fire = np.array([(sid, int(t)) in fire_set for t in tt[2:]])
        ok_xy = (np.floor(x_f).astype(int) == d["x_ext"][i].astype(int)) & \
                (np.floor(y_f).astype(int) == d["y_ext"][i].astype(int))
        rows["split"].append(split)
        rows["row"].append(i)
        rows["x_f"].append(x_f)
        rows["y_f"].append(y_f)
        rows["fire"].append(fire)
        rows["ok_xy"].append(ok_xy[2:])               # official 96 ticks (first 2 are reconstructed)
        rows["ok_fire"].append(fire == d["fire"][i])
    if not rows["row"]:
        return dict(match=mid, n=0, missing=missing)
    out = {k: np.array(v) for k, v in rows.items()}
    np.savez_compressed(os.path.join(out_dir, f"{mid}.npz"), **out)
    return dict(match=mid, n=len(out["row"]), missing=missing,
                xy_match=float(out["ok_xy"].mean()), fire_match=float(out["ok_fire"].mean()))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--zips", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--watch", action="store_true", help="keep polling for new zips (while streaming)")
    ap.add_argument("--delete-zip", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    tmpdir = os.path.join(os.path.dirname(a.out.rstrip("/\\")), "dem_tmp")
    os.makedirs(tmpdir, exist_ok=True)
    idx, data = official_index()
    done = {os.path.splitext(f)[0] for f in os.listdir(a.out)}
    log = open(os.path.join(a.out, "_extract_log.tsv"), "a")
    idle = 0
    while True:
        todo = [z for z in sorted(glob.glob(os.path.join(a.zips, "*.zip")))
                if re.match(r"^(g\d+-(?:[a-z]-)?\d+)_", os.path.basename(z))
                and re.match(r"^(g\d+-(?:[a-z]-)?\d+)_", os.path.basename(z)).group(1) not in done]
        for z in todo:
            t = time.time()
            try:
                r = process(z, idx, data, a.out, tmpdir)
            except Exception as e:  # noqa: BLE001
                r = dict(match=os.path.basename(z), error=repr(e))
            mid = re.match(r"^(g\d+-(?:[a-z]-)?\d+)_", os.path.basename(z)).group(1)
            done.add(mid)
            print(f"{time.time() - t:5.1f}s {r}", flush=True)
            log.write(f"{r}\n")
            log.flush()
            if a.delete_zip and r and "error" not in r:
                os.remove(z)
        if not a.watch:
            break
        idle = 0 if todo else idle + 1
        if idle > 60:          # 30 min without new files -> stop
            break
        time.sleep(30)


if __name__ == "__main__":
    main()
