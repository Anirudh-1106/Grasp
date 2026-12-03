"""Course-level weekly features for the drifting model.

A snapshot at week w uses only weeks <= w, so a model trained on snapshots can be evaluated for
lead time: how many weeks before the outcome it raises a useful alarm.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

WEEKLY_FEATURES = [
    "clicks_last", "clicks_mean3", "clicks_trend3", "clicks_vs_baseline", "sessions_last",
    "deadlines_missed_cum", "deadlines_missed_last3", "assess_last", "assess_trend",
    "days_since_active", "inactive_weeks_cum", "week",
]
SEQ_FEATURES = ["clicks_log", "sessions", "deadlines_missed", "assess_filled", "days_since_active_s"]


def weekly_snapshot(weekly: pd.DataFrame, week: int) -> pd.DataFrame:
    w = weekly[weekly["week"] <= week].sort_values(["learner_id", "week"]).copy()
    # Columns built from database rows can arrive as object dtype (None mixed in, driver types);
    # numpy ufuncs downstream need real floats.
    for col in ("clicks", "sessions", "deadlines_missed", "days_since_active", "assessment_score"):
        if col in w:
            w[col] = pd.to_numeric(w[col], errors="coerce")
    g = w.groupby("learner_id", sort=False)
    out = g.agg(
        clicks_last=("clicks", "last"),
        sessions_last=("sessions", "last"),
        deadlines_missed_cum=("deadlines_missed", "sum"),
        days_since_active=("days_since_active", "last"),
    )
    last3 = g.tail(3).copy()
    last3["pos"] = last3.groupby("learner_id", sort=False).cumcount().astype(float)
    g3 = last3.groupby("learner_id", sort=False)
    out["clicks_mean3"] = g3["clicks"].mean()
    out["deadlines_missed_last3"] = g3["deadlines_missed"].sum()
    # Least-squares slope of clicks over the last three weeks.
    pm = g3["pos"].transform("mean")
    num = ((last3["pos"] - pm) * (last3["clicks"] - g3["clicks"].transform("mean"))).groupby(last3["learner_id"]).sum()
    den = ((last3["pos"] - pm) ** 2).groupby(last3["learner_id"]).sum()
    out["clicks_trend3"] = (num / den.where(den > 0)).fillna(0.0)
    baseline = g.head(3).groupby("learner_id", sort=False)["clicks"].mean()
    out["clicks_vs_baseline"] = (out["clicks_mean3"] + 1) / (baseline + 1)
    out["inactive_weeks_cum"] = (w["clicks"] == 0).groupby(w["learner_id"]).sum().astype(int)
    a = w.dropna(subset=["assessment_score"]).groupby("learner_id", sort=False)["assessment_score"]
    first, last, cnt = a.first(), a.last(), a.size()
    out["assess_last"] = last.reindex(out.index)
    out["assess_trend"] = (last - first).where(cnt >= 2).reindex(out.index).fillna(0.0)
    out["week"] = week
    fill = out["assess_last"].median() if out["assess_last"].notna().any() else 0.5
    out["assess_last"] = out["assess_last"].fillna(fill)
    out[WEEKLY_FEATURES] = out[WEEKLY_FEATURES].astype(float)
    return out.reset_index()[["learner_id"] + WEEKLY_FEATURES]


def weekly_sequences(weekly: pd.DataFrame, week: int, learner_ids=None) -> tuple[np.ndarray, list[str]]:
    """Return a (n_learners, week, n_features) tensor of per-week activity for sequence models."""
    w = weekly[weekly["week"] <= week].copy()
    w["clicks_log"] = np.log1p(w["clicks"])
    w["assess_filled"] = w.groupby("learner_id")["assessment_score"].ffill().fillna(0.5)
    w["days_since_active_s"] = w["days_since_active"] / 28.0
    ids = list(learner_ids) if learner_ids is not None else sorted(w["learner_id"].unique())
    pivot = w.set_index(["learner_id", "week"])[SEQ_FEATURES]
    full = pd.MultiIndex.from_product([ids, range(1, week + 1)], names=["learner_id", "week"])
    arr = pivot.reindex(full).fillna(0.0).to_numpy(dtype=np.float32)
    return arr.reshape(len(ids), week, len(SEQ_FEATURES)), ids
