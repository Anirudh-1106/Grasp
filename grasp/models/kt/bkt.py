"""Bayesian Knowledge Tracing, fitted per skill with vectorised Baum-Welch (EM).

Two hidden states (unknown/known), no forgetting. Guess and slip are capped below 0.3 to avoid
the well-known degenerate solutions where "known" means "wrong".
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class BKTParams:
    L0: float = 0.3
    T: float = 0.15
    G: float = 0.2
    S: float = 0.1


def _pad(seqs: list[np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    n, t = len(seqs), max(len(s) for s in seqs)
    y = np.zeros((n, t))
    m = np.zeros((n, t), dtype=bool)
    for i, s in enumerate(seqs):
        y[i, : len(s)] = s
        m[i, : len(s)] = True
    return y, m


def _emission(y, p: BKTParams):
    # columns: [unknown, known]
    e_unknown = np.where(y == 1, p.G, 1 - p.G)
    e_known = np.where(y == 1, 1 - p.S, p.S)
    return np.stack([e_unknown, e_known], axis=-1)


def _forward_backward(y, m, p: BKTParams):
    n, t = y.shape
    E = _emission(y, p)
    E = np.where(m[..., None], E, 1.0)    # padding contributes nothing
    A = np.array([[1 - p.T, p.T], [0.0, 1.0]])
    alpha = np.zeros((n, t, 2))
    c = np.zeros((n, t))
    a = np.array([1 - p.L0, p.L0]) * E[:, 0]
    c[:, 0] = a.sum(1)
    alpha[:, 0] = a / c[:, :1]
    for k in range(1, t):
        a = (alpha[:, k - 1] @ A) * E[:, k]
        c[:, k] = a.sum(1)
        alpha[:, k] = a / c[:, k:k + 1]
    beta = np.ones((n, t, 2))
    for k in range(t - 2, -1, -1):
        b = (E[:, k + 1] * beta[:, k + 1]) @ A.T
        beta[:, k] = b / c[:, k + 1:k + 2]
    gamma = alpha * beta
    gamma /= gamma.sum(-1, keepdims=True)
    loglik = np.log(np.where(m, c, 1.0)).sum()
    # Expected unknown->known transitions at each step k -> k+1.
    xi01 = alpha[:, :-1, 0] * A[0, 1] * E[:, 1:, 1] * beta[:, 1:, 1] / c[:, 1:]
    return gamma, xi01, loglik


class BKT:
    name = "bkt"

    def __init__(self, n_iter: int = 30, tol: float = 1e-4, cap: float = 0.3):
        self.n_iter, self.tol, self.cap = n_iter, tol, cap
        self.params: dict[str, BKTParams] = {}
        self.default = BKTParams()

    @staticmethod
    def _sequences(attempts: pd.DataFrame):
        df = attempts.sort_values(["learner_id", "timestamp"])
        for sid, g in df.groupby("skill_id"):
            keys, seqs = [], []
            for lid, h in g.groupby("learner_id", sort=False):
                keys.append(lid)
                seqs.append(h["correct"].to_numpy(dtype=float))
            yield sid, keys, seqs

    def fit(self, attempts: pd.DataFrame) -> "BKT":
        for sid, _, seqs in self._sequences(attempts):
            y, m = _pad(seqs)
            p = BKTParams()
            prev = -np.inf
            for _ in range(self.n_iter):
                gamma, xi01, ll = _forward_backward(y, m, p)
                trans_mask = m[:, 1:]
                denom_t = (gamma[:, :-1, 0] * trans_mask).sum()
                p = BKTParams(
                    L0=float(np.clip(gamma[:, 0, 1].mean(), 1e-3, 1 - 1e-3)),
                    T=float(np.clip((xi01 * trans_mask).sum() / max(denom_t, 1e-9), 1e-3, 0.999)),
                    G=float(np.clip((gamma[..., 0] * y * m).sum() / max((gamma[..., 0] * m).sum(), 1e-9), 1e-3, self.cap)),
                    S=float(np.clip((gamma[..., 1] * (1 - y) * m).sum() / max((gamma[..., 1] * m).sum(), 1e-9), 1e-3, self.cap)),
                )
                if ll - prev < self.tol * abs(ll):
                    break
                prev = ll
            self.params[str(sid)] = p
        return self

    def _filter(self, correct: np.ndarray, p: BKTParams):
        """Return P(correct) before each attempt and P(known) after the last one."""
        pk = p.L0
        preds = np.empty(len(correct))
        for i, y in enumerate(correct):
            preds[i] = pk * (1 - p.S) + (1 - pk) * p.G
            if y:
                post = pk * (1 - p.S) / (pk * (1 - p.S) + (1 - pk) * p.G)
            else:
                post = pk * p.S / (pk * p.S + (1 - pk) * (1 - p.G))
            pk = post + (1 - post) * p.T
        return preds, pk

    def predict_proba(self, attempts: pd.DataFrame) -> pd.Series:
        """One-step-ahead P(correct) for every row, using only earlier rows of the same skill."""
        df = attempts.sort_values(["learner_id", "timestamp"])
        out = pd.Series(np.nan, index=df.index)
        for (lid, sid), g in df.groupby(["learner_id", "skill_id"], sort=False):
            preds, _ = self._filter(g["correct"].to_numpy(dtype=bool), self.params.get(str(sid), self.default))
            out.loc[g.index] = preds
        return out.reindex(attempts.index)

    def mastery(self, attempts: pd.DataFrame) -> pd.DataFrame:
        df = attempts.sort_values(["learner_id", "timestamp"])
        rows = []
        for (lid, sid), g in df.groupby(["learner_id", "skill_id"], sort=False):
            _, pk = self._filter(g["correct"].to_numpy(dtype=bool), self.params.get(str(sid), self.default))
            rows.append({"learner_id": lid, "skill_id": sid, "p_mastery": pk})
        return pd.DataFrame(rows)
