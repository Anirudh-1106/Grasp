"""Causal effect estimation for the pilot: treated vs. randomised holdout.

Primary outcomes: course completion and score on unassisted, supervised assessments.
All estimates are intention-to-treat (by assigned arm, whatever help was actually delivered).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd
from scipy import stats


@dataclass
class Effect:
    outcome: str
    estimator: str
    estimate: float
    se: float
    ci_low: float
    ci_high: float
    p_value: float
    n_treated: int
    n_control: int
    mean_treated: float
    mean_control: float

    def as_dict(self):
        return {k: (round(v, 5) if isinstance(v, float) else v) for k, v in asdict(self).items()}


def _effect(outcome, est_name, est, se, nt, nc, mt, mc, alpha=0.05) -> Effect:
    z = stats.norm.ppf(1 - alpha / 2)
    p = 2 * (1 - stats.norm.cdf(abs(est / se))) if se > 0 else float("nan")
    return Effect(outcome, est_name, float(est), float(se), float(est - z * se), float(est + z * se), float(p),
                  int(nt), int(nc), float(mt), float(mc))


def diff_in_means(y, treated, outcome: str = "outcome", alpha: float = 0.05) -> Effect:
    """Neyman estimator with the conservative (unpooled) variance."""
    y, t = np.asarray(y, dtype=float), np.asarray(treated).astype(bool)
    yt, yc = y[t], y[~t]
    se = np.sqrt(yt.var(ddof=1) / len(yt) + yc.var(ddof=1) / len(yc))
    return _effect(outcome, "diff_in_means", yt.mean() - yc.mean(), se, len(yt), len(yc), yt.mean(), yc.mean(), alpha)


def lin_adjusted(y, treated, X, outcome: str = "outcome", alpha: float = 0.05) -> Effect:
    """Lin (2013) regression adjustment: y ~ t + Xc + t*Xc with HC2 robust standard errors.
    Pre-treatment covariates only; never worse asymptotically than the unadjusted estimate."""
    y = np.asarray(y, dtype=float)
    t = np.asarray(treated).astype(float)
    X = np.asarray(X, dtype=float)
    if X.ndim == 1:
        X = X[:, None]
    Xc = X - X.mean(0)
    Z = np.column_stack([np.ones_like(t), t, Xc, t[:, None] * Xc])
    beta, *_ = np.linalg.lstsq(Z, y, rcond=None)
    resid = y - Z @ beta
    ZtZ_inv = np.linalg.pinv(Z.T @ Z)
    h = np.einsum("ij,jk,ik->i", Z, ZtZ_inv, Z)
    meat = (Z * (resid ** 2 / np.clip(1 - h, 1e-8, None))[:, None]).T @ Z
    V = ZtZ_inv @ meat @ ZtZ_inv
    tb = t.astype(bool)
    return _effect(outcome, "lin_adjusted", beta[1], np.sqrt(V[1, 1]), tb.sum(), (~tb).sum(),
                   y[tb].mean(), y[~tb].mean(), alpha)


def mde_binary(baseline_rate: float, n_total: int, holdout_fraction: float = 0.10,
               alpha: float = 0.05, power: float = 0.80) -> float:
    """Minimum detectable effect (absolute percentage points) for a binary outcome."""
    nt, nc = n_total * (1 - holdout_fraction), n_total * holdout_fraction
    z = stats.norm.ppf(1 - alpha / 2) + stats.norm.ppf(power)
    return float(z * np.sqrt(baseline_rate * (1 - baseline_rate) * (1 / nt + 1 / nc)))


def mde_continuous(sd: float, n_total: int, holdout_fraction: float = 0.10, alpha: float = 0.05,
                   power: float = 0.80, r2: float = 0.0) -> float:
    """MDE for a continuous outcome; r2 is the share of variance explained by covariates."""
    nt, nc = n_total * (1 - holdout_fraction), n_total * holdout_fraction
    z = stats.norm.ppf(1 - alpha / 2) + stats.norm.ppf(power)
    return float(z * sd * np.sqrt((1 - r2) * (1 / nt + 1 / nc)))


def required_n_binary(baseline_rate: float, effect: float, holdout_fraction: float = 0.10,
                      alpha: float = 0.05, power: float = 0.80) -> int:
    z = stats.norm.ppf(1 - alpha / 2) + stats.norm.ppf(power)
    k = 1 / (1 - holdout_fraction) + 1 / holdout_fraction
    return int(np.ceil(k * baseline_rate * (1 - baseline_rate) * (z / effect) ** 2))


def holm(pvalues: list[float]) -> list[float]:
    p = np.asarray(pvalues, dtype=float)
    order = np.argsort(p)
    adj = np.empty_like(p)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, (len(p) - rank) * p[i])
        adj[i] = min(1.0, running)
    return adj.tolist()


def subgroup_effects(df: pd.DataFrame, outcome: str, group_col: str, arm_col: str = "treated",
                     higher_is_better: bool = True, min_n: int = 20) -> pd.DataFrame:
    """Effect per subgroup with Holm-adjusted p-values and an explicit 'made worse' flag."""
    rows = []
    for g, d in df.groupby(group_col):
        if d[arm_col].sum() < min_n or (~d[arm_col].astype(bool)).sum() < min_n:
            rows.append({"group": g, "n": len(d), "estimate": np.nan, "note": "too few learners"})
            continue
        e = diff_in_means(d[outcome], d[arm_col], outcome)
        rows.append({"group": g, "n": len(d), "estimate": e.estimate, "ci_low": e.ci_low, "ci_high": e.ci_high,
                     "p_value": e.p_value})
    out = pd.DataFrame(rows)
    ok = out["estimate"].notna()
    if ok.any():
        out.loc[ok, "p_holm"] = holm(out.loc[ok, "p_value"].tolist())
        sign = 1 if higher_is_better else -1
        harmful = (sign * out.loc[ok, "estimate"] < 0) & (out.loc[ok, "p_holm"] < 0.05)
        out.loc[ok, "made_worse"] = harmful
    out.insert(0, "dimension", group_col)
    return out


def heterogeneity_test(df: pd.DataFrame, outcome: str, group_col: str, arm_col: str = "treated") -> dict:
    """Wald test that subgroup effects are equal (chi-square on inverse-variance-weighted effects)."""
    effs, ses = [], []
    for _, d in df.groupby(group_col):
        if d[arm_col].sum() > 1 and (~d[arm_col].astype(bool)).sum() > 1:
            e = diff_in_means(d[outcome], d[arm_col])
            effs.append(e.estimate)
            ses.append(e.se)
    if len(effs) < 2:
        return {"groups": len(effs), "chi2": float("nan"), "p_value": float("nan")}
    w = 1 / np.square(ses)
    pooled = np.sum(w * effs) / w.sum()
    chi2 = float(np.sum(w * (np.asarray(effs) - pooled) ** 2))
    return {"groups": len(effs), "chi2": chi2, "p_value": float(1 - stats.chi2.cdf(chi2, len(effs) - 1))}
