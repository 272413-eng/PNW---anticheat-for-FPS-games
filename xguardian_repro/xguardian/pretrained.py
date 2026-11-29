"""Load the authors' released Keras 3 models (.keras = zip{config.json, model.weights.h5}) into PyTorch."""
import io
import zipfile

import h5py
import numpy as np
import torch

from .models import AggregationMLP, GRUCNN

AUTHORS_DIR = "data/zenodo/Experiments/5.2_Detection_Performace/overall_performance/TrainValTest"


def _read(path):
    z = zipfile.ZipFile(path)
    h = h5py.File(io.BytesIO(z.read("model.weights.h5")), "r")
    out = {}

    def walk(g, p):
        for k, v in g.items():
            if isinstance(v, h5py.Dataset):
                out[p + "/" + k] = np.array(v)
            else:
                walk(v, p + "/" + k)
    walk(h["layers"], "")
    return out


def _t(a):
    return torch.tensor(np.ascontiguousarray(a), dtype=torch.float32)


def _gru(module, kernel, rec, bias):
    """Keras gate order (z, r, h) -> torch (r, z, n); reset_after=True bias = [input, recurrent]."""
    u = rec.shape[0]

    def reorder(m):   # last axis 3u
        z, r, h = m[..., :u], m[..., u:2 * u], m[..., 2 * u:]
        return np.concatenate([r, z, h], axis=-1)
    module.weight_ih_l0.data = _t(reorder(kernel).T)
    module.weight_hh_l0.data = _t(reorder(rec).T)
    module.bias_ih_l0.data = _t(reorder(bias[0]))
    module.bias_hh_l0.data = _t(reorder(bias[1]))


def load_grucnn(path):
    w = _read(path)
    m = GRUCNN(n_features=w["/gru/cell/vars/0"].shape[0])
    _gru(m.gru1, w["/gru/cell/vars/0"], w["/gru/cell/vars/1"], w["/gru/cell/vars/2"])
    _gru(m.gru2, w["/gru_1/cell/vars/0"], w["/gru_1/cell/vars/1"], w["/gru_1/cell/vars/2"])
    for ln, k in ((m.ln1, "layer_normalization"), (m.ln2, "layer_normalization_1")):
        ln.weight.data, ln.bias.data = _t(w[f"/{k}/vars/0"]), _t(w[f"/{k}/vars/1"])
    convs = [l for l in m.cnn if isinstance(l, torch.nn.Conv1d)]
    bns = [l for l in m.cnn if isinstance(l, torch.nn.BatchNorm1d)]
    for i, (c, b) in enumerate(zip(convs, bns)):
        sfx = "" if i == 0 else f"_{i}"
        c.weight.data = _t(w[f"/conv1d{sfx}/vars/0"].transpose(2, 1, 0))      # (k,in,out)->(out,in,k)
        c.bias.data = _t(w[f"/conv1d{sfx}/vars/1"])
        g, be, mu, var = (w[f"/batch_normalization{sfx}/vars/{j}"] for j in range(4))
        b.weight.data, b.bias.data = _t(g), _t(be)
        b.running_mean.data, b.running_var.data = _t(mu), _t(var)
    m.fc1.weight.data, m.fc1.bias.data = _t(w["/dense/vars/0"].T), _t(w["/dense/vars/1"])
    m.fc2.weight.data, m.fc2.bias.data = _t(w["/dense_1/vars/0"].T), _t(w["/dense_1/vars/1"])
    return m.eval()


def load_aggregation(path):
    w = _read(path)
    m = AggregationMLP(w["/dense/vars/0"].shape[0])
    lins = [l for l in m.net if isinstance(l, torch.nn.Linear)]
    for l, k in zip(lins, ("dense", "dense_1", "dense_2")):
        l.weight.data, l.bias.data = _t(w[f"/{k}/vars/0"].T), _t(w[f"/{k}/vars/1"])
    return m.eval()
