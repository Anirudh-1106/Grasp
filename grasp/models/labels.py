"""Explicit, log-derived labels for the four learner states.

Unproductive struggle still lacks a principled operationalisation (Zhang et al.), so each
label here is a named, parameterised rule, and alternatives are provided so experiments can
report how sensitive results are to the choice.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class WheelSpinRule:
    """Beck & Gong: mastery = `run` correct in a row; wheel-spinning = no mastery within `window`.

    Sequences that stop before `window` attempts without mastery are *censored*: we do not know
    whether the learner would have mastered the skill, so they get no label (NaN).
    """
    name: str = "beck_gong"
    run: int = 3
    window: int = 10


# Alternative operationalisations used for sensitivity analysis.
LABEL_VARIANTS = {
    "beck_gong": WheelSpinRule(),
    "strict_run2_w8": WheelSpinRule(name="strict_run2_w8", run=2, window=8),
    "lenient_run3_w15": WheelSpinRule(name="lenient_run3_w15", run=3, window=15),
}


def mastery_attempt(correct: np.ndarray, run: int) -> int | None:
    """1-based attempt at which `run` consecutive corrects are first reached, else None."""
    streak = 0
    for i, v in enumerate(correct, start=1):
        streak = streak + 1 if v else 0
        if streak >= run:
            return i
    return None


def wheel_spin_labels(attempts: pd.DataFrame, rule: WheelSpinRule = WheelSpinRule()) -> pd.DataFrame:
    """One row per learner-skill: mastered_at, n_attempts, wheel_spin (1/0/NaN)."""
    df = attempts.sort_values(["learner_id", "skill_id", "attempt_number"])
    rows = []
    for (lid, sid), g in df.groupby(["learner_id", "skill_id"], sort=False):
        c = g["correct"].to_numpy(dtype=bool)
        m = mastery_attempt(c, rule.run)
        if m is not None and m <= rule.window:
            label = 0.0
        elif len(c) >= rule.window:
            label = 1.0
        else:
            label = np.nan   # censored: stopped early without mastery
        rows.append({"learner_id": lid, "skill_id": sid, "n_attempts": len(c),
                     "mastered_at": m if m is not None else -1, "wheel_spin": label})
    return pd.DataFrame(rows)


def productive_struggle_labels(attempts: pd.DataFrame, rule: WheelSpinRule = WheelSpinRule(),
                               min_early_errors: int = 2) -> pd.DataFrame:
    """Productive struggle: reaches the mastery criterion within the window *after* early errors."""
    ws = wheel_spin_labels(attempts, rule)
    first = (attempts.sort_values("attempt_number")
             .groupby(["learner_id", "skill_id"])
             .apply(lambda g: int((~g["correct"].head(4).astype(bool)).sum()), include_groups=False)
             .rename("early_errors").reset_index())
    out = ws.merge(first, on=["learner_id", "skill_id"])
    out["productive_struggle"] = ((out["wheel_spin"] == 0) & (out["early_errors"] >= min_early_errors)).astype(int)
    return out


def hollow_mastery_labels(attempts: pd.DataFrame, checks: pd.DataFrame,
                          practice_min: float = 0.7, check_max: float = 0.5) -> pd.DataFrame:
    """Hollow mastery: practice correctness high, later unassisted check on the same skill low.

    This label is only observable once checks exist (in the pilot); before then the detector
    runs as a rule-based trigger that decides *who gets a check*.
    """
    prac = attempts.groupby(["learner_id", "skill_id"])["correct"].mean().rename("practice_correct").reset_index()
    chk = checks.groupby(["learner_id", "skill_id"])["check_score"].mean().reset_index()
    out = prac.merge(chk, on=["learner_id", "skill_id"])
    out["gap"] = out["practice_correct"] - out["check_score"]
    out["hollow"] = ((out["practice_correct"] >= practice_min) & (out["check_score"] <= check_max)).astype(int)
    return out


def drifting_labels(learners: pd.DataFrame, weekly: pd.DataFrame, at_week: int,
                    inactivity_days: int = 14) -> pd.DataFrame:
    """Drifting at a snapshot week: final withdraw/fail, or >= `inactivity_days` of no activity
    in the window right after the snapshot."""
    horizon = max(1, inactivity_days // 7)
    future = weekly[(weekly["week"] > at_week) & (weekly["week"] <= at_week + horizon)]
    active_after = future.groupby("learner_id")["clicks"].sum()
    inactive = (active_after.reindex(learners["learner_id"]).fillna(0) == 0).astype(int).values
    out = learners[["learner_id"]].copy()
    out["drift"] = np.maximum(learners["drift_outcome"].to_numpy(), inactive)
    return out
