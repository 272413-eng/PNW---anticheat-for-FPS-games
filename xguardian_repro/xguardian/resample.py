"""Temporal downsampling of aim trajectories + XGuardian feature extraction.

Source signal: 64-tick CS2 server trajectory (x, y = Algorithm 1 pitch/yaw -> 1920x1080 px, int).
Target: a sequence sampled at `fps` frames/s (e.g. a gameplay video), ratio r = 64 / fps ticks/frame.

Frame j has time t_j = phase + j * r (in ticks, relative to the extended window start t0-2).
  * mode="hold"   : frame shows the state of the last simulated tick  -> x(floor(t_j))
  * mode="linear" : client-side interpolation between ticks             -> lerp (yaw unwrapped)
  * phase         : "random" U[0, r) per sample (video frames are not tick-aligned) or "zero".

Features exactly as the paper / official code (Eq. 1-6), with dt = r (frame spacing in ticks,
so units stay px/tick and are comparable across frame rates):
  vx = dx/dt, vy = dy/dt, ax = dvx/dt, ay = dvy/dt, alpha = atan2(vy, vx), theta = d(alpha)
(theta is a plain difference, *not* wrapped to [-pi, pi], same as the original code).

isFiring / isKilling per frame: "or" = any event in the ticks (t_{j-1}, t_j] covered by the frame
(nothing is lost), "sample" = only the event on the sampled tick (events can be missed).

At fps == 64 the output is bit-identical to the official dataset features (see check_features.py).
"""
import numpy as np

from .data import EXT, SCREEN_W

SRC_FPS = 64.0
FEATURE_NAMES = ["tick", "isFiring", "isKilling", "velocity_x", "velocity_y",
                 "acceleration_x", "acceleration_y", "angle_change"]


def n_frames(r):
    n_ext = 96 + EXT  # 98 points: indices 0..97
    if abs(r - 1.0) < 1e-9:
        return n_ext
    return int(np.floor((n_ext - 1) / r + 1e-9))


def resample(d, fps, mode="hold", phase="random", flags="or", seed=0, features=None):
    """Return (feats [N, T, F] float32, names) for split dict `d` from data.load_split."""
    r = SRC_FPS / float(fps)
    if r < 1 - 1e-9 and mode == "hold":
        raise ValueError("upsampling (fps > 64) needs mode='linear' or 'cubic'")
    x_ext = d["x_ext"].astype(np.float64)
    y_ext = d["y_ext"].astype(np.float64)
    N, n_ext = x_ext.shape
    F = n_frames(r)
    rng = np.random.default_rng(seed)

    if abs(r - 1.0) < 1e-9 or phase == "zero":
        u = np.zeros((N, 1))
    elif phase == "random":
        u = rng.uniform(0.0, r, size=(N, 1))
    else:
        raise ValueError(phase)
    t = u + np.arange(F)[None, :] * r                 # [N, F] in extended-index units
    t = np.minimum(t, n_ext - 1)
    e = np.floor(t + 1e-9).astype(np.int64)          # held tick (extended index)

    if mode == "hold":
        xs = np.take_along_axis(x_ext, e, 1)
        ys = np.take_along_axis(y_ext, e, 1)
    elif mode in ("linear", "cubic"):
        # unwrap yaw (x wraps at 0/1920) before interpolating, re-wrap afterwards
        xu = np.unwrap(x_ext * (2 * np.pi / SCREEN_W), axis=1) * (SCREEN_W / (2 * np.pi))
        f = t - e
        idx = lambda k: np.clip(e + k, 0, n_ext - 1)  # noqa: E731

        def interp(sig):
            p1, p2 = np.take_along_axis(sig, idx(0), 1), np.take_along_axis(sig, idx(1), 1)
            if mode == "linear":
                return p1 * (1 - f) + p2 * f
            p0, p3 = np.take_along_axis(sig, idx(-1), 1), np.take_along_axis(sig, idx(2), 1)
            return 0.5 * (2 * p1 + (p2 - p0) * f + (2 * p0 - 5 * p1 + 4 * p2 - p3) * f ** 2
                          + (3 * p1 - p0 - 3 * p2 + p3) * f ** 3)          # Catmull-Rom
        xs = np.mod(interp(xu), SCREEN_W)
        ys = interp(y_ext)
    else:
        raise ValueError(mode)

    if d.get("quantize", False):
        # raw float angles from .dem: apply Algorithm 1's int() AFTER resampling, like a real log at this rate
        xs, ys = np.floor(xs), np.floor(ys)

    vx = np.diff(xs, axis=1) / r
    vy = np.diff(ys, axis=1) / r
    ax = np.diff(vx, axis=1) / r
    ay = np.diff(vy, axis=1) / r
    ang = np.arctan2(vy, vx)
    dang = np.diff(ang, axis=1)
    # keep frames 2..F-1 (first two have undefined acc / angle change)
    vx, vy, ang = vx[:, 1:], vy[:, 1:], ang[:, 1:]
    ef = e[:, 2:]
    tf = t[:, 2:]

    # event flags on the extended axis (2 reconstructed ticks have no events)
    pad = np.zeros((N, EXT), bool)
    out_flags = []
    for key in ("fire", "kill"):
        ev = np.concatenate([pad, d[key]], axis=1)
        if flags == "or":
            c = np.concatenate([np.zeros((N, 1), np.int64), np.cumsum(ev, axis=1)], axis=1)
            hi = np.take_along_axis(c, e[:, 2:] + 1, 1)      # sum ev[0..e_j]
            lo = np.take_along_axis(c, e[:, 1:-1] + 1, 1)    # sum ev[0..e_{j-1}]
            out_flags.append((hi - lo) > 0)
        elif flags == "sample":
            out_flags.append(np.take_along_axis(ev, ef, 1))
        else:
            raise ValueError(flags)

    tick = d["tick0"][:, None].astype(np.float64) - EXT + tf
    cols = {
        "tick": tick, "isFiring": out_flags[0], "isKilling": out_flags[1],
        "velocity_x": vx, "velocity_y": vy, "acceleration_x": ax, "acceleration_y": ay,
        "angle_change": dang,
    }
    names = list(features) if features else list(FEATURE_NAMES)
    feats = np.stack([cols[n].astype(np.float64) for n in names], axis=-1)
    return feats.astype(np.float32), names
