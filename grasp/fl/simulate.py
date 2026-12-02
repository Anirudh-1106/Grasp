"""Cross-institution federated learning simulation.

Each institution (OULAD module, or synthetic institution) is a client holding its own learners.
Settings compared: centralized (pooled data, the upper bound that FL tries to approach),
local-only (no collaboration), FedAvg and FedProx. Optional record-level DP-SGD inside each
client and secure aggregation of updates.

Feature standardisation statistics are themselves computed with secure aggregation, so no
client reveals its feature means.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
import pandas as pd
import torch
from sklearn.metrics import average_precision_score, roc_auc_score
from torch import nn

from grasp.features.weekly import WEEKLY_FEATURES, weekly_snapshot
from grasp.fl.dp import DPSGD, epsilon, noise_for_epsilon
from grasp.fl.secagg import secure_sum


@dataclass
class FLConfig:
    rounds: int = 20
    local_epochs: int = 1
    batch_size: int = 64
    lr: float = 0.1
    hidden: int = 16
    mu: float = 0.0               # FedProx proximal strength (0 = FedAvg)
    target_epsilon: float | None = None
    clip: float = 1.0
    delta: float = 1e-5
    secure_agg: bool = False
    seed: int = 0


@dataclass
class ClientData:
    name: str
    X_train: np.ndarray
    y_train: np.ndarray
    X_test: np.ndarray
    y_test: np.ndarray


def build_clients(learners: pd.DataFrame, weekly: pd.DataFrame, weeks=(3, 4, 5, 6), client_col: str = "institution_id",
                  test_frac: float = 0.3, seed: int = 0) -> list[ClientData]:
    """Drift-prediction datasets per client. If learners carry a `presentation` column (OULAD),
    the split is temporal: earlier presentations train, the latest one tests."""
    snaps = pd.concat([weekly_snapshot(weekly, w) for w in weeks]).merge(
        learners[["learner_id", "drift_outcome", client_col] + (["presentation"] if "presentation" in learners else [])])
    rng = np.random.default_rng(seed)
    clients = []
    for name, d in snaps.groupby(client_col):
        if "presentation" in d and d["presentation"].nunique() > 1:
            last = sorted(d["presentation"].unique())[-1]
            test_mask = (d["presentation"] == last).to_numpy()
        else:
            ids = d["learner_id"].unique()
            test_ids = set(rng.choice(ids, int(len(ids) * test_frac), replace=False))
            test_mask = d["learner_id"].isin(test_ids).to_numpy()
        X = d[WEEKLY_FEATURES].to_numpy(dtype=np.float32)
        y = d["drift_outcome"].to_numpy(dtype=np.float32)
        clients.append(ClientData(str(name), X[~test_mask], y[~test_mask], X[test_mask], y[test_mask]))
    return clients


def _net(n_in, hidden):
    return nn.Sequential(nn.Linear(n_in, hidden), nn.ReLU(), nn.Linear(hidden, 1))


def _get(model):
    return np.concatenate([p.detach().numpy().ravel() for p in model.parameters()])


def _set(model, flat):
    i = 0
    with torch.no_grad():
        for p in model.parameters():
            n = p.numel()
            p.copy_(torch.from_numpy(flat[i:i + n].reshape(p.shape)).float())
            i += n


def federated_standardizer(clients: list[ClientData], secure: bool):
    """Global mean/std from per-client (n, sum, sum of squares), summed securely if requested."""
    vecs = [np.concatenate([[len(c.X_train)], c.X_train.sum(0), (c.X_train.astype(np.float64) ** 2).sum(0)]) for c in clients]
    total = secure_sum(vecs) if secure else np.sum(vecs, axis=0)
    n, d = total[0], clients[0].X_train.shape[1]
    mu = total[1:1 + d] / n
    var = total[1 + d:] / n - mu ** 2
    sd = np.sqrt(np.clip(var, 1e-8, None))
    return mu.astype(np.float32), sd.astype(np.float32)


def _local_train(model, X, y, cfg: FLConfig, rng, global_flat=None, sigma=None):
    Xt, yt = torch.from_numpy(X), torch.from_numpy(y)
    lossf = lambda out, t: nn.functional.binary_cross_entropy_with_logits(out, t)  # noqa: E731
    prox = None
    if cfg.mu > 0 and global_flat is not None:
        g_model = _net(X.shape[1], cfg.hidden)
        _set(g_model, global_flat)
        g_params = dict(g_model.named_parameters())
        prox = lambda name, p: cfg.mu * (p - g_params[name].detach())  # noqa: E731
    if sigma is not None:
        opt = DPSGD(model, cfg.lr, cfg.clip, sigma, seed=int(rng.integers(1 << 31)))
    else:
        opt = torch.optim.SGD(model.parameters(), lr=cfg.lr)
    for _ in range(cfg.local_epochs):
        order = rng.permutation(len(X))
        for s in range(0, len(order), cfg.batch_size):
            idx = torch.from_numpy(order[s:s + cfg.batch_size])
            if sigma is not None:
                opt.step(Xt[idx], yt[idx], lossf, extra_grad=prox)
                continue
            loss = lossf(model(Xt[idx]).squeeze(-1), yt[idx])
            if prox is not None:
                loss = loss + sum(0.5 * cfg.mu * ((p - g_params[n].detach()) ** 2).sum() for n, p in model.named_parameters())
            opt.zero_grad()
            loss.backward()
            opt.step()


def _evaluate(model, clients, mu, sd) -> dict:
    out, aucs, prs, ns = {}, [], [], []
    with torch.no_grad():
        for c in clients:
            m = model[c.name] if isinstance(model, dict) else model
            p = torch.sigmoid(m(torch.from_numpy((c.X_test - mu) / sd)).squeeze(-1)).numpy()
            if len(np.unique(c.y_test)) < 2:
                continue
            aucs.append(roc_auc_score(c.y_test, p))
            prs.append(average_precision_score(c.y_test, p))
            ns.append(len(c.y_test))
            out[f"auc_{c.name}"] = round(aucs[-1], 4)
    w = np.asarray(ns) / np.sum(ns)
    out["auc"] = round(float(np.dot(w, aucs)), 4)
    out["pr_auc"] = round(float(np.dot(w, prs)), 4)
    return out


def _sigma_for(client: ClientData, cfg: FLConfig, total_local_epochs: int):
    if cfg.target_epsilon is None:
        return None, None
    q = min(1.0, cfg.batch_size / len(client.X_train))
    steps = int(np.ceil(len(client.X_train) / cfg.batch_size)) * total_local_epochs
    sigma = noise_for_epsilon(cfg.target_epsilon, q, steps, cfg.delta)
    return sigma, epsilon(q, sigma, steps, cfg.delta)


def run_setting(setting: str, clients: list[ClientData], cfg: FLConfig) -> dict:
    torch.manual_seed(cfg.seed)
    rng = np.random.default_rng(cfg.seed)
    mu, sd = federated_standardizer(clients, cfg.secure_agg)
    norm = [replace(c, X_train=(c.X_train - mu) / sd) for c in clients]
    n_in = clients[0].X_train.shape[1]
    total_epochs = cfg.rounds * cfg.local_epochs
    eps_spent = []

    if setting == "centralized":
        X = np.concatenate([c.X_train for c in norm])
        y = np.concatenate([c.y_train for c in norm])
        pooled = ClientData("pooled", X, y, X[:0], y[:0])
        sigma, eps = _sigma_for(pooled, cfg, total_epochs)
        model = _net(n_in, cfg.hidden)
        _local_train(model, X, y, replace(cfg, local_epochs=total_epochs), rng, sigma=sigma)
        eps_spent.append(eps)
    elif setting == "local":
        model = {}
        for c in norm:
            sigma, eps = _sigma_for(c, cfg, total_epochs)
            m = _net(n_in, cfg.hidden)
            _local_train(m, c.X_train, c.y_train, replace(cfg, local_epochs=total_epochs), rng, sigma=sigma)
            model[c.name] = m
            eps_spent.append(eps)
    elif setting in ("fedavg", "fedprox"):
        run_cfg = cfg if setting == "fedprox" else replace(cfg, mu=0.0)
        if setting == "fedprox" and run_cfg.mu == 0:
            run_cfg = replace(run_cfg, mu=0.01)
        model = _net(n_in, cfg.hidden)
        sigmas = [_sigma_for(c, cfg, total_epochs) for c in norm]
        eps_spent = [s[1] for s in sigmas]
        for r in range(cfg.rounds):
            g = _get(model)
            updates, weights = [], []
            for c, (sigma, _) in zip(norm, sigmas):
                local = _net(n_in, cfg.hidden)
                _set(local, g)
                _local_train(local, c.X_train, c.y_train, run_cfg, rng, global_flat=g, sigma=sigma)
                updates.append(len(c.X_train) * _get(local))
                weights.append(len(c.X_train))
            if cfg.secure_agg:   # server only sees the sum of weighted parameters
                total = secure_sum(updates + [], round_id=r)
            else:
                total = np.sum(updates, axis=0)
            _set(model, (total / np.sum(weights)).astype(np.float32))
    else:
        raise ValueError(setting)

    res = {"setting": setting, **_evaluate(model, clients, mu, sd)}
    if cfg.target_epsilon is not None:
        res["target_epsilon"] = cfg.target_epsilon
        res["epsilon_spent_max"] = round(float(max(e for e in eps_spent if e is not None)), 3)
    res["secure_agg"] = cfg.secure_agg
    return res


def benchmark(clients: list[ClientData], cfg: FLConfig | None = None,
              settings=("centralized", "local", "fedavg", "fedprox"), epsilons=(None,)) -> pd.DataFrame:
    """Accuracy for every setting at every privacy budget (None = no DP)."""
    cfg = cfg or FLConfig()
    rows = []
    for eps in epsilons:
        for s in settings:
            rows.append(run_setting(s, clients, replace(cfg, target_epsilon=eps)))
    df = pd.DataFrame(rows)
    if "target_epsilon" not in df:
        df["target_epsilon"] = np.nan
    if "centralized" in set(df.setting):
        key = df["target_epsilon"].fillna(-1)
        ref = df[df.setting == "centralized"].assign(k=key).set_index("k")["auc"]
        df["gap_vs_centralized"] = (df["auc"] - key.map(ref)).round(4)
    return df
