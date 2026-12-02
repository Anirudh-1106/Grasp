"""Off-policy evaluation of a candidate policy from bandit logs, before any policy change.

Logs: context X, chosen arm a, logged propensity p, reward r. A target policy gives
pi(arm | x) for every arm. Estimators: IPS, self-normalised IPS, doubly robust.
"""

from __future__ import annotations

from typing import Callable

import numpy as np
from sklearn.linear_model import Ridge

Policy = Callable[[np.ndarray], np.ndarray]   # X (n, d) -> probabilities (n, K)


def _target_probs(policy: Policy, X, arm_idx):
    P = policy(X)
    return P, P[np.arange(len(arm_idx)), arm_idx]


def ips(X, arm_idx, propensity, reward, policy: Policy) -> float:
    _, pi = _target_probs(policy, X, arm_idx)
    return float(np.mean(pi / propensity * reward))


def snips(X, arm_idx, propensity, reward, policy: Policy) -> float:
    _, pi = _target_probs(policy, X, arm_idx)
    w = pi / propensity
    return float(np.sum(w * reward) / np.sum(w))


def doubly_robust(X, arm_idx, propensity, reward, policy: Policy, n_arms: int) -> float:
    P, pi = _target_probs(policy, X, arm_idx)
    qhat = np.zeros((len(X), n_arms))
    for a in range(n_arms):
        m = arm_idx == a
        if m.sum() >= 2:
            qhat[:, a] = Ridge(alpha=1.0).fit(X[m], reward[m]).predict(X)
        elif m.any():
            qhat[:, a] = reward[m].mean()
    dm = (P * qhat).sum(1)
    correction = pi / propensity * (reward - qhat[np.arange(len(X)), arm_idx])
    return float(np.mean(dm + correction))


def evaluate_policy(X, arm_idx, propensity, reward, policy: Policy, n_arms: int,
                    n_boot: int = 200, seed: int = 0) -> dict:
    X, arm_idx = np.asarray(X, dtype=float), np.asarray(arm_idx)
    propensity, reward = np.asarray(propensity, dtype=float), np.asarray(reward, dtype=float)
    est = {
        "ips": ips(X, arm_idx, propensity, reward, policy),
        "snips": snips(X, arm_idx, propensity, reward, policy),
        "dr": doubly_robust(X, arm_idx, propensity, reward, policy, n_arms),
        "logged_mean_reward": float(reward.mean()),
    }
    rng = np.random.default_rng(seed)
    boots = []
    for _ in range(n_boot):
        i = rng.integers(0, len(X), len(X))
        boots.append(doubly_robust(X[i], arm_idx[i], propensity[i], reward[i], policy, n_arms))
    est["dr_ci95"] = [float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))]
    est["min_propensity"] = float(propensity.min())
    return est
