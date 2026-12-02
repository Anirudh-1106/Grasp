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
