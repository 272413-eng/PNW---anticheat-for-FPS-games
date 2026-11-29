"""End-to-end XGuardian INSPECTOR pipeline (faithful port of the official code).

  1. per-tick features (resampled to the requested fps)          -> StandardScaler (fit on train rows)
  2. sliding windows (w=6, stride=1)                              -> GRU-CNN -> P(cheat) per window
  3. per elimination: mean/std/min/max of window predictions and of
     every flattened window input (w*F values)                    -> MLP     -> P(cheat) per elimination
  4. per player-match: mean of elimination predictions            -> RandomForest -> cheater yes/no

Windowing:
  "global"     = exactly like the official code: windows slide over the concatenation of all
                 samples, so 5 windows per sample straddle two eliminations (label/id = last row).
  "per_sample" = windows never cross elimination boundaries (cleaner; recommended for the
                 downsampling study, because at low fps the share of straddling windows explodes).
"""
import json
import math
import os
import time
from dataclasses import asdict, dataclass, field
from typing import List, Optional

import numpy as np
import pandas as pd
import torch
import torch.nn.functional as F
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (average_precision_score, confusion_matrix, f1_score,
                             precision_recall_curve, precision_score, recall_score, roc_auc_score)
from sklearn.utils.class_weight import compute_class_weight

from .data import describe, load_split
from .models import AggregationMLP, GRUCNN, n_params
from .resample import resample


@dataclass
class Config:
    out_dir: str = "runs/debug"
    splits: str = "ABC"                 # train/val/test order (Table 3)
    train_fps: float = 64.0
    val_fps: Optional[float] = None     # default = train_fps
    test_fps: Optional[float] = None    # default = train_fps
    extra_test_fps: List[float] = field(default_factory=list)  # evaluate same model at more rates
    mode: str = "hold"                  # hold | linear | cubic  (downsampling)
    up_mode: str = "linear"             # linear | cubic          (used when fps > 64)
    phase: str = "random"               # random | zero
    flags: str = "or"                   # or | sample
    features: Optional[List[str]] = None
    window: int = 6
    stride: int = 1
    windowing: str = "per_sample"       # per_sample | global
    batch_size: int = 256
    lr: float = 1e-3
    max_epochs: int = 500
    patience: int = 50                  # EarlyStopping
    lr_patience: int = 20               # ReduceLROnPlateau
    min_lr: float = 1e-4
    agg_batch_size: int = 256
    agg_max_epochs: int = 500
    agg_patience: int = 50
    match_fit: str = "train"            # split used to fit the match-level RF (paper: train)
    limit: int = 0                      # >0: use only first N eliminations per split (smoke test)
    seed: int = 0
    device: str = "cuda"
    eval_batch: int = 32768


# ----------------------------------------------------------------------------- helpers
def _log(msg, fh=None):
    line = time.strftime("[%H:%M:%S] ") + msg
    print(line, flush=True)
    if fh is not None:
        fh.write(line + "\n")
        fh.flush()


def _subset(d, n):
    """Random subset of whole player-matches with ~n eliminations (fixed seed, order preserved)."""
    if n <= 0:
        return d
    N = len(d["label"])
    grp = pd.Series(list(zip(d["steamid"], d["match_code"])))
    codes, uniq = pd.factorize(grp)
    order = np.random.default_rng(12345).permutation(len(uniq))
    sizes = np.bincount(codes)[order]
    chosen = order[: int(np.searchsorted(np.cumsum(sizes), n)) + 1]
    idx = np.flatnonzero(np.isin(codes, chosen))
    out = {}
    for k, v in d.items():
        out[k] = v[idx] if (isinstance(v, np.ndarray) and v.ndim >= 1 and len(v) == N) else v
    return out


