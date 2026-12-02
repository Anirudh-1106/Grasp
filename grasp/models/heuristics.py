"""Transparent fallbacks used until trained models are registered.

An institution can start with "Detect and dashboards only" on day one. These rules are simple
on purpose; they are replaced by trained models (grasp train) as soon as data allows.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from grasp.features.weekly import weekly_snapshot
from grasp.models.labels import mastery_attempt


class HeuristicStruggle:
    """Risk rises with attempts made without mastery and with low recent correctness."""

    def __init__(self, k: int = 5, run: int = 3):
        self.k, self.run = k, run

    def score_current(self, attempts: pd.DataFrame) -> pd.DataFrame:
        rows = []
        for (lid, sid), g in attempts.sort_values("attempt_number").groupby(["learner_id", "skill_id"], sort=False):
            c = g["correct"].to_numpy(dtype=bool)
            if len(c) < self.k or mastery_attempt(c, self.run) is not None:
                continue
            recent = c[-5:].mean()
            hints = g["hint_count"].fillna(0).tail(5).mean()
            z = -1.0 + 0.25 * (len(c) - self.k) - 2.5 * (recent - 0.5) + 0.3 * hints
            rows.append({"learner_id": lid, "skill_id": sid, "p_struggle": float(1 / (1 + np.exp(-z)))})
        return pd.DataFrame(rows, columns=["learner_id", "skill_id", "p_struggle"])


class HeuristicDrift:
    """Risk from inactivity, falling activity versus own baseline, and missed deadlines."""

    def score(self, learners: pd.DataFrame, weekly: pd.DataFrame, week: int) -> pd.DataFrame:
        s = weekly_snapshot(weekly, week)
        z = (-2.0 + 0.12 * s["days_since_active"] - 1.2 * np.log(s["clicks_vs_baseline"].clip(0.05, 5))
             + 0.6 * s["deadlines_missed_last3"])
        return pd.DataFrame({"learner_id": s["learner_id"], "week": week, "p_drift": 1 / (1 + np.exp(-z))})
