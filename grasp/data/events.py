"""Turn synthetic (or loaded) frames into the event stream the services ingest."""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd

from grasp.data.synthetic import SyntheticData
from grasp.events import Event, EventType


def to_events(data: SyntheticData, learner_ids: list[str] | None = None, max_activity_per_week: int = 4,
              seed: int = 0) -> list[Event]:
    rng = np.random.default_rng(seed)
    keep = set(learner_ids) if learner_ids is not None else set(data.learners["learner_id"])
    start = pd.Timestamp(data.attempts["timestamp"].min()).normalize()
    events: list[Event] = []

    for r in data.attempts[data.attempts["learner_id"].isin(keep)].itertuples(index=False):
        events.append(Event(
            learner_id=r.learner_id, course_id=r.course_id, type=EventType.ATTEMPT, timestamp=r.timestamp,
            skill_id=r.skill_id, item_id=r.item_id, correct=bool(r.correct), attempt_number=int(r.attempt_number),
            response_time_s=float(r.response_time_s), hint_count=int(r.hint_count),
            hint_before_attempt=bool(r.hint_before_attempt), item_difficulty=float(r.item_difficulty),
            extra={"supervised": bool(r.supervised), "paste_ratio": float(r.paste_ratio), "linearity": float(r.linearity)},
        ))

    for r in data.weekly[data.weekly["learner_id"].isin(keep)].itertuples(index=False):
        week_start = start + timedelta(days=7 * (int(r.week) - 1))
        n = int(min(r.clicks, max_activity_per_week)) if r.clicks > 0 else 0
        # The week's platform clicks ride on its session events, so the weekly activity the
        # services rebuild from events equals the frame the data came from.
        share = np.diff(np.linspace(0, int(r.clicks), n + 1).round().astype(int)) if n else []
        for k in range(n):
            ts = week_start + timedelta(hours=float(rng.uniform(0, 160)))
            events.append(Event(learner_id=r.learner_id, course_id=r.course_id, type=EventType.SESSION_START,
                                timestamp=ts.to_pydatetime(), session_id=f"{r.learner_id}-w{r.week}-{k}",
                                extra={"clicks": int(share[k])}))
        for _ in range(int(r.deadlines_missed)):
            events.append(Event(learner_id=r.learner_id, course_id=r.course_id, type=EventType.DEADLINE_MISSED,
                                timestamp=(week_start + timedelta(days=5)).to_pydatetime()))
        if not pd.isna(r.assessment_score):
            events.append(Event(learner_id=r.learner_id, course_id=r.course_id, type=EventType.ASSESSMENT,
                                timestamp=(week_start + timedelta(days=6)).to_pydatetime(), score=float(r.assessment_score)))
    events.sort(key=lambda e: e.timestamp)
    return events


def events_frame_of(events: list[Event]) -> pd.DataFrame:
    """The same frame `grasp.db.events_frame` returns, built from in-memory events."""
    df = pd.DataFrame([e.model_dump() for e in events])
    if not df.empty:
        df["type"] = df["type"].map(lambda t: getattr(t, "value", t))
    return df
