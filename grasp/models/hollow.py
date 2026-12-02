"""Hollow-mastery detector.

Hollow mastery = practice looks mastered, but the learner cannot reproduce it unassisted.
Typing and timing signals can be forged (timing-forgery attacks, 2026), so this detector never
produces a misconduct flag. Its only output is "schedule a short unassisted check for this
learner on this skill", and a low check result routes the learner back to practice.

Three modes, in the order a deployment moves through them:
1. rule    - transparent weighted score, used before any check results exist
2. anomaly - isolation forest over the same features (no labels needed)
3. supervised - classifier trained on the practice-vs-check gap label once the pilot has it
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from grasp.features.attempts import HOLLOW_FEATURES, add_attempt_features, hollow_features
from grasp.models.common import binary_report, make_tabular
from grasp.models.labels import hollow_mastery_labels

# Rule weights: direction chosen so higher = more hollow-looking. Kept small and readable so a
# mentor can see exactly why a check was scheduled.
RULE_WEIGHTS = {
    "unsup_speed_z": -0.8,        # much faster than the item usually takes
    "unsup_speed_self_z": -0.6,   # much faster than this learner usually is
    "paste_mean": 2.5,            # answers mostly pasted
    "linearity_mean": 2.0,        # typed start-to-finish without revision (transcription-like)
    "fast_correct_rate": 2.0,     # fast *and* correct
    "sup_minus_unsup_correct": -1.5,  # worse when supervised
}


class HollowDetector:
    def __init__(self, mode: str = "rule", threshold: float | None = None, min_practice_correct: float = 0.7,
                 model: str = "logistic", seed: int = 0):
        self.mode, self.threshold, self.min_pc, self.kind, self.seed = mode, threshold, min_practice_correct, model, seed
        self.model = None
        self.ref_mean = self.ref_std = None

    def _features(self, attempts):
        if "rt_self_z" not in attempts:
            attempts = add_attempt_features(attempts)
        return hollow_features(attempts)

    def _rule_score(self, f: pd.DataFrame) -> np.ndarray:
        return sum(w * f[c].to_numpy(dtype=float) for c, w in RULE_WEIGHTS.items())

    def fit(self, attempts: pd.DataFrame, checks: pd.DataFrame | None = None) -> "HollowDetector":
        f = self._features(attempts)
        if self.mode == "rule":
            s = self._rule_score(f)
            if self.threshold is None:
                self.threshold = float(np.quantile(s, 0.9))   # default: check the top decile
        elif self.mode == "anomaly":
            X = f[HOLLOW_FEATURES].to_numpy(dtype=float)
            self.model = IsolationForest(n_estimators=200, contamination="auto", random_state=self.seed).fit(X)
            s = -self.model.score_samples(X)
            self.threshold = self.threshold or float(np.quantile(s, 0.9))
        elif self.mode == "supervised":
            if checks is None:
                raise ValueError("supervised mode needs check results")
            lab = hollow_mastery_labels(attempts, checks)
            d = f.merge(lab[["learner_id", "skill_id", "hollow"]], on=["learner_id", "skill_id"])
            self.model = make_tabular(self.kind, self.seed).fit(d[HOLLOW_FEATURES].to_numpy(dtype=float), d["hollow"])
            self.threshold = self.threshold or 0.5
        else:
            raise ValueError(self.mode)
        return self

    def score(self, attempts: pd.DataFrame) -> pd.DataFrame:
        f = self._features(attempts)
        X = f[HOLLOW_FEATURES].to_numpy(dtype=float)
        if self.mode == "rule":
            s = self._rule_score(f)
        elif self.mode == "anomaly":
            s = -self.model.score_samples(X)
        else:
            s = self.model.predict_proba(X)[:, 1]
        out = f[["learner_id", "skill_id", "practice_correct"]].copy()
        out["hollow_score"] = s
        # Only learners whose practice *looks* mastered are candidates for a check.
        out["schedule_check"] = (s >= self.threshold) & (f["practice_correct"] >= self.min_pc)
        out["reasons"] = [self._reasons(r) for r in f.itertuples(index=False)]
        return out

    @staticmethod
    def _reasons(r) -> list[str]:
        why = []
        if r.unsup_speed_z < -1.0:
            why.append("completed much faster than this item usually takes")
        if r.unsup_speed_self_z < -1.0:
            why.append("much faster than the learner's own usual pace")
        if r.paste_mean > 0.4:
            why.append("written answers were mostly pasted")
        if r.linearity_mean > 0.85:
            why.append("answers typed straight through without revision")
        if r.sup_minus_unsup_correct < -0.3:
            why.append("lower correctness on supervised items")
        return why

    def evaluate(self, attempts: pd.DataFrame, checks: pd.DataFrame) -> dict:
        lab = hollow_mastery_labels(attempts, checks)
        s = self.score(attempts).merge(lab[["learner_id", "skill_id", "hollow"]])
        rep = binary_report(s["hollow"], s["hollow_score"])
        flagged = s["schedule_check"]
        rep["checks_scheduled_share"] = round(float(flagged.mean()), 4)
        rep["check_yield"] = round(float(s.loc[flagged, "hollow"].mean()) if flagged.any() else 0.0, 4)
        return rep