class SplitData:
    """Rows on device + window index for one split at one fps."""

    def __init__(self, d, feats, scaler, cfg, device):
        N, T, Fdim = feats.shape
        self.N, self.T, self.F = N, T, Fdim
        rows = (feats.reshape(N * T, Fdim).astype(np.float64) - scaler[0]) / scaler[1]
        self.X = torch.tensor(rows, dtype=torch.float32, device=device)
        W, S = cfg.window, cfg.stride
        if T < W:
            raise ValueError(f"only {T} frames per sample < window {W}")
        if cfg.windowing == "per_sample":
            local = np.arange(0, T - W + 1, S)
            starts = (np.arange(N)[:, None] * T + local[None, :]).reshape(-1)
        elif cfg.windowing == "global":
            starts = np.arange(0, N * T - W + 1, S)
        else:
            raise ValueError(cfg.windowing)
        sid = (starts + W - 1) // T                        # sample of the window's last row
        self.starts = torch.tensor(starts, dtype=torch.long, device=device)
        self.sid = torch.tensor(sid, dtype=torch.long, device=device)
        self.label = torch.tensor(d["label"], dtype=torch.float32, device=device)
        self.wlabel = self.label[self.sid]
        self.offs = torch.arange(W, device=device)
        self.d = d

    @property
    def n_windows(self):
        return len(self.starts)

    def windows(self, idx):
        return self.X[self.starts[idx][:, None] + self.offs]   # [B, W, F]


@torch.no_grad()
def _predict_windows(model, sd, bs):
    model.eval()
    out = torch.empty(sd.n_windows, device=sd.X.device)
    for i in range(0, sd.n_windows, bs):
        idx = torch.arange(i, min(i + bs, sd.n_windows), device=sd.X.device)
        out[idx] = torch.sigmoid(model(sd.windows(idx)))
    return out


@torch.no_grad()
def _val_loss(model, sd, bs):
    p = _predict_windows(model, sd, bs).clamp(1e-7, 1 - 1e-7)
    return F.binary_cross_entropy(p, sd.wlabel).item()


@torch.no_grad()
def _aggregate(sd, wpred, bs):
    """Per-elimination mean/std/min/max of [window_pred, flattened window inputs] (pandas std, ddof=1)."""
    dev = sd.X.device
    N = sd.N
    D = 1 + sd.offs.numel() * sd.F
    s1 = torch.zeros(N, D, dtype=torch.float64, device=dev)
    s2 = torch.zeros(N, D, dtype=torch.float64, device=dev)
    mn = torch.full((N, D), float("inf"), dtype=torch.float64, device=dev)
    mx = torch.full((N, D), float("-inf"), dtype=torch.float64, device=dev)
    cnt = torch.zeros(N, dtype=torch.float64, device=dev)
    for i in range(0, sd.n_windows, bs):
        idx = torch.arange(i, min(i + bs, sd.n_windows), device=dev)
        w = sd.windows(idx).reshape(len(idx), -1)
        v = torch.cat([wpred[idx][:, None], w], 1).double()
        g = sd.sid[idx]
        gi = g[:, None].expand_as(v)
        s1.index_add_(0, g, v)
        s2.index_add_(0, g, v * v)
        mn.scatter_reduce_(0, gi, v, "amin")
        mx.scatter_reduce_(0, gi, v, "amax")
        cnt.index_add_(0, g, torch.ones_like(g, dtype=torch.float64))
    c = cnt[:, None]
    mean = s1 / c
    var = ((s2 - c * mean * mean) / (c - 1).clamp(min=1)).clamp(min=0)
    std = torch.where(c > 1, var.sqrt(), torch.zeros_like(var))
    feats = torch.stack([mean, std, mn, mx], dim=2).reshape(N, 4 * D)   # [N, 4*D]
    return feats.float()


def _train_loop(model, train_fn, val_fn, cfg, max_epochs, patience, lr_patience, log, tag,
                reduce_lr=True, restore_best=True):
    """Keras-like fit: ModelCheckpoint(val_loss) + ReduceLROnPlateau + EarlyStopping."""
    opt = torch.optim.Adam(model.parameters(), lr=cfg.lr, eps=1e-7)
    best, best_state, es_wait, lr_wait, lr_best = math.inf, None, 0, 0, math.inf
    hist = []
    for ep in range(1, max_epochs + 1):
        t0 = time.time()
        tr_loss = train_fn(opt)
        vl = val_fn()
        lr = opt.param_groups[0]["lr"]
        hist.append(dict(epoch=ep, loss=tr_loss, val_loss=vl, lr=lr, sec=time.time() - t0))
        improved = vl < best
        if improved:
            best = vl
            best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
            es_wait = 0
        else:
            es_wait += 1
        if reduce_lr:   # Keras ReduceLROnPlateau(min_delta=1e-4)
            if vl < lr_best - 1e-4:
                lr_best, lr_wait = vl, 0
            else:
                lr_wait += 1
                if lr_wait >= lr_patience and lr > cfg.min_lr + 1e-12:
                    for gparam in opt.param_groups:
                        gparam["lr"] = max(lr * 0.5, cfg.min_lr)
                    lr_wait = 0
        if ep == 1 or ep % 5 == 0 or improved:
            log(f"[{tag}] ep {ep:3d} loss {tr_loss:.4f} val_loss {vl:.4f} lr {lr:.1e} "
                f"{'*' if improved else ' '} ({hist[-1]['sec']:.1f}s)")
        if es_wait >= patience:
            log(f"[{tag}] early stop at epoch {ep} (best val_loss {best:.4f})")
            break
    if restore_best and best_state is not None:
        model.load_state_dict(best_state)
    return hist


