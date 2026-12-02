"""Explanations for mentors: why was this learner prioritised?

* LightGBM: exact TreeSHAP values via `predict(..., pred_contrib=True)` (no extra dependency).
* Linear pipelines: coefficient x standardised value, which is the exact SHAP value for a
  linear model with independent features.
* Anything else: SHAP's model-agnostic explainer if installed, otherwise single-feature occlusion
  against the background mean.
Contributions are in log-odds; `reasons()` turns the top ones into plain sentences.
"""

from __future__ import annotations

import numpy as np

FEATURE_TEXT = {
    "clicks_last": "activity last week",
    "clicks_mean3": "activity over the last three weeks",
    "clicks_trend3": "trend in activity",
    "clicks_vs_baseline": "activity compared with their own usual level",
    "sessions_last": "study sessions last week",
    "deadlines_missed_cum": "deadlines missed so far",
    "deadlines_missed_last3": "deadlines missed recently",
    "assess_last": "most recent assessment score",
    "assess_trend": "change in assessment scores",
    "days_since_active": "days since last activity",
    "inactive_weeks_cum": "weeks with no activity",
    "week": "point in the term",
    "correct_rate": "share of correct attempts",
    "max_streak": "longest run of correct answers",
    "hint_mean": "hints used per attempt",
    "rt_item_z_mean": "time taken compared with other learners",
    "wrong_after_hint_rate": "errors right after using a hint",
}


def contributions(model, X: np.ndarray, background: np.ndarray | None = None) -> np.ndarray:
    X = np.asarray(X, dtype=float)
    est = model
    if hasattr(model, "booster_"):                       # LightGBM sklearn API
        return model.predict(X, pred_contrib=True)[:, :-1]
    if hasattr(model, "steps"):                          # sklearn Pipeline(StandardScaler, LogisticRegression)
        scaler, est = model.steps[0][1], model.steps[-1][1]
        if hasattr(est, "coef_") and hasattr(scaler, "transform"):
            return scaler.transform(X) * est.coef_[0]
    if hasattr(est, "coef_"):
        return (X - (background.mean(0) if background is not None else 0)) * est.coef_[0]
    try:
        import shap
        bg = background if background is not None else X
        return shap.Explainer(lambda z: model.predict_proba(z)[:, 1], bg[:100])(X).values
    except ImportError:
        pass
    base = (background if background is not None else X).mean(0)
    p = model.predict_proba(X)[:, 1]
    out = np.zeros_like(X)
    for j in range(X.shape[1]):
        Xo = X.copy()
        Xo[:, j] = base[j]
        out[:, j] = _logit(p) - _logit(model.predict_proba(Xo)[:, 1])
    return out


def _logit(p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def reasons(contrib_row: np.ndarray, feature_names: list[str], values: np.ndarray | None = None, k: int = 3) -> list[str]:
    """Top-k features pushing risk *up*, as short sentences."""
    order = np.argsort(-contrib_row)[:k]
    out = []
    for j in order:
        if contrib_row[j] <= 0:
            break
        name = feature_names[j]
        text = FEATURE_TEXT.get(name, name.replace("_", " "))
        val = f" ({values[j]:.2g})" if values is not None else ""
        out.append(f"{text}{val} raised priority")
    return out


__all__ = ["contributions", "reasons", "FEATURE_TEXT"]
