"""Re-evaluate saved sweep runs (gru_cnn_best.pt + aggregation_best.pt) at several test fps.

Rebuilds the scaler exactly as pipeline.run did (same train features/seed), so the AUC at the run's
own test fps must equal the stored one (printed as a check). Adds the threshold-free metrics that the
sweep did not store for extra test rates: TPR at 5% / 10% FPR (player-match level).

    python experiments/eval_saved.py runs/sweep_paper
"""
import argparse
import glob
import json
import os
import sys

import numpy as np
import pandas as pd
import torch
from sklearn.metrics import average_precision_score, roc_auc_score

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from xguardian.data import load_split  # noqa: E402
from xguardian.models import AggregationMLP, GRUCNN  # noqa: E402
from xguardian.pipeline import Config, SplitData, _aggregate, _predict_windows, tpr_at_fpr  # noqa: E402
from xguardian.resample import resample  # noqa: E402


def match_scores(d, p):
    df = pd.DataFrame(dict(s=d["steamid"], m=d["match_code"], y=d["label"], p=p))
    g = df.groupby(["s", "m"]).agg(y=("y", "first"), p=("p", "mean"))
    return g.y.values, g.p.values


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sweep_dir")
    a = ap.parse_args()
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    cache = {}
    rows = []
    for run in sorted(glob.glob(os.path.join(a.sweep_dir, "*", "metrics.json"))):
        rd = os.path.dirname(run)
        m = json.load(open(run))
        c = m["config"]
        cfg = Config(**{k: v for k, v in c.items() if k in Config.__dataclass_fields__})
        for k in ("train", "test"):
            s = cfg.splits[0 if k == "train" else 2]
            if s not in cache:
                cache[s] = load_split(s)
        dtr, dte = cache[cfg.splits[0]], cache[cfg.splits[2]]

        def feats(d, f, salt):
            mode = cfg.up_mode if f > 64 else cfg.mode
            return resample(d, f, mode=mode, phase=cfg.phase, flags=cfg.flags,
                            seed=cfg.seed * 1000 + salt, features=cfg.features)

        ftr, fnames = feats(dtr, cfg.train_fps, 1)
        flat = ftr.reshape(-1, ftr.shape[-1]).astype(np.float64)
        scaler = (flat.mean(0), np.where(flat.std(0) > 0, flat.std(0), 1.0))
        del flat, ftr
        model = GRUCNN(n_features=len(fnames)).to(dev)
        model.load_state_dict(torch.load(os.path.join(rd, "gru_cnn_best.pt"), map_location=dev, weights_only=True))
        model.eval()
        agg = None
        test_rates = [cfg.test_fps or cfg.train_fps] + [f for f in cfg.extra_test_fps]
        for f in test_rates:
            s = SplitData(dte, feats(dte, f, 3)[0], scaler, cfg, dev)
            wp = _predict_windows(model, s, cfg.eval_batch)
            A = _aggregate(s, wp, cfg.eval_batch)
            if agg is None:
                agg = AggregationMLP(A.shape[1]).to(dev)
                agg.load_state_dict(torch.load(os.path.join(rd, "aggregation_best.pt"), map_location=dev, weights_only=True))
                agg.eval()
            with torch.no_grad():
                p = torch.sigmoid(agg(A)).cpu().numpy()
            y, sc = match_scores(dte, p)
            stored = m["results"].get(f"test@{f:g}", {}).get("match", {}).get("roc_auc")
            r = dict(run=os.path.basename(rd), family="cross" if cfg.extra_test_fps else "matched",
                     seed=cfg.seed, train_fps=cfg.train_fps, test_fps=f,
                     match_roc_auc=roc_auc_score(y, sc), match_pr_auc=average_precision_score(y, sc),
                     elimination_roc_auc=roc_auc_score(dte["label"], p), stored_match_roc_auc=stored,
                     **{f"match_{k}": v for k, v in tpr_at_fpr(y, sc).items()})
            rows.append(r)
            print(f"{r['run']:28s} test@{f:5g}  AUC {r['match_roc_auc']:.4f} (stored {stored:.4f})  "
                  f"TPR@FPR10 {r['match_tpr_at_fpr10']:.3f}", flush=True)
            del s, wp, A
    out = os.path.join(a.sweep_dir, "results_tpr.csv")
    pd.DataFrame(rows).to_csv(out, index=False)
    print(f"-> {out}")


if __name__ == "__main__":
    main()
