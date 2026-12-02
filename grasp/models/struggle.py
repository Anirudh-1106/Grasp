"""Early unproductive-struggle (wheel-spinning) detector.

Predicts, after the first k attempts on a skill, whether the learner will fail the mastery
criterion within the window. Only sequences that have *not yet* mastered the skill by attempt k
are scored: once mastered, there is nothing to detect.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from grasp.features.attempts import EARLY_FEATURES, add_attempt_features, early_sequence_features
from grasp.models.common import GRUClassifier, binary_report, make_tabular
from grasp.models.labels import WheelSpinRule, mastery_attempt, wheel_spin_labels

SEQ_COLS = ["correct", "hint_count", "hint_before_attempt", "rt_item_z", "rt_self_z", "item_difficulty"]


def _eligible(attempts: pd.DataFrame, k: int, rule: WheelSpinRule) -> pd.DataFrame:
    """Learner-skill pairs with >= k attempts and no mastery within the first k."""
    rows = []
    for (lid, sid), g in attempts.sort_values("attempt_number").groupby(["learner_id", "skill_id"], sort=False):
        c = g["correct"].to_numpy(dtype=bool)
        if len(c) >= k and mastery_attempt(c[:k], rule.run) is None:
            rows.append((lid, sid))
    return pd.DataFrame(rows, columns=["learner_id", "skill_id"])


def sequence_tensor(attempts: pd.DataFrame, pairs: pd.DataFrame, k: int) -> np.ndarray:
    df = attempts.sort_values("attempt_number")
    df = df.merge(pairs, on=["learner_id", "skill_id"])
    df = df.groupby(["learner_id", "skill_id"], sort=False).head(k)
    df = pairs.merge(df, on=["learner_id", "skill_id"], how="left")
    df["pos"] = df.groupby(["learner_id", "skill_id"], sort=False).cumcount()
    full = pd.MultiIndex.from_frame(pairs).repeat(k)
    vals = df.set_index(["learner_id", "skill_id", "pos"])[SEQ_COLS].astype(float)
    idx = pd.MultiIndex.from_arrays([full.get_level_values(0), full.get_level_values(1), np.tile(np.arange(k), len(pairs))])
    return vals.reindex(idx).fillna(0.0).to_numpy(dtype=np.float32).reshape(len(pairs), k, len(SEQ_COLS))


class StruggleDetector:
    def __init__(self, k: int = 5, model: str = "lgbm", rule: WheelSpinRule = WheelSpinRule(), seed: int = 0):
        self.k, self.kind, self.rule, self.seed = k, model, rule, seed
        self.model = None

    def dataset(self, attempts: pd.DataFrame):
        if "rt_self_z" not in attempts:
            attempts = add_attempt_features(attempts)
        labels = wheel_spin_labels(attempts, self.rule).dropna(subset=["wheel_spin"])
        pairs = _eligible(attempts, self.k, self.rule).merge(labels[["learner_id", "skill_id", "wheel_spin"]])
        if self.kind == "gru":
            X = sequence_tensor(attempts, pairs[["learner_id", "skill_id"]], self.k)
        else:
            feats = early_sequence_features(attempts.merge(pairs[["learner_id", "skill_id"]]), self.k)
            pairs = pairs.merge(feats, on=["learner_id", "skill_id"])
            X = pairs[EARLY_FEATURES].to_numpy(dtype=float)
        return X, pairs["wheel_spin"].to_numpy(dtype=int), pairs[["learner_id", "skill_id"]]

    def fit(self, attempts: pd.DataFrame) -> "StruggleDetector":
        X, y, _ = self.dataset(attempts)
        if len(np.unique(y)) < 2:
            raise ValueError("training data has a single class; need wheel-spinning and mastered sequences")
        self.model = GRUClassifier(seed=self.seed) if self.kind == "gru" else make_tabular(self.kind, self.seed)
        self.model.fit(X, y)
        return self

    def evaluate(self, attempts: pd.DataFrame) -> dict:
        X, y, _ = self.dataset(attempts)
        return {"k": self.k, "model": self.kind, **binary_report(y, self.model.predict_proba(X)[:, 1])}

    def score_current(self, attempts: pd.DataFrame) -> pd.DataFrame:
        """Live scoring: risk for each unmastered learner-skill with >= k attempts so far."""
        if "rt_self_z" not in attempts:
            attempts = add_attempt_features(attempts)
        pairs = _eligible(attempts, self.k, self.rule)
        if pairs.empty:
            return pairs.assign(p_struggle=[])
        mastered = wheel_spin_labels(attempts, self.rule)
        pairs = pairs.merge(mastered[["learner_id", "skill_id", "mastered_at"]])
        pairs = pairs[pairs["mastered_at"] < 0].drop(columns="mastered_at")
        if pairs.empty:
            return pairs.assign(p_struggle=[])
        if self.kind == "gru":
            X = sequence_tensor(attempts, pairs, self.k)
        else:
            feats = early_sequence_features(attempts.merge(pairs), self.k)
            pairs = pairs.merge(feats, on=["learner_id", "skill_id"])
            X = pairs[EARLY_FEATURES].to_numpy(dtype=float)
        return pairs[["learner_id", "skill_id"]].assign(p_struggle=self.model.predict_proba(X)[:, 1])


def attempts_to_detection(train: pd.DataFrame, test: pd.DataFrame, ks=(3, 4, 5, 6, 7),
                          models=("logistic", "lgbm", "gru"), seed: int = 0) -> pd.DataFrame:
    """How early (in attempts) each model reaches useful precision."""
    train = add_attempt_features(train)
    test = add_attempt_features(test)
    rows = []
    for k in ks:
        for m in models:
            try:
                det = StruggleDetector(k=k, model=m, seed=seed).fit(train)
                rows.append(det.evaluate(test))
            except ValueError as exc:
                rows.append({"k": k, "model": m, "error": str(exc)})
    return pd.DataFrame(rows)