def _class_weights(y):
    y = np.asarray(y).astype(int)
    w = compute_class_weight("balanced", classes=np.array([0, 1]), y=y)
    return torch.tensor(w, dtype=torch.float32)


def _metrics(y, pred, score=None):
    y = np.asarray(y).astype(int)
    pred = np.asarray(pred).astype(int)
    cm = confusion_matrix(y, pred, labels=[0, 1])
    tn, fp, fn, tp = cm.ravel()
    # paper's round_eval_metrics_stats.py: per-class "FPR" = column error rate, support-weighted
    col_err = [cm[1, 0] / max(cm[:, 0].sum(), 1), cm[0, 1] / max(cm[:, 1].sum(), 1)]
    sup = cm.sum(1)
    m = dict(
        accuracy=float((tp + tn) / cm.sum()),
        paper_fpr=float((col_err[0] * sup[0] + col_err[1] * sup[1]) / sup.sum()),
        recall_w=float(recall_score(y, pred, average="weighted", zero_division=0)),
        precision_w=float(precision_score(y, pred, average="weighted", zero_division=0)),
        f1_w=float(f1_score(y, pred, average="weighted", zero_division=0)),
        cheater_precision=float(tp / max(tp + fp, 1)),
        cheater_recall=float(tp / max(tp + fn, 1)),
        cheater_f1=float(2 * tp / max(2 * tp + fp + fn, 1)),
        true_fpr=float(fp / max(fp + tn, 1)),
        tn=int(tn), fp=int(fp), fn=int(fn), tp=int(tp),
    )
    if score is not None and len(np.unique(y)) == 2:
        m["roc_auc"] = float(roc_auc_score(y, score))
        m["pr_auc"] = float(average_precision_score(y, score))
        m.update(tpr_at_fpr(y, score))
    return m


def tpr_at_fpr(y, score, targets=(0.05, 0.10)):
    """Recall of cheaters when the threshold is re-calibrated to a given false-positive rate."""
    from sklearn.metrics import roc_curve
    fpr, tpr, _ = roc_curve(np.asarray(y).astype(int), np.asarray(score))
    return {f"tpr_at_fpr{int(t * 100):02d}": float(tpr[fpr <= t].max()) for t in targets}


