"""Drifting model: predicts withdrawal, failure or sustained inactivity from weekly activity.

Training stacks weekly snapshots (each uses only data up to its week), so the same model can be
scored at any point in the term and evaluated for lead time.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from grasp.features.weekly import WEEKLY_FEATURES, weekly_sequences, weekly_snapshot
from grasp.models.common import GRUClassifier, binary_report, make_tabular


class DriftModel:
    def __init__(self, model: str = "lgbm", weeks: tuple[int, ...] = (3, 4, 5, 6, 7, 8), seed: int = 0):
        self.kind, self.weeks, self.seed = model, weeks, seed
        self.model = None
        self.seq_len = max(weeks)

    def _xy(self, learners: pd.DataFrame, weekly: pd.DataFrame, week: int):
        if self.kind == "gru":
            X, ids = weekly_sequences(weekly, week, learners["learner_id"])
            # Left-pad to a fixed length so one network serves every snapshot week.
            if X.shape[1] < self.seq_len:
                X = np.concatenate([np.zeros((X.shape[0], self.seq_len - X.shape[1], X.shape[2]), np.float32), X], 1)
            return X[:, -self.seq_len:], learners.set_index("learner_id").loc[ids, "drift_outcome"].to_numpy(), ids
        snap = weekly_snapshot(weekly, week).merge(learners[["learner_id", "drift_outcome"]])
        return snap[WEEKLY_FEATURES].to_numpy(dtype=float), snap["drift_outcome"].to_numpy(), list(snap["learner_id"])

    def fit(self, learners: pd.DataFrame, weekly: pd.DataFrame) -> "DriftModel":
        parts = [self._xy(learners, weekly, w) for w in self.weeks]
        X = np.concatenate([p[0] for p in parts])
        y = np.concatenate([p[1] for p in parts]).astype(int)
        self.model = GRUClassifier(seed=self.seed) if self.kind == "gru" else make_tabular(self.kind, self.seed)
        self.model.fit(X, y)
        return self

    def score(self, learners: pd.DataFrame, weekly: pd.DataFrame, week: int) -> pd.DataFrame:
        X, _, ids = self._xy(learners, weekly, week)
        return pd.DataFrame({"learner_id": ids, "week": week, "p_drift": self.model.predict_proba(X)[:, 1]})

    def evaluate(self, learners: pd.DataFrame, weekly: pd.DataFrame, week: int) -> dict:
        X, y, _ = self._xy(learners, weekly, week)
        return {"model": self.kind, "week": week, **binary_report(y, self.model.predict_proba(X)[:, 1])}

    def lead_time(self, learners: pd.DataFrame, weekly: pd.DataFrame, threshold: float,
                  weeks: range | None = None) -> dict:
        """Weeks between the first alarm (p >= threshold) and the learner's last active week,
        for learners who did drift. Larger is better: more time to act."""
        weeks = weeks or range(2, int(weekly["week"].max()) + 1)
        first_alarm: dict[str, int] = {}
        for w in weeks:
            s = self.score(learners, weekly, w)
            for lid in s.loc[s["p_drift"] >= threshold, "learner_id"]:
                first_alarm.setdefault(lid, w)
        active = weekly[weekly["clicks"] > 0].groupby("learner_id")["week"].max()
        drifted = learners.loc[learners["drift_outcome"] == 1, "learner_id"]
        leads = [active.get(l, 0) - first_alarm[l] for l in drifted if l in first_alarm]
        false_alarms = sum(1 for l in first_alarm if l not in set(drifted))
        return {
            "threshold": threshold,
            "drifted": int(len(drifted)),
            "caught": int(len(leads)),
            "recall": round(len(leads) / max(len(drifted), 1), 4),
            "median_lead_weeks": float(np.median(leads)) if leads else None,
            "mean_lead_weeks": round(float(np.mean(leads)), 2) if leads else None,
            "false_alarms": int(false_alarms),
        }
