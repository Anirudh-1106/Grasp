"""Shared model factory and metrics. Every deep model has a simple baseline next to it."""

from __future__ import annotations

import numpy as np
import torch
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, precision_recall_curve, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from torch import nn

try:  # LightGBM is optional; sklearn's histogram GBM is the fallback with the same role.
    import lightgbm as lgb
except Exception:  # pragma: no cover
    lgb = None


def make_tabular(kind: str, seed: int = 0):
    if kind == "logistic":
        return make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000, C=1.0))
    if kind in ("lgbm", "gbm"):
        if lgb is not None:
            return lgb.LGBMClassifier(n_estimators=300, learning_rate=0.05, num_leaves=31,
                                      min_child_samples=20, subsample=0.9, subsample_freq=1,
                                      colsample_bytree=0.9, random_state=seed, verbose=-1)
        return HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, random_state=seed)
    raise ValueError(f"unknown tabular model: {kind}")


class GRUClassifier:
    """Binary classifier over (N, T, F) sequences with a GRU encoder."""

    def __init__(self, hidden: int = 32, epochs: int = 30, lr: float = 3e-3, batch_size: int = 128,
                 seed: int = 0, pos_weight: float | None = None):
        self.hidden, self.epochs, self.lr, self.batch_size, self.seed = hidden, epochs, lr, batch_size, seed
        self.pos_weight = pos_weight
        self.net = None
        self.mu = self.sd = None

    def _build(self, n_feat):
        class Net(nn.Module):
            def __init__(s):
                super().__init__()
                s.gru = nn.GRU(n_feat, self.hidden, batch_first=True)
                s.head = nn.Sequential(nn.Linear(self.hidden, self.hidden), nn.ReLU(), nn.Linear(self.hidden, 1))

            def forward(s, x):
                _, h = s.gru(x)
                return s.head(h[-1]).squeeze(-1)
        return Net()

    def fit(self, X: np.ndarray, y: np.ndarray):
        torch.manual_seed(self.seed)
        rng = np.random.default_rng(self.seed)
        self.mu = X.reshape(-1, X.shape[-1]).mean(0)
        self.sd = X.reshape(-1, X.shape[-1]).std(0) + 1e-6
        Xt = torch.tensor((X - self.mu) / self.sd, dtype=torch.float32)
        yt = torch.tensor(y, dtype=torch.float32)
        self.net = self._build(X.shape[-1])
        opt = torch.optim.Adam(self.net.parameters(), lr=self.lr, weight_decay=1e-4)
        pw = self.pos_weight or max(1.0, (1 - y.mean()) / max(y.mean(), 1e-6)) ** 0.5
        lossf = nn.BCEWithLogitsLoss(pos_weight=torch.tensor(pw))
        for _ in range(self.epochs):
            self.net.train()
            order = rng.permutation(len(Xt))
            for s in range(0, len(order), self.batch_size):
                idx = order[s:s + self.batch_size]
                loss = lossf(self.net(Xt[idx]), yt[idx])
                opt.zero_grad()
                loss.backward()
                opt.step()
        return self

    @torch.no_grad()
    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        self.net.eval()
        Xt = torch.tensor((X - self.mu) / self.sd, dtype=torch.float32)
        p = torch.sigmoid(self.net(Xt)).numpy()
        return np.stack([1 - p, p], axis=1)


def precision_at_recall(y, p, recall: float) -> float:
    prec, rec, _ = precision_recall_curve(y, p)
    ok = prec[rec >= recall]
    return float(ok.max()) if len(ok) else 0.0


def binary_report(y, p) -> dict[str, float]:
    y = np.asarray(y).astype(int)
    p = np.asarray(p, dtype=float)
    if len(np.unique(y)) < 2:
        return {"n": int(len(y)), "prevalence": float(y.mean())}
    out = {
        "n": int(len(y)),
        "prevalence": round(float(y.mean()), 4),
        "roc_auc": round(float(roc_auc_score(y, p)), 4),
        "pr_auc": round(float(average_precision_score(y, p)), 4),
        "precision_at_recall_0.5": round(precision_at_recall(y, p, 0.5), 4),
        "precision_at_recall_0.8": round(precision_at_recall(y, p, 0.8), 4),
    }
    if p.min() >= 0 and p.max() <= 1:   # Brier only makes sense for probabilities, not raw scores
        out["brier"] = round(float(brier_score_loss(y, p)), 4)
    return out


def calibration_table(y, p, bins: int = 10) -> list[dict[str, float]]:
    y = np.asarray(y).astype(float)
    p = np.asarray(p, dtype=float)
    edges = np.quantile(p, np.linspace(0, 1, bins + 1))
    idx = np.clip(np.searchsorted(edges, p, side="right") - 1, 0, bins - 1)
    out = []
    for b in range(bins):
        m = idx == b
        if m.any():
            out.append({"bin": b, "mean_pred": float(p[m].mean()), "observed": float(y[m].mean()), "n": int(m.sum())})
    return out
