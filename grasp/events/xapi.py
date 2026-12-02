"""xAPI statements <-> internal events.

Grasp accepts standard xAPI 1.0.3 statements. Verbs come from the ADL vocabulary where one
exists and from the Grasp namespace otherwise. Learner identity is read from
`actor.account.name`, so the platform can send a pseudonymous id instead of an email.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field

from grasp.events.schema import Event, EventType

ADL = "http://adlnet.gov/expapi/verbs/"
VIDEO = "https://w3id.org/xapi/video/verbs/"
GRASP = "https://grasp.dev/xapi/verbs/"
EXT = "https://grasp.dev/xapi/ext/"

VERB_TO_TYPE: dict[str, EventType] = {
    ADL + "answered": EventType.ATTEMPT,
    GRASP + "requested-hint": EventType.HINT,
    ADL + "initialized": EventType.SESSION_START,
    ADL + "terminated": EventType.SESSION_END,
    GRASP + "changed-visibility": EventType.VISIBILITY,
    VIDEO + "played": EventType.VIDEO,
    VIDEO + "paused": EventType.VIDEO,
    VIDEO + "seeked": EventType.VIDEO,
    VIDEO + "ratechanged": EventType.VIDEO,
    GRASP + "composed": EventType.WRITING,
    GRASP + "missed-deadline": EventType.DEADLINE_MISSED,
    ADL + "scored": EventType.ASSESSMENT,
    GRASP + "verified": EventType.CHECK,
    GRASP + "withdrew": EventType.WITHDRAWAL,
}
TYPE_TO_VERB: dict[EventType, str] = {}
for _verb, _type in VERB_TO_TYPE.items():
    TYPE_TO_VERB.setdefault(_type, _verb)

# Extension keys that map onto first-class Event fields rather than `extra`.
_RESERVED = {"course", "skill", "attempt", "hints", "hint-before-attempt", "difficulty", "session"}


class XAPIActor(BaseModel):
    objectType: str = "Agent"
    account: dict[str, str]


class XAPIVerb(BaseModel):
    id: str
    display: dict[str, str] = Field(default_factory=dict)


class XAPIObject(BaseModel):
    id: str
    objectType: str = "Activity"
    definition: dict[str, Any] = Field(default_factory=dict)


class XAPIStatement(BaseModel):
    actor: XAPIActor
    verb: XAPIVerb
    object: XAPIObject
    result: dict[str, Any] = Field(default_factory=dict)
    context: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime | None = None


def iso_duration_to_seconds(value: str | None) -> float | None:
    """Parse the subset of ISO-8601 durations xAPI uses (PT#H#M#S)."""
    if not value or not value.startswith("PT"):
        return None
    total, num = 0.0, ""
    for ch in value[2:]:
        if ch.isdigit() or ch == ".":
            num += ch
            continue
        factor = {"H": 3600, "M": 60, "S": 1}.get(ch)
        if factor is None or not num:
            return None
        total += float(num) * factor
        num = ""
    return total if not num else None


def seconds_to_iso_duration(seconds: float) -> str:
    return f"PT{seconds:.2f}S"


def statement_to_event(stmt: XAPIStatement) -> Event:
    etype = VERB_TO_TYPE.get(stmt.verb.id)
    if etype is None:
        raise ValueError(f"unsupported xAPI verb: {stmt.verb.id}")
    ext = stmt.context.get("extensions", {}) or {}
    res_ext = stmt.result.get("extensions", {}) or {}
    course = ext.get(EXT + "course")
    if not course:
        parents = stmt.context.get("contextActivities", {}).get("parent") or []
        course = parents[0].get("id") if parents else None
    if not course:
        raise ValueError("statement has no course context")
    extra: dict[str, Any] = {}
    for key, value in {**ext, **res_ext}.items():
        short = key.removeprefix(EXT)
        if short not in _RESERVED:
            extra[short] = value
    if stmt.verb.id.startswith(VIDEO):
        extra["action"] = stmt.verb.id.removeprefix(VIDEO)
    return Event(
        learner_id=stmt.actor.account["name"],
        course_id=str(course),
        type=etype,
        timestamp=stmt.timestamp or datetime.now(timezone.utc),
        skill_id=ext.get(EXT + "skill"),
        item_id=stmt.object.id,
        correct=stmt.result.get("success"),
        attempt_number=res_ext.get(EXT + "attempt"),
        response_time_s=iso_duration_to_seconds(stmt.result.get("duration")),
        hint_count=res_ext.get(EXT + "hints"),
        hint_before_attempt=res_ext.get(EXT + "hint-before-attempt"),
        score=(stmt.result.get("score") or {}).get("scaled"),
        item_difficulty=ext.get(EXT + "difficulty"),
        session_id=ext.get(EXT + "session"),
        extra=extra,
    )


def event_to_statement(event: Event, homepage: str = "https://lms.example") -> XAPIStatement:
    result: dict[str, Any] = {}
    res_ext: dict[str, Any] = {}
    if event.correct is not None:
        result["success"] = event.correct
    if event.score is not None:
        result["score"] = {"scaled": event.score}
    if event.response_time_s is not None:
        result["duration"] = seconds_to_iso_duration(event.response_time_s)
    if event.attempt_number is not None:
        res_ext[EXT + "attempt"] = event.attempt_number
    if event.hint_count is not None:
        res_ext[EXT + "hints"] = event.hint_count
    if event.hint_before_attempt is not None:
        res_ext[EXT + "hint-before-attempt"] = event.hint_before_attempt
    if res_ext:
        result["extensions"] = res_ext
    ext: dict[str, Any] = {EXT + "course": event.course_id}
    if event.skill_id:
        ext[EXT + "skill"] = event.skill_id
    if event.item_difficulty is not None:
        ext[EXT + "difficulty"] = event.item_difficulty
    if event.session_id:
        ext[EXT + "session"] = event.session_id
    for k, v in event.extra.items():
        if k != "action":
            ext[EXT + k] = v
    verb = TYPE_TO_VERB[event.type]
    if event.type == EventType.VIDEO and event.extra.get("action"):
        verb = VIDEO + str(event.extra["action"])
    return XAPIStatement(
        actor=XAPIActor(account={"homePage": homepage, "name": event.learner_id}),
        verb=XAPIVerb(id=verb, display={"en-US": verb.rsplit("/", 1)[-1]}),
        object=XAPIObject(id=event.item_id or f"{homepage}/course/{event.course_id}"),
        result=result,
        context={"extensions": ext},
        timestamp=event.timestamp,
    )
