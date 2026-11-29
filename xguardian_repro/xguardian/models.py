"""XGuardian networks, ported 1:1 from the official Keras code (Table 14 / Table 15).

Keras defaults are replicated: glorot_uniform kernels, orthogonal recurrent kernels, zero biases,
LayerNorm eps=1e-3, BatchNorm eps=1e-3 / momentum 0.99 (torch momentum=0.01),
GRU with reset_after=True (== torch.nn.GRU formulation). Param counts match the paper
(57,601 for GRU-CNN with 8 features; 6,849 for the aggregation MLP with 196 inputs).
"""
import torch
from torch import nn


def _keras_init(module):
    for m in module.modules():
        if isinstance(m, nn.GRU):
            for name, p in m.named_parameters():
                if "weight_ih" in name:
                    nn.init.xavier_uniform_(p)
                elif "weight_hh" in name:
                    nn.init.orthogonal_(p)
                elif "bias" in name:
                    nn.init.zeros_(p)
        elif isinstance(m, (nn.Linear, nn.Conv1d)):
            nn.init.xavier_uniform_(m.weight)
            if m.bias is not None:
                nn.init.zeros_(m.bias)


class GRUCNN(nn.Module):
    """Embedding generation (2x GRU) + trajectory classification (3x Conv1D) -> P(cheat) per window."""

    def __init__(self, n_features=8, dropout=0.1):
        super().__init__()
        self.gru1 = nn.GRU(n_features, 64, batch_first=True)
        self.ln1 = nn.LayerNorm(64, eps=1e-3)
        self.gru2 = nn.GRU(64, 32, batch_first=True)
        self.ln2 = nn.LayerNorm(32, eps=1e-3)
        self.drop = nn.Dropout(dropout)
        convs = []
        cin = 32
        for _ in range(3):
            convs += [nn.Conv1d(cin, 64, 3, padding=1),
                      nn.BatchNorm1d(64, eps=1e-3, momentum=0.01),
                      nn.ReLU()]
            cin = 64
        self.cnn = nn.Sequential(*convs)
        self.fc1 = nn.Linear(64, 32)
        self.fc2 = nn.Linear(32, 1)
        _keras_init(self)

    def forward(self, x):                      # x: [B, W, F]
        h, _ = self.gru1(x)
        h = self.drop(self.ln1(h))
        h, _ = self.gru2(h)
        h = self.drop(self.ln2(h))
        h = self.cnn(h.transpose(1, 2))         # [B, 64, W]
        h = h.mean(dim=2)                       # GlobalAveragePooling1D
        h = self.drop(torch.relu(self.fc1(h)))
        return self.fc2(h).squeeze(-1)          # logits


class AggregationMLP(nn.Module):
    """Elimination-level model: aggregated window predictions/features -> P(cheat) per elimination."""

    def __init__(self, n_in, dropout=0.1):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(n_in, 32), nn.ReLU(), nn.Dropout(dropout),
            nn.Linear(32, 16), nn.ReLU(), nn.Dropout(dropout),
            nn.Linear(16, 1),
        )
        _keras_init(self)

    def forward(self, x):
        return self.net(x).squeeze(-1)


def n_params(m):
    return sum(p.numel() for p in m.parameters())
