"""Ingest: an xAPI statements endpoint (Learning Record Store subset) for the platform/SDK."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select

from grasp.db import audit
from grasp.db.models import EventRow
from grasp.events import XAPIStatement, statement_to_event
from grasp.privacy import pseudonymize
from grasp.services.context import CALLER, CTX, DB, STAFF, Caller, Context, ensure_learner

router = APIRouter(tags=["ingest"])


class IngestResult(BaseModel):
    stored: int
    rejected: list[dict]


@router.post("/xapi/statements", response_model=IngestResult)
def post_statements(statements: XAPIStatement | list[XAPIStatement], pseudonymized: bool = True,
                    c: Context = CTX, session=DB, who: Caller = CALLER):
    """Store statements. If the platform sends real identifiers, pass `pseudonymized=false` and
    Grasp replaces them with a keyed pseudonym before anything is written.

    Platforms post with the API token. The in-page SDK posts with the learner's session token and
    may only send that learner's statements for the course the token was issued for."""
    items = statements if isinstance(statements, list) else [statements]
    if who.kind == "learner" and not pseudonymized:
        raise HTTPException(403, "learner tokens send pseudonymous ids only")
    if who.kind == "learner" and len(items) > 500:
        raise HTTPException(413, "at most 500 statements per request")
    stored, rejected = 0, []
    for i, st in enumerate(items):
        try:
            ev = statement_to_event(st)
        except ValueError as exc:
            rejected.append({"index": i, "error": str(exc)})
            continue
        if who.kind == "learner" and (ev.learner_id != who.learner_id or ev.course_id != who.course_id):
            rejected.append({"index": i, "error": "statement is not for the token's learner/course"})
            continue
        if not pseudonymized:
            ev.learner_id = pseudonymize(ev.learner_id, c.settings.pseudonym_key)
        ensure_learner(session, c, ev.learner_id, ev.course_id)
        session.add(EventRow(**{**ev.model_dump(exclude={"type"}), "type": ev.type.value}))
        stored += 1
    audit(session, who.learner_id if who.kind == "learner" else "staff", "ingest", None, stored=stored, rejected=len(rejected))
    return IngestResult(stored=stored, rejected=rejected)


@router.get("/events/count")
def count_events(course_id: str | None = None, session=DB, actor: str = STAFF):
    q = select(func.count(EventRow.id))
    if course_id:
        q = q.where(EventRow.course_id == course_id)
    return {"course_id": course_id, "events": session.execute(q).scalar_one()}


@router.get("/xapi/about")
def about():
    return {"version": ["1.0.3"], "extensions": {"grasp": "learning-state telemetry, no content retained"}}
