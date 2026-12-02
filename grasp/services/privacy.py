"""Learner transparency and data-subject rights: notice, 'why am I seeing this', consent,
access, erasure, and the retention job."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from grasp.db import audit, erase_learner, events_frame, purge_raw_events, purge_tutor_transcripts
from grasp.db.models import CheckRow, Consent, Learner, StateSnapshot, TutorSessionRow
from grasp.privacy import Purpose, RetentionPolicy
from grasp.services.context import CALLER, CTX, DB, STAFF, Caller, Context

router = APIRouter(tags=["privacy"])

NOTICE = {
    "controller": "Your institution. Grasp processes data on its behalf, for educational purposes only.",
    "collected": [
        "Answers to practice items: right/wrong, attempt number, time taken, hints used",
        "Activity on course pages: sessions, whether the course tab is visible, video play/pause/seek",
        "How written answers were composed: paste share, typing pattern summary (the text itself is not kept)",
        "Deadlines and assessment scores from your course",
    ],
    "never_collected": ["Webcam or microphone", "Anything outside the course pages", "Other apps or browser tabs",
                        "The content of what you type"],
    "used_for": ["Spotting when you are stuck so the tutor can offer a hint",
                 "Offering a short check that a topic has clicked (never graded, never disciplinary)",
                 "Helping your mentor decide who to check in with"],
    "never_used_for": ["Grades, admission, placement or progression decisions", "Cheating or misconduct decisions"],
    "retention": "Raw activity is deleted after 180 days; summaries are kept for up to 3 years.",
    "your_choices": "You can turn off the tutor, the checks, research use and federated training at any time.",
}


@router.get("/privacy/notice")
def notice(c: Context = CTX):
    return {**NOTICE, "retention_days_raw": c.settings.raw_retention_days}


@router.get("/learners/{learner_id}/why")
def why(learner_id: str, session=DB, who: Caller = CALLER):
    """Plain-language reason for any prompt the learner saw."""
    if not who.can_act_for(learner_id):
        raise HTTPException(403, "not your data")
    snap = session.execute(select(StateSnapshot).where(StateSnapshot.learner_id == learner_id)
                           .order_by(StateSnapshot.id.desc()).limit(1)).scalar_one_or_none()
    if snap is None:
        return {"messages": ["Nothing has been suggested to you yet."]}
    d = snap.details or {}
    msgs = []
    for s in d.get("struggling_skills", []):
        msgs.append(f"The tutor offered help on {s} because several attempts in a row hadn't clicked yet.")
    for s in d.get("check_skills", []):
        msgs.append(f"A short check on {s} appeared because your practice looked finished very quickly. "
                    "It only helps us suggest what to practise; it is not graded.")
    if not msgs:
        msgs.append("Nothing special right now - keep going!")
    return {"messages": msgs}


class ConsentIn(BaseModel):
    learner_id: str
    purpose: Purpose
    granted: bool


@router.post("/consent")
def set_consent(body: ConsentIn, session=DB, who: Caller = CALLER):
    if not who.can_act_for(body.learner_id):
        raise HTTPException(403, "not your data")
    if body.purpose == Purpose.ESSENTIAL and not body.granted:
        raise HTTPException(422, "essential processing follows the institution's notice; contact your institution to leave")
    row = session.execute(select(Consent).where(Consent.learner_id == body.learner_id,
                                                Consent.purpose == body.purpose.value)).scalar_one_or_none()
    if row is None:
        session.add(Consent(learner_id=body.learner_id, purpose=body.purpose.value, granted=body.granted))
    else:
        row.granted = body.granted
    audit(session, who.kind, "consent", body.learner_id, purpose=body.purpose.value, granted=body.granted)
    return {"learner_id": body.learner_id, "purpose": body.purpose.value, "granted": body.granted}


@router.get("/learners/{learner_id}/data")
def export_data(learner_id: str, session=DB, who: Caller = CALLER):
    if not who.can_act_for(learner_id):
        raise HTTPException(403, "not your data")
    lr = session.get(Learner, learner_id)
    if lr is None:
        raise HTTPException(404, "unknown learner")
    ev = events_frame(session, learner_id=learner_id)
    return {
        "learner": {"id": lr.id, "course_id": lr.course_id, "arm": lr.arm},
        "events": ev.astype(object).where(ev.notna(), None).to_dict(orient="records"),
        "states": [{"at": s.computed_at, "state": s.primary_state} for s in
                   session.execute(select(StateSnapshot).where(StateSnapshot.learner_id == learner_id)).scalars()],
        "tutor_sessions": [{"id": t.id, "transcript": t.transcript} for t in
                           session.execute(select(TutorSessionRow).where(TutorSessionRow.learner_id == learner_id)).scalars()],
        "checks": [{"id": k.id, "result": k.result} for k in
                   session.execute(select(CheckRow).where(CheckRow.learner_id == learner_id)).scalars()],
        "consents": {c.purpose: c.granted for c in
                     session.execute(select(Consent).where(Consent.learner_id == learner_id)).scalars()},
    }


@router.delete("/learners/{learner_id}")
def erase(learner_id: str, session=DB, actor: str = STAFF):
    counts = erase_learner(session, learner_id)
    audit(session, actor, "erasure", learner_id, **counts)
    return {"erased": counts}


@router.post("/admin/retention/run")
def retention(c: Context = CTX, session=DB, actor: str = STAFF):
    policy = RetentionPolicy(raw_events_days=c.settings.raw_retention_days)
    n = purge_raw_events(session, policy.cutoff("raw_events"))
    t = purge_tutor_transcripts(session, policy.cutoff("tutor_transcripts"))
    audit(session, actor, "retention_purge", None, raw_events_deleted=n, tutor_sessions_deleted=t)
    return {"raw_events_deleted": n, "tutor_sessions_deleted": t}
