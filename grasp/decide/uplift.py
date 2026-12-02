"""Targeting by expected benefit (uplift), not by risk.

Conventions: the outcome y is *bad* (1 = drifted). Uplift is the reduction in P(y=1) caused by
treatment: tau(x) = P(y=1 | x, T=0) - P(y=1 | x, T=1). Positive uplift = help helps.

Phase 1 (no randomised data yet): `AtheyLogisticUplift.prior()` encodes the field finding that
intermediate-risk learners benefit most and the very highest-risk may not benefit at all.
Phase 2 (pilot data): fit the same model, then T-/X-learners (and EconML causal forests if
installed), compared with Qini / AUUC.
"""

from __future__ import annotations

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit, logit
from sklearn.base import clone
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.linear_model import LogisticRegression


def _clip(p):
    return np.clip(p, 1e-4, 1 - 1e-4)


class RiskTargeting:
    """The status quo: rank by predicted risk. Kept as the comparison baseline."""

    name = "risk"

    def fit(self, X, t, y, p_base):
        return self

    def predict_uplift(self, X, p_base):
        return np.asarray(p_base, dtype=float)


class AtheyLogisticUplift:
    """Simple causal model on top of a baseline risk prediction (Athey, Keleher & Spiess).

        logit P(y=1 | p, T) = a + b * logit(p) + T * (c0 + c1 * p + c2 * p^2)

    The treatment term is a quadratic in baseline risk p, which is enough to express the
    inverted-U: benefit peaks at intermediate risk. Few parameters -> stable on small pilots.
    """

    name = "athey"

    def __init__(self, l2: float = 1e-2):
        self.l2 = l2
        self.theta = np.array([0.0, 1.0, 0.0, 0.0, 0.0])

    @classmethod
    def prior(cls, peak_reduction: float = 0.25, high_risk_cutoff: float = 0.85) -> "AtheyLogisticUplift":
        """Phase-1 model with no randomised data: tau(p) ~ peak * 4p(1-p), zero above the cutoff."""
        m = cls()
        m._prior = (peak_reduction, high_risk_cutoff)
        return m

    def _design(self, p_base, t):
        p = _clip(np.asarray(p_base, dtype=float))
        t = np.asarray(t, dtype=float)
        return p, np.column_stack([np.ones_like(p), logit(p), t, t * p, t * p ** 2])

    def fit(self, X, t, y, p_base):
        self.__dict__.pop("_prior", None)
        _, Z = self._design(p_base, t)
        y = np.asarray(y, dtype=float)

        def nll(th):
            z = Z @ th
            return np.sum(np.logaddexp(0, z) - y * z) / len(y) + self.l2 * np.sum(th[2:] ** 2)

        def grad(th):
            g = Z.T @ (expit(Z @ th) - y) / len(y)
            g[2:] += 2 * self.l2 * th[2:]
            return g

        self.theta = minimize(nll, self.theta, jac=grad, method="L-BFGS-B").x
        return self

    def predict_uplift(self, X, p_base):
        p = _clip(np.asarray(p_base, dtype=float))
        if hasattr(self, "_prior"):
            peak, cut = self._prior
            return np.where(p > cut, 0.0, peak * 4 * p * (1 - p))
        _, Z0 = self._design(p, np.zeros_like(p))
        _, Z1 = self._design(p, np.ones_like(p))
        return expit(Z0 @ self.theta) - expit(Z1 @ self.theta)


def _features(X, p_base):
    X = np.asarray(X, dtype=float) if X is not None else np.empty((len(p_base), 0))
    return np.column_stack([X, np.asarray(p_base, dtype=float)])


class TLearner:
    name = "t_learner"

    def __init__(self, base=None):
        self.base = base or HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_depth=3)

    def fit(self, X, t, y, p_base):
        F, t = _features(X, p_base), np.asarray(t)
        self.m0 = clone(self.base).fit(F[t == 0], y[t == 0])
        self.m1 = clone(self.base).fit(F[t == 1], y[t == 1])
        return self

    def predict_uplift(self, X, p_base):
        F = _features(X, p_base)
        return self.m0.predict_proba(F)[:, 1] - self.m1.predict_proba(F)[:, 1]


