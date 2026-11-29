"""Evaluate the AUTHORS' released XGuardian models (no retraining) on test data at any sampling rate.

    python run_pretrained.py --fps 128,64,60,48,32,30,24,20,16,12,8 --seeds 0,1,2 --out runs/pretrained_authors

Models: data/zenodo/Experiments/5.2_.../TrainValTest/{gru_cnn_best_model.keras, aggregation_best_model.keras,
logistic_regression_model_original.joblib (=RandomForest)}; scaler re-fit on split A at 64 tick exactly like
the official code. At 64 tick our elimination predictions are compared with the authors' own
aggregated_predictions_test.csv to prove the port is exact.
"""
import argparse
import json
import os
import warnings

import joblib
import numpy as np
import pandas as pd
import torch

from xguardian.data import load_split
from xguardian.pipeline import Config, SplitData, _aggregate, _metrics, _predict_windows
from xguardian.pretrained import AUTHORS_DIR, load_aggregation, load_grucnn
from xguardian.resample import resample


def load_rf(train_pred_csv):
    path = os.path.join(AUTHORS_DIR, "logistic_regression_model_original.joblib")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            rf = joblib.load(path)
        rf.predict(pd.DataFrame({"original_prediction_avg": [0.5]}))
        return rf, "authors' joblib"
    except Exception as e:  # noqa: BLE001
        from sklearn.ensemble import RandomForestClassifier
        from sklearn.utils.class_weight import compute_class_weight
        df = pd.read_csv(train_pred_csv)
        w = compute_class_weight("balanced", classes=np.array([0, 1]), y=df.isCheater)
        rf = RandomForestClassifier(min_samples_split=10, min_samples_leaf=100, max_features="sqrt",
                                    n_estimators=100, class_weight={0: w[0], 1: w[1]}, random_state=0)
        rf.fit(df[["original_prediction_avg"]], df.isCheater)
        return rf, f"refit on authors' train predictions (joblib failed: {type(e).__name__})"


class AuthorsModel:
    def __init__(self, windowing="global", device=None):
        self.dev = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
        self.cfg = Config(windowing=windowing)
        self.gru = load_grucnn(os.path.join(AUTHORS_DIR, "gru_cnn_best_model.keras")).to(self.dev)
        self.agg = load_aggregation(os.path.join(AUTHORS_DIR, "aggregation_best_model.keras")).to(self.dev)
        self.thr = float(open(os.path.join(AUTHORS_DIR, "best_aggregation_threshold_with_attention.txt")).read())
        self.rf, self.rf_src = load_rf(os.path.join(AUTHORS_DIR, "aggregated_predictions_train_cleaned.csv"))
        ftr, _ = resample(load_split("A"), 64)
        flat = ftr.reshape(-1, ftr.shape[-1]).astype(np.float64)
        self.scaler = (flat.mean(0), np.where(flat.std(0) > 0, flat.std(0), 1.0))

    @torch.no_grad()
    def elimination_scores(self, d, fps, mode="hold", up_mode="linear", phase="random", flags="or", seed=0):
        feats, _ = resample(d, fps, mode=up_mode if fps > 64 else mode, phase=phase, flags=flags, seed=seed)
        sd = SplitData(d, feats, self.scaler, self.cfg, self.dev)
        wp = _predict_windows(self.gru, sd, self.cfg.eval_batch)
        p = torch.sigmoid(self.agg(_aggregate(sd, wp, self.cfg.eval_batch))).cpu().numpy()
        frames = sd.T
        del sd
        torch.cuda.empty_cache()
        return p, frames

    def evaluate(self, d, p):
        et = pd.DataFrame(dict(steamid=d["steamid"], match=d["match_code"], kill_num=d["kill_num"],
                               isCheater=d["label"], original_prediction=p,
                               binary_prediction=(p >= self.thr).astype(int)))
        mt = et.groupby(["steamid", "match"]).agg(isCheater=("isCheater", "first"),
                                                  original_prediction_avg=("original_prediction", "mean"))
        mt = mt.reset_index()
        mt["prediction"] = self.rf.predict(mt[["original_prediction_avg"]])
        m = _metrics(mt.isCheater, mt.prediction, mt.original_prediction_avg)
        e = _metrics(et.isCheater, et.binary_prediction, et.original_prediction)
        out = {f"match_{k}": v for k, v in m.items()}
        out.update({f"elimination_{k}": v for k, v in e.items()})
        out["n_player_matches"], out["n_cheater_pm"] = len(mt), int(mt.isCheater.sum())
        return out


def fmt(r):
    return (f"MATCH acc {r['match_accuracy']:.3f} F1w {r['match_f1_w']:.3f} cheaterF1 {r['match_cheater_f1']:.3f} "
            f"R {r['match_cheater_recall']:.3f} trueFPR {r['match_true_fpr']:.3f} "
            f"AUC {r.get('match_roc_auc', float('nan')):.3f} TPR@FPR10 {r.get('match_tpr_at_fpr10', float('nan')):.3f}"
            f" | ELIM AUC {r.get('elimination_roc_auc', float('nan')):.3f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fps", default="128,64,60,48,32,30,24,20,16,12,8")
    ap.add_argument("--out", default="runs/pretrained_authors")
    ap.add_argument("--mode", default="hold", choices=["hold", "linear", "cubic"])
    ap.add_argument("--up-mode", default="linear", choices=["linear", "cubic"])
    ap.add_argument("--phase", default="random", choices=["random", "zero"])
    ap.add_argument("--flags", default="or", choices=["or", "sample"])
    ap.add_argument("--windowing", default="global", choices=["global", "per_sample"])
    ap.add_argument("--seeds", default="0", help="phase seeds to average over")
    ap.add_argument("--test-split", default="C")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    M = AuthorsModel(a.windowing)
    print(f"RF: {M.rf_src}; elimination threshold {M.thr:.4f}")
    test = load_split(a.test_split)
    rows = []
    for seed in [int(s) for s in a.seeds.split(",")]:
        for fps in [float(f) for f in a.fps.split(",")]:
            p, frames = M.elimination_scores(test, fps, a.mode, a.up_mode, a.phase, a.flags, seed * 1000 + 3)
            r = dict(seed=seed, test_fps=fps, frames=frames, **M.evaluate(test, p))
            print(f"seed {seed} {fps:6g} fps ({frames:3d} fr) | {fmt(r)}", flush=True)
            if fps == 64 and seed == int(a.seeds.split(",")[0]) and a.windowing == "global":
                ref = pd.read_csv(os.path.join(AUTHORS_DIR, "aggregated_predictions_test.csv"),
                                  usecols=["steamid", "kill_num", "match_id", "original_prediction"])
                mine = pd.DataFrame(dict(steamid=test["steamid"], kill_num=test["kill_num"],
                                         match_id=test["match_names"][test["match_code"]], mine=p))
                j = ref.merge(mine, on=["steamid", "kill_num", "match_id"])
                diff = np.abs(j.original_prediction - j.mine)
                print(f"  port check vs authors' aggregated_predictions_test.csv: {len(j)}/{len(ref)} matched, "
                      f"max |diff| {diff.max():.2e}, mean {diff.mean():.2e}", flush=True)
                r["port_max_abs_diff"] = float(diff.max())
            rows.append(r)
    pd.DataFrame(rows).to_csv(os.path.join(a.out, "results.csv"), index=False)
    with open(os.path.join(a.out, "args.json"), "w") as fh:
        json.dump(dict(vars(a), rf=M.rf_src), fh, indent=2)
    print(f"-> {a.out}/results.csv")


if __name__ == "__main__":
    main()
