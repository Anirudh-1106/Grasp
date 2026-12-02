"""The operating loop over stored events: Detect -> Diagnose -> Decide.

Deliver and Prove run as services (tutor sessions, checks, outreach approvals, pilot analysis),
and feed rewards back into Decide.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from grasp.decide.allocate import allocate
from grasp.decide.bandit import ThompsonBandit
from grasp.decide.uplift import AtheyLogisticUplift
from grasp.explain import contributions, reasons
from grasp.features.weekly import WEEKLY_FEATURES, weekly_snapshot
from grasp.models.heuristics import HeuristicDrift, HeuristicStruggle
from grasp.models.hollow import HollowDetector
from grasp.models.states import StateThresholds, learner_states, skill_states
from grasp.registry import ModelRegistry

OUTREACH_ARMS = ["mentor_call", "mentor_message", "study_plan_message"]


def events_to_attempts(events: pd.DataFrame) -> pd.DataFrame:
    a = events[events["type"] == "attempt"].copy()
    if a.empty:
        return pd.DataFrame(columns=["learner_id", "course_id", "skill_id", "item_id", "timestamp", "attempt_number",
                                     "correct", "response_time_s", "item_difficulty", "hint_count",
                                     "hint_before_attempt", "supervised", "paste_ratio", "linearity"])
    a = a.dropna(subset=["skill_id", "correct"])
    a["correct"] = a["correct"].astype(bool)
    a["hint_count"] = a["hint_count"].fillna(0).astype(int)
    a["hint_before_attempt"] = a["hint_before_attempt"].fillna(False).astype(bool)
    a["response_time_s"] = a["response_time_s"].fillna(a["response_time_s"].median() if a["response_time_s"].notna().any() else 30.0)
    a["item_difficulty"] = a["item_difficulty"].fillna(0.0)
    a = a.sort_values("timestamp")
    a["attempt_number"] = a.groupby(["learner_id", "skill_id"]).cumcount() + 1
    extra = a["extra"].apply(lambda e: e if isinstance(e, dict) else {})
    a["supervised"] = extra.apply(lambda e: bool(e.get("supervised", False)))
    # Writing-process summaries arrive either on the attempt or as a separate WRITING event.
    a["paste_ratio"] = extra.apply(lambda e: e.get("paste_ratio", np.nan))
    a["linearity"] = extra.apply(lambda e: e.get("linearity", np.nan))
    w = events[events["type"] == "writing"]
    if not w.empty:
        wx = w["extra"].apply(lambda e: e if isinstance(e, dict) else {})
        wf = pd.DataFrame({"learner_id": w["learner_id"], "item_id": w["item_id"],
                           "pr": wx.apply(lambda e: e.get("paste_ratio", np.nan)),
                           "lin": wx.apply(lambda e: e.get("linearity", np.nan))}).groupby(["learner_id", "item_id"]).last()
        a = a.join(wf, on=["learner_id", "item_id"])
        a["paste_ratio"] = a["paste_ratio"].fillna(a["pr"])
        a["linearity"] = a["linearity"].fillna(a["lin"])
        a = a.drop(columns=["pr", "lin"])
    return a.drop(columns=["type", "extra", "score", "session_id"], errors="ignore").reset_index(drop=True)


ACTIVITY_TYPES = ("attempt", "hint", "session_start", "video", "writing", "check")


def events_to_weekly(events: pd.DataFrame, term_start: datetime | None = None) -> tuple[pd.DataFrame, int]:
    """Weekly activity per learner. Returns (weekly frame, current week)."""
    if events.empty:
        return pd.DataFrame(columns=["learner_id", "course_id", "week", "clicks", "sessions", "minutes",
                                     "deadlines_missed", "assessment_score", "days_since_active"]), 1
    ev = events.copy()
    ts = pd.to_datetime(ev["timestamp"], utc=True)
    start = pd.Timestamp(term_start) if term_start else ts.min().normalize()
    if start.tzinfo is None:
        start = start.tz_localize("UTC")
    ev["week"] = ((ts - start).dt.days // 7 + 1).clip(lower=1)
    now_week = int(ev["week"].max())
    # Activity = learner-initiated events. A session event that carries the platform's own click
    # count (LMS logs, the synthetic generator) counts as those clicks; any other event counts once.
    extra = ev["extra"] if "extra" in ev else pd.Series([None] * len(ev), index=ev.index)
    reported = extra.map(lambda e: e.get("clicks") if isinstance(e, dict) else None)
    ev["activity"] = np.where(ev["type"].isin(ACTIVITY_TYPES),
                              np.where((ev["type"] == "session_start") & reported.notna(), reported.fillna(0), 1), 0)
    g = ev.groupby(["learner_id", "course_id", "week"])
    weekly = g["activity"].sum().rename("clicks").to_frame()
    weekly["sessions"] = g["session_id"].nunique()
    weekly["deadlines_missed"] = ev[ev["type"] == "deadline_missed"].groupby(["learner_id", "course_id", "week"]).size()
    weekly["assessment_score"] = ev[ev["type"] == "assessment"].groupby(["learner_id", "course_id", "week"])["score"].mean()
    weekly = weekly.reset_index()
    ids = weekly[["learner_id", "course_id"]].drop_duplicates()
    grid = ids.merge(pd.DataFrame({"week": range(1, now_week + 1)}), how="cross")
    weekly = grid.merge(weekly, how="left", on=["learner_id", "course_id", "week"])
    weekly[["clicks", "sessions", "deadlines_missed"]] = weekly[["clicks", "sessions", "deadlines_missed"]].fillna(0)
    weekly["minutes"] = np.nan
    weekly = weekly.sort_values(["learner_id", "week"])
    active_week = weekly["week"].where(weekly["clicks"] > 0)
    last = active_week.groupby(weekly["learner_id"]).ffill().fillna(0)
    weekly["days_since_active"] = (weekly["week"] - last) * 7
    return weekly.reset_index(drop=True), now_week


class Loop:
    def __init__(self, registry: ModelRegistry | None = None, thresholds: StateThresholds = StateThresholds()):
        self.registry = registry or ModelRegistry()
        self.th = thresholds
        self.struggle = self.registry.load("struggle") or HeuristicStruggle()
        self.hollow = self.registry.load("hollow")
        self.drift = self.registry.load("drift") or HeuristicDrift()
        self.kt = self.registry.load("kt")
        self.uplift = self.registry.load("uplift") or AtheyLogisticUplift.prior()
        self.bandit = self.registry.load("bandit") or ThompsonBandit(OUTREACH_ARMS, n_features=3, floor=0.2)

    # ------------------------------------------------------------------------------ Detect
    def detect(self, events: pd.DataFrame, learners: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
        attempts = events_to_attempts(events)
        weekly, week = events_to_weekly(events)
        drift = pd.DataFrame(columns=["learner_id", "p_drift"])
        drift_reasons: dict[str, list[str]] = {}
        if not weekly.empty:
            lrn = learners.assign(drift_outcome=0)
            drift = self.drift.score(lrn[lrn.learner_id.isin(weekly.learner_id)], weekly, week)
            drift_reasons = self._drift_reasons(weekly, week)
        if attempts.empty:
            sk = pd.DataFrame(columns=["learner_id", "skill_id", "state", "action"])
            ls = learner_states(pd.DataFrame(columns=["learner_id", "skill_id", "state"]), drift, self.th)
        else:
            hollow_det = self.hollow or HollowDetector(mode="rule").fit(attempts)
            mastery = self.kt.mastery(attempts) if self.kt is not None else None
            sk = skill_states(attempts, self.struggle.score_current(attempts), hollow_det.score(attempts), mastery, self.th)
            ls = learner_states(sk, drift, self.th)
        ls["drift_reasons"] = ls["learner_id"].map(lambda l: drift_reasons.get(l, []))
        ls["week"] = week
        return sk, ls

    def _drift_reasons(self, weekly: pd.DataFrame, week: int) -> dict[str, list[str]]:
        snap = weekly_snapshot(weekly, week)
        X = snap[WEEKLY_FEATURES].to_numpy(dtype=float)
        model = getattr(self.drift, "model", None)
        if model is not None and not hasattr(model, "net"):
            C = contributions(model, X, X)
            return {lid: reasons(C[i], WEEKLY_FEATURES, X[i]) for i, lid in enumerate(snap["learner_id"])}
        out = {}
        for r in snap.itertuples(index=False):
            why = []
            if r.days_since_active >= 7:
                why.append(f"no activity for {int(r.days_since_active)} days")
            if r.clicks_vs_baseline < 0.6:
                why.append(f"activity at {r.clicks_vs_baseline:.0%} of their own usual level")
            if r.deadlines_missed_last3 > 0:
                why.append(f"{int(r.deadlines_missed_last3)} deadline(s) missed in the last three weeks")
            out[r.learner_id] = why
        return out

    # ------------------------------------------------------------------------------ Decide
    def plan_outreach(self, states: pd.DataFrame, learners: pd.DataFrame, capacity: int,
                      group_col: str | None = None, group_floors: dict[str, float] | None = None) -> pd.DataFrame:
        """Rank drifting-or-near learners by expected uplift; pick a channel with the bandit."""
        cand = states[["learner_id", "p_drift", "primary_state"]].merge(learners, on="learner_id")
        cand = cand[cand["arm"] == "treated"].copy()        # the holdout never receives Grasp outreach
        if cand.empty:
            return cand.assign(uplift=[], selected=[], reason=[], channel=[], propensity=[])
        cand["uplift"] = self.uplift.predict_uplift(None, cand["p_drift"].to_numpy())
        if group_col and group_col not in cand:
            cand[group_col] = cand["groups"].apply(lambda g: (g or {}).get(group_col, "unknown"))
        plan = allocate(cand, capacity, "uplift", group_col, group_floors)
        channels, props, ctxs = [], [], []
        for r in plan.itertuples(index=False):
            if not r.selected:
                channels.append(None)
                props.append(None)
                ctxs.append(None)
                continue
            ctx = [r.p_drift, r.p_drift ** 2, float(r.primary_state == "drifting")]
            d = self.bandit.choose(ctx)
            channels.append(d.arm)
            props.append(d.propensity)
            ctxs.append(ctx)
        plan["channel"], plan["propensity"], plan["context"] = channels, props, ctxs
        return plan

    def record_reward(self, context: list[float], arm: str, reward: float):
        self.bandit.update(context, arm, reward)
        self.registry.save("bandit", self.bandit, params={"arms": OUTREACH_ARMS})


def utc_week_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    return (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