# ----------------------------------------------------------------------------- main entry
def run(cfg: Config):
    os.makedirs(cfg.out_dir, exist_ok=True)
    logf = open(os.path.join(cfg.out_dir, "log.txt"), "a", encoding="utf-8")
    log = lambda m: _log(m, logf)  # noqa: E731
    with open(os.path.join(cfg.out_dir, "config.json"), "w") as f:
        json.dump(asdict(cfg), f, indent=2)
    torch.manual_seed(cfg.seed)
    np.random.seed(cfg.seed)
    dev = torch.device(cfg.device if torch.cuda.is_available() else "cpu")
    torch.backends.cudnn.benchmark = True
    t_start = time.time()

    names = dict(zip(("train", "val", "test"), cfg.splits))
    fps = dict(train=cfg.train_fps, val=cfg.val_fps or cfg.train_fps, test=cfg.test_fps or cfg.train_fps)
    raw = {k: _subset(load_split(s), cfg.limit) for k, s in names.items()}
    for k in raw:
        log(describe(raw[k], f"{k}({names[k]}) @ {fps[k]:g} fps"))

    def feats_for(k, f, salt):
        mode = cfg.up_mode if f > 64 else cfg.mode
        x, fn = resample(raw[k], f, mode=mode, phase=cfg.phase, flags=cfg.flags,
                         seed=cfg.seed * 1000 + salt, features=cfg.features)
        return x, fn

    ftrain, fnames = feats_for("train", fps["train"], 1)
    flat = ftrain.reshape(-1, ftrain.shape[-1]).astype(np.float64)
    scaler = (flat.mean(0), np.where(flat.std(0) > 0, flat.std(0), 1.0))   # sklearn StandardScaler
    del flat
    sd = {"train": SplitData(raw["train"], ftrain, scaler, cfg, dev)}
    sd["val"] = SplitData(raw["val"], feats_for("val", fps["val"], 2)[0], scaler, cfg, dev)
    sd["test"] = SplitData(raw["test"], feats_for("test", fps["test"], 3)[0], scaler, cfg, dev)
    log(f"features {fnames}; frames/sample train={sd['train'].T} val={sd['val'].T} test={sd['test'].T}; "
        f"windows train={sd['train'].n_windows} val={sd['val'].n_windows} test={sd['test'].n_windows}")

    # ---------------- stage 1: GRU-CNN on windows
    model = GRUCNN(n_features=len(fnames)).to(dev)
    log(f"GRU-CNN trainable params: {n_params(model)}")
    cw = _class_weights(sd["train"].wlabel.cpu().numpy()).to(dev)
    log(f"window class weights {cw.tolist()}")
    tr = sd["train"]
    gen = torch.Generator(device=dev)
    gen.manual_seed(cfg.seed)

    def train_epoch(opt):
        model.train()
        perm = torch.randperm(tr.n_windows, device=dev, generator=gen)
        tot, n = 0.0, 0
        for i in range(0, tr.n_windows, cfg.batch_size):
            idx = perm[i:i + cfg.batch_size]
            yb = tr.wlabel[idx]
            logits = model(tr.windows(idx))
            loss = (F.binary_cross_entropy_with_logits(logits, yb, reduction="none")
                    * cw[yb.long()]).mean()
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
            tot += loss.item() * len(idx)
            n += len(idx)
        return tot / n

    hist1 = _train_loop(model, train_epoch, lambda: _val_loss(model, sd["val"], cfg.eval_batch), cfg,
                        cfg.max_epochs, cfg.patience, cfg.lr_patience, log, "gru-cnn")
    pd.DataFrame(hist1).to_csv(os.path.join(cfg.out_dir, "history_grucnn.csv"), index=False)
    torch.save(model.state_dict(), os.path.join(cfg.out_dir, "gru_cnn_best.pt"))

    # ---------------- stage 2: aggregation MLP per elimination
    def agg_inputs(s):
        wp = _predict_windows(model, s, cfg.eval_batch)
        return wp, _aggregate(s, wp, cfg.eval_batch)

    wp, A = {}, {}
    for k in ("train", "val", "test"):
        wp[k], A[k] = agg_inputs(sd[k])
    agg = AggregationMLP(A["train"].shape[1]).to(dev)
    log(f"aggregation MLP inputs {A['train'].shape[1]}, params {n_params(agg)}")
    yA = {k: sd[k].label for k in sd}
    cwa = _class_weights(yA["train"].cpu().numpy()).to(dev)

    def agg_epoch(opt):
        agg.train()
        perm = torch.randperm(len(yA["train"]), device=dev, generator=gen)
        tot, n = 0.0, 0
        for i in range(0, len(perm), cfg.agg_batch_size):
            idx = perm[i:i + cfg.agg_batch_size]
            yb = yA["train"][idx]
            loss = (F.binary_cross_entropy_with_logits(agg(A["train"][idx]), yb, reduction="none")
                    * cwa[yb.long()]).mean()
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
            tot += loss.item() * len(idx)
            n += len(idx)
        return tot / n

    @torch.no_grad()
    def agg_pred(X):
        agg.eval()
        return torch.sigmoid(agg(X))

    def agg_val():
        p = agg_pred(A["val"]).clamp(1e-7, 1 - 1e-7)
        return F.binary_cross_entropy(p, yA["val"]).item()

    hist2 = _train_loop(agg, agg_epoch, agg_val, cfg, cfg.agg_max_epochs, cfg.agg_patience,
                        10 ** 9, log, "agg", reduce_lr=False, restore_best=True)
    pd.DataFrame(hist2).to_csv(os.path.join(cfg.out_dir, "history_agg.csv"), index=False)
    torch.save(agg.state_dict(), os.path.join(cfg.out_dir, "aggregation_best.pt"))

    pv = agg_pred(A["val"]).cpu().numpy()
    prec, rec, thr = precision_recall_curve(yA["val"].cpu().numpy(), pv)
    f1s = 2 * prec * rec / (prec + rec + 1e-6)
    threshold = float(thr[min(np.argmax(f1s), len(thr) - 1)])
    log(f"elimination threshold (max F1 on val) = {threshold:.4f}")

    def elim_table(k, s, X):
        p = agg_pred(X).cpu().numpy()
        d = s.d
        return pd.DataFrame(dict(steamid=d["steamid"], match=d["match_code"], kill_num=d["kill_num"],
                                 isCheater=d["label"], original_prediction=p,
                                 binary_prediction=(p >= threshold).astype(int)))

    def match_table(et):
        g = et.groupby(["steamid", "match"]).agg(
            isCheater=("isCheater", "first"),
            original_prediction_avg=("original_prediction", "mean"),
            binary_true_avg=("binary_prediction", "mean"),
            total_kill=("binary_prediction", "size")).reset_index()
        return g

    E = {k: elim_table(k, sd[k], A[k]) for k in sd}
    M = {k: match_table(E[k]) for k in E}

    # ---------------- stage 3: match-level random forest (Table 16)
    fit = M[cfg.match_fit]
    rf_cw = compute_class_weight("balanced", classes=np.array([0, 1]), y=fit["isCheater"].values)
    rf = RandomForestClassifier(criterion="gini", min_samples_split=10, min_samples_leaf=100,
                                max_features="sqrt", n_estimators=100,
                                class_weight={0: rf_cw[0], 1: rf_cw[1]}, random_state=cfg.seed)
    rf.fit(fit[["original_prediction_avg"]], fit["isCheater"])

    def evaluate(tag, s, X, w_pred):
        et = elim_table(tag, s, X)
        mt = match_table(et)
        mt["prediction"] = rf.predict(mt[["original_prediction_avg"]])
        mt["rf_proba"] = rf.predict_proba(mt[["original_prediction_avg"]])[:, 1]
        res = dict(
            match=_metrics(mt["isCheater"], mt["prediction"], mt["original_prediction_avg"]),
            elimination=_metrics(et["isCheater"], et["binary_prediction"], et["original_prediction"]),
            window_roc_auc=float(roc_auc_score(s.wlabel.cpu().numpy(), w_pred.cpu().numpy())),
            n_player_matches=int(len(mt)), n_eliminations=int(len(et)), frames_per_sample=int(s.T),
        )
        return res, et, mt

    results = {}
    for k in ("train", "val", "test"):
        res, et, mt = evaluate(k, sd[k], A[k], wp[k])
        results[f"{k}@{fps[k]:g}"] = res
        if k == "test":
            et.to_csv(os.path.join(cfg.out_dir, "elimination_predictions_test.csv"), index=False)
            mt.to_csv(os.path.join(cfg.out_dir, "match_predictions_test.csv"), index=False)

    for f_extra in cfg.extra_test_fps:
        if abs(f_extra - fps["test"]) < 1e-9:
            continue
        s = SplitData(raw["test"], feats_for("test", f_extra, 3)[0], scaler, cfg, dev)
        w_extra, a_extra = agg_inputs(s)
        res, _, _ = evaluate("test", s, a_extra, w_extra)
        results[f"test@{f_extra:g}"] = res
        del s

    summary = dict(config=asdict(cfg), threshold=threshold, results=results,
                   epochs_grucnn=len(hist1), epochs_agg=len(hist2),
                   minutes=(time.time() - t_start) / 60)
    with open(os.path.join(cfg.out_dir, "metrics.json"), "w") as f:
        json.dump(summary, f, indent=2)
    for key, r in results.items():
        m = r["match"]
        log(f"{key:>12}  MATCH acc {m['accuracy']:.3f} paperFPR {m['paper_fpr']:.3f} "
            f"P_w {m['precision_w']:.3f} F1_w {m['f1_w']:.3f} | cheater P {m['cheater_precision']:.3f} "
            f"R {m['cheater_recall']:.3f} F1 {m['cheater_f1']:.3f} trueFPR {m['true_fpr']:.3f} "
            f"AUC {m.get('roc_auc', float('nan')):.3f} | ELIM AUC {r['elimination'].get('roc_auc', float('nan')):.3f} "
            f"| WIN AUC {r['window_roc_auc']:.3f}")
    log(f"done in {summary['minutes']:.1f} min -> {cfg.out_dir}")
    logf.close()
    return summary
