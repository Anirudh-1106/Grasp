from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from grasp.features import add_attempt_features, early_sequence_features, hollow_features, weekly_snapshot
from grasp.models.labels import (
    WheelSpinRule, drifting_labels, hollow_mastery_labels, mastery_attempt, productive_struggle_labels,
    wheel_spin_labels,
)


def _attempts(seq, learner="L1", skill="S1"):
    t0 = datetime(2026, 1, 1)
    return pd.DataFrame({
        "learner_id": learner, "course_id": "C", "skill_id": skill,
        "item_id": [f"{skill}-{i}" for i in range(len(seq))],
        "timestamp": [t0 + timedelta(minutes=i) for i in range(len(seq))],
        "attempt_number": range(1, len(seq) + 1), "correct": seq,
        "response_time_s": 30.0, "item_difficulty": 0.0, "hint_count": 0, "hint_before_attempt": False,
    })


def test_mastery_attempt():
    assert mastery_attempt(np.array([0, 1, 1, 1]), 3) == 4
    assert mastery_attempt(np.array([1, 1, 0, 1]), 3) is None


def test_wheel_spin_label_and_censoring():
    mastered = _attempts([False, True, True, True], skill="A")
    spinning = _attempts([False, True] * 6, skill="B")
    censored = _attempts([False, False, True], skill="C")
    lab = wheel_spin_labels(pd.concat([mastered, spinning, censored])).set_index("skill_id")
    assert lab.loc["A", "wheel_spin"] == 0
    assert lab.loc["B", "wheel_spin"] == 1
    assert np.isnan(lab.loc["C", "wheel_spin"])


def test_label_variants_differ():
    seq = _attempts([False] * 8 + [True] * 3)       # mastery at attempt 11
    assert wheel_spin_labels(seq, WheelSpinRule(window=10))["wheel_spin"].iloc[0] == 1
    assert wheel_spin_labels(seq, WheelSpinRule(window=15))["wheel_spin"].iloc[0] == 0


def test_productive_struggle():
    df = _attempts([False, False, True, True, True])
    assert productive_struggle_labels(df)["productive_struggle"].iloc[0] == 1


def test_early_features_shape_and_values(sim):
    f = early_sequence_features(add_attempt_features(sim.attempts), 4)
    assert f["n_attempts"].max() <= 4
    assert f["max_streak"].between(0, 4).all()
    assert not f.isna().any().any()


def test_self_baseline_has_no_leakage():
    df = _attempts([True] * 5)
    df["response_time_s"] = [10, 10, 10, 10, 100]
    feats = add_attempt_features(df)
    # The first attempt has no baseline, so its self-z falls back to the population-level z.
    assert feats["rt_self_z"].iloc[-1] > 2


def test_hollow_features_and_labels(sim):
    f = hollow_features(add_attempt_features(sim.attempts))
    lab = hollow_mastery_labels(sim.attempts, sim.checks)
    merged = f.merge(lab).merge(sim.learners[["learner_id", "archetype"]])
    hollow_rate = merged.groupby("archetype")["hollow"].mean()
    assert hollow_rate["hollow"] > hollow_rate["productive"]
    assert merged.loc[merged.archetype == "hollow", "paste_mean"].mean() > 0.3


def test_weekly_snapshot_uses_only_past(sim):
    s6 = weekly_snapshot(sim.weekly, 6)
    assert len(s6) == sim.learners.shape[0]
    assert (s6["week"] == 6).all()
    future_changed = sim.weekly.copy()
    future_changed.loc[future_changed.week > 6, "clicks"] = 9999
    pd.testing.assert_frame_equal(s6, weekly_snapshot(future_changed, 6))


def test_drifting_labels(sim):
    lab = drifting_labels(sim.learners, sim.weekly, at_week=6)
    assert lab["drift"].isin([0, 1]).all()
    assert lab["drift"].mean() >= sim.learners["drift_outcome"].mean()
