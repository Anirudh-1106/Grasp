from datetime import datetime, timezone

import pytest

from grasp.events import Event, EventType, XAPIStatement, event_to_statement, statement_to_event
from grasp.events.xapi import iso_duration_to_seconds


def test_roundtrip_attempt():
    ev = Event(learner_id="p-1", course_id="C1", type=EventType.ATTEMPT, skill_id="fractions",
               item_id="https://lms/q/1", correct=False, attempt_number=3, response_time_s=41.5,
               hint_count=2, hint_before_attempt=True, item_difficulty=0.4, session_id="s1",
               timestamp=datetime(2026, 9, 1, tzinfo=timezone.utc))
    back = statement_to_event(event_to_statement(ev))
    assert back.model_dump() == ev.model_dump()


def test_video_action_preserved():
    ev = Event(learner_id="p", course_id="C", type=EventType.VIDEO, extra={"action": "seeked", "from": 10, "to": 95})
    stmt = event_to_statement(ev)
    assert stmt.verb.id.endswith("/seeked")
    back = statement_to_event(stmt)
    assert back.extra == {"action": "seeked", "from": 10, "to": 95}


def test_course_from_parent_context():
    stmt = XAPIStatement.model_validate({
        "actor": {"account": {"homePage": "x", "name": "p"}},
        "verb": {"id": "http://adlnet.gov/expapi/verbs/answered"},
        "object": {"id": "q1"},
        "result": {"success": True},
        "context": {"contextActivities": {"parent": [{"id": "COURSE-9"}]}},
    })
    assert statement_to_event(stmt).course_id == "COURSE-9"


def test_unknown_verb_rejected():
    stmt = XAPIStatement.model_validate({
        "actor": {"account": {"homePage": "x", "name": "p"}},
        "verb": {"id": "http://example.com/verbs/danced"},
        "object": {"id": "q1"}, "context": {"extensions": {"https://grasp.dev/xapi/ext/course": "C"}},
    })
    with pytest.raises(ValueError):
        statement_to_event(stmt)


@pytest.mark.parametrize("value,expected", [("PT1M30S", 90.0), ("PT2.5S", 2.5), ("PT1H", 3600.0), ("bad", None), ("PT5", None)])
def test_iso_duration(value, expected):
    assert iso_duration_to_seconds(value) == expected


def test_weekly_rebuilt_from_events_keeps_platform_clicks():
    """Regression: to_events used to cap sessions per week and drop click counts, so the drift
    model saw ~30 clicks/week in training and ~4 at serving time."""
    from grasp.data import SimConfig, generate
    from grasp.data.events import events_frame_of, to_events
    from grasp.pipeline import events_to_weekly

    d = generate(SimConfig(n_learners=40, n_skills=3, n_weeks=6, n_institutions=1, seed=3))
    ev = events_frame_of(to_events(d))
    weekly, _ = events_to_weekly(ev)
    sessions = ev[ev["type"] == "session_start"]
    assert sessions["extra"].map(lambda e: e["clicks"]).sum() == d.weekly["clicks"].sum()
    attempts = int((ev["type"] == "attempt").sum())
    assert weekly["clicks"].sum() == d.weekly["clicks"].sum() + attempts
