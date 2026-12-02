"""Thompson-sampling contextual bandit for choosing *which* intervention to deliver.

Linear-Gaussian model per arm (Bayesian ridge), Thompson sampling, and a fixed exploration
floor: every arm keeps at least `floor / K` probability, so effect estimates stay unbiased
and off-policy evaluation of new policies remains possible. Every decision logs its
propensity.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class Decision:
    arm: str
    propensity: float
    probabilities: dict[str, float]
    explored: bool


@dataclass
class _ArmPosterior:
    d: int
    lam: float
    A: np.ndarray = field(init=False)
    b: np.ndarray = field(init=False)
    n: int = 0

    def __post_init__(self):
        self.A = self.lam * np.eye(self.d)
        self.b = np.zeros(self.d)

    def update(self, x, r):
        self.A += np.outer(x, x)
        self.b += r * x
        self.n += 1

    def mean_cov(self, noise):
        cov = np.linalg.inv(self.A)
        return cov @ self.b, noise ** 2 * cov


class ThompsonBandit:
    def __init__(self, arms: list[str], n_features: int, floor: float = 0.1, noise: float = 0.5,
                 prior_strength: float = 1.0, seed: int = 0, propensity_samples: int = 500):
        if not 0 <= floor <= 1:
            raise ValueError("floor must be in [0, 1]")
        self.arms = list(arms)
        self.d = n_features + 1      # + intercept
        self.floor, self.noise, self.ps = floor, noise, propensity_samples
        self.post = {a: _ArmPosterior(self.d, prior_strength) for a in self.arms}
        self.rng = np.random.default_rng(seed)

    def _x(self, context) -> np.ndarray:
        return np.concatenate([[1.0], np.asarray(context, dtype=float).ravel()])

    def _sample_scores(self, x, n):
        scores = np.empty((n, len(self.arms)))
        for j, a in enumerate(self.arms):
            mu, cov = self.post[a].mean_cov(self.noise)
            w = self.rng.multivariate_normal(mu, cov, size=n, check_valid="ignore")
            scores[:, j] = w @ x
        return scores

    def probabilities(self, context) -> dict[str, float]:
        """P(choose arm) = floor/K + (1-floor) * P_TS(arm is best), estimated by sampling."""
        x = self._x(context)
        best = np.argmax(self._sample_scores(x, self.ps), axis=1)
        p_ts = np.bincount(best, minlength=len(self.arms)) / self.ps
        k = len(self.arms)
        p = self.floor / k + (1 - self.floor) * p_ts
        return dict(zip(self.arms, p / p.sum()))

    def choose(self, context) -> Decision:
        probs = self.probabilities(context)
        explored = self.rng.random() < self.floor
        if explored:
            arm = self.arms[int(self.rng.integers(len(self.arms)))]
        else:
            x = self._x(context)
            arm = self.arms[int(np.argmax(self._sample_scores(x, 1)[0]))]
        return Decision(arm=arm, propensity=probs[arm], probabilities=probs, explored=explored)

    def update(self, context, arm: str, reward: float):
        self.post[arm].update(self._x(context), float(reward))

    def expected_rewards(self, context) -> dict[str, float]:
        x = self._x(context)
        return {a: float(self.post[a].mean_cov(self.noise)[0] @ x) for a in self.arms}

    def state(self) -> dict:
        return {a: {"n": p.n, "A": p.A.tolist(), "b": p.b.tolist()} for a, p in self.post.items()}

    def load_state(self, state: dict):
        for a, s in state.items():
            self.post[a].A = np.array(s["A"])
            self.post[a].b = np.array(s["b"])
            self.post[a].n = s["n"]
