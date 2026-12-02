"""Combine detector outputs into the four learner states.

Per learner-skill: productive_struggle | unproductive_struggle | hollow_mastery | on_track.
Per learner: drifting (from the drift model), which outranks any skill-level state because a
learner who is leaving needs a human, not a hint.

Each state maps to exactly one action, including deliberately doing nothing.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import pandas as pd


class LearnerState(str, Enum):
    PRODUCTIVE_STRUGGLE = "productive_struggle"
    UNPRODUCTIVE_STRUGGLE = "unproductive_struggle"
    HOLLOW_MASTERY = "hollow_mastery"
    DRIFTING = "drifting"
    ON_TRACK = "on_track"


ACTIONS = {
    LearnerState.PRODUCTIVE_STRUGGLE: "none",          # interrupting it wastes the learning it produces
    LearnerState.UNPRODUCTIVE_STRUGGLE: "tutor",       # guardrailed tutor seeded with the misconception
    LearnerState.HOLLOW_MASTERY: "verification_check",  # 2-minute explain-it-back / transfer item
    LearnerState.DRIFTING: "mentor_outreach",          # prioritised by expected uplift
    LearnerState.ON_TRACK: "none",
}

PRIORITY = [LearnerState.DRIFTING, LearnerState.UNPRODUCTIVE_STRUGGLE, LearnerState.HOLLOW_MASTERY,
            LearnerState.PRODUCTIVE_STRUGGLE, LearnerState.ON_TRACK]


@dataclass
class StateThresholds:
    struggle: float = 0.5
    drift: float = 0.5
    productive_min_errors: int = 2


def skill_states(attempts: pd.DataFrame, struggle: pd.DataFrame, hollow: pd.DataFrame,
                 mastery: pd.DataFrame | None = None, th: StateThresholds = StateThresholds()) -> pd.DataFrame:
    """struggle: learner_id, skill_id, p_struggle. hollow: learner_id, skill_id, hollow_score,
    schedule_check, reasons. mastery: learner_id, skill_id, p_mastery (optional)."""
    base = (attempts.sort_values("attempt_number").groupby(["learner_id", "skill_id"])
            .agg(n_attempts=("correct", "size"), errors=("correct", lambda c: int((~c.astype(bool)).sum())),
                 recent_correct=("correct", lambda c: float(c.tail(3).mean())))
            .reset_index())
    df = base.merge(struggle, how="left").merge(hollow[["learner_id", "skill_id", "hollow_score", "schedule_check", "reasons"]], how="left")
    if mastery is not None:
        df = df.merge(mastery, how="left")
    df["p_struggle"] = df["p_struggle"].fillna(0.0)
    df["schedule_check"] = df["schedule_check"].fillna(False).astype(bool)

    def classify(r) -> str:
        if r.p_struggle >= th.struggle:
            return LearnerState.UNPRODUCTIVE_STRUGGLE.value
        if r.schedule_check:
            return LearnerState.HOLLOW_MASTERY.value
        if r.errors >= th.productive_min_errors and r.recent_correct >= 0.5:
            return LearnerState.PRODUCTIVE_STRUGGLE.value
        return LearnerState.ON_TRACK.value

    df["state"] = [classify(r) for r in df.itertuples(index=False)]
    df["action"] = df["state"].map(lambda s: ACTIONS[LearnerState(s)])
    return df


def learner_states(skill_df: pd.DataFrame, drift: pd.DataFrame, th: StateThresholds = StateThresholds()) -> pd.DataFrame:
    """One row per learner: primary state (by priority), drift risk and per-state skill lists."""
    rows = []
    drift_map = dict(zip(drift["learner_id"], drift["p_drift"])) if len(drift) else {}
    for lid, g in skill_df.groupby("learner_id"):
        states = set(g["state"])
        p_drift = float(drift_map.get(lid, 0.0))
        if p_drift >= th.drift:
            states.add(LearnerState.DRIFTING.value)
        primary = next(s for s in PRIORITY if s.value in states)
        rows.append({
            "learner_id": lid,
            "primary_state": primary.value,
            "action": ACTIONS[primary],
            "p_drift": round(p_drift, 4),
            "struggling_skills": sorted(g.loc[g["state"] == "unproductive_struggle", "skill_id"]),
            "check_skills": sorted(g.loc[g["state"] == "hollow_mastery", "skill_id"]),
            "productive_skills": sorted(g.loc[g["state"] == "productive_struggle", "skill_id"]),
        })
    # Learners with drift scores but no practice data are still visible.
    seen = {r["learner_id"] for r in rows}
    for lid, p in drift_map.items():
        if lid not in seen:
            st = LearnerState.DRIFTING if p >= th.drift else LearnerState.ON_TRACK
            rows.append({"learner_id": lid, "primary_state": st.value, "action": ACTIONS[st], "p_drift": round(float(p), 4),
                         "struggling_skills": [], "check_skills": [], "productive_skills": []})
    return pd.DataFrame(rows)