class XLearner:
    """Kunzel et al. X-learner with a propensity-weighted combination of the two CATE fits."""

    name = "x_learner"

    def __init__(self, outcome=None, effect=None):
        self.outcome = outcome or HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_depth=3)
        self.effect = effect or HistGradientBoostingRegressor(max_iter=200, learning_rate=0.05, max_depth=3)

    def fit(self, X, t, y, p_base):
        F, t, y = _features(X, p_base), np.asarray(t), np.asarray(y, dtype=float)
        m0 = clone(self.outcome).fit(F[t == 0], y[t == 0])
        m1 = clone(self.outcome).fit(F[t == 1], y[t == 1])
        # Imputed individual effects, expressed as uplift (reduction in bad outcome).
        d1 = m0.predict_proba(F[t == 1])[:, 1] - y[t == 1]
        d0 = y[t == 0] - m1.predict_proba(F[t == 0])[:, 1]
        self.tau1 = clone(self.effect).fit(F[t == 1], d1)
        self.tau0 = clone(self.effect).fit(F[t == 0], d0)
        self.prop = LogisticRegression(max_iter=1000).fit(F, t)
        return self

    def predict_uplift(self, X, p_base):
        F = _features(X, p_base)
        e = self.prop.predict_proba(F)[:, 1]
        return e * self.tau0.predict(F) + (1 - e) * self.tau1.predict(F)


class CausalForestUplift:
    """EconML CausalForestDML wrapper (optional dependency: `pip install grasp[causal]`)."""

    name = "causal_forest"

    def fit(self, X, t, y, p_base):
        from econml.dml import CausalForestDML
        F = _features(X, p_base)
        self.cf = CausalForestDML(discrete_treatment=True, random_state=0)
        self.cf.fit(np.asarray(y, dtype=float), np.asarray(t), X=F)
        return self

    def predict_uplift(self, X, p_base):
        return -self.cf.effect(_features(X, p_base)).ravel()


# --------------------------------------------------------------------------- evaluation

def qini_curve(uplift_score, t, y, bad_outcome: bool = True):
    """Qini curve on randomised data. Returns (fraction targeted, cumulative incremental gain).

    Gain at k = (good outcomes among top-k treated) - (good among top-k control) * n_t/n_c,
    where "good" means y = 0 when y is a bad outcome.
    """
    order = np.argsort(-np.asarray(uplift_score))
    t = np.asarray(t)[order]
    good = (1 - np.asarray(y)[order]) if bad_outcome else np.asarray(y)[order]
    nt, nc = np.cumsum(t), np.cumsum(1 - t)
    gt, gc = np.cumsum(good * t), np.cumsum(good * (1 - t))
    gain = gt - gc * np.divide(nt, nc, out=np.zeros_like(nt, dtype=float), where=nc > 0)
    frac = np.arange(1, len(t) + 1) / len(t)
    return np.concatenate([[0], frac]), np.concatenate([[0], gain])


def auuc(uplift_score, t, y, bad_outcome: bool = True, normalize: bool = True) -> float:
    """Area between the Qini curve and the random-targeting diagonal."""
    x, g = qini_curve(uplift_score, t, y, bad_outcome)
    trapezoid = getattr(np, "trapezoid", None) or np.trapz
    area = trapezoid(g, x) - 0.5 * g[-1]
    return float(area / len(t)) if normalize else float(area)


def policy_value(true_uplift, uplift_score, budget_frac: float) -> float:
    """Mean true uplift captured when treating the top `budget_frac` by score (simulation only)."""
    k = max(1, int(len(true_uplift) * budget_frac))
    top = np.argsort(-np.asarray(uplift_score))[:k]
    return float(np.asarray(true_uplift)[top].sum() / len(true_uplift))


MODELS = {"risk": RiskTargeting, "athey": AtheyLogisticUplift, "t_learner": TLearner, "x_learner": XLearner,
          "causal_forest": CausalForestUplift}
