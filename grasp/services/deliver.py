"""Deliver: guardrailed tutor sessions, verification checks, and the mentor copilot.

Holdout learners receive none of these Grasp interventions (the institution's own services are
unaffected), and each learner-facing feature respects the learner's consent for its purpose.
"""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from grasp.db import events_frame
from grasp.db.models import CheckRow, EventRow, Intervention, Learner, StateSnapshot, TutorSessionRow
from grasp.deliver.checks import Check, TransferItem
from grasp.deliver.copilot import LearnerBrief, draft_outreach
from grasp.deliver.tutor import Problem, TutorSession
from grasp.events import EventType
from grasp.pipeline import events_to_weekly
from grasp.privacy import Purpose
from grasp.prove.randomize import HOLDOUT
from grasp.services.context import CALLER, CTX, DB, STAFF, Caller, Context, consent_allowed

router = APIRouter(tags=["deliver"])


def _treated_learner(session, learner_id: str, purpose: Purpose) -> Learner:
    lr = session.get(Learner, learner_id)
    if lr is None:
        raise HTTPException(404, "unknown learner")
    if lr.arm == HOLDOUT:
        raise HTTPException(403, "this feature is not part of the learner's course setup")
    if not consent_allowed(session, learner_id, purpose):
        raise HTTPException(403, f"learner has opted out of {purpose.value}")
    return lr


# ------------------------------------------------------------------------------------ tutor
class ProblemIn(BaseModel):
    problem_id: str
    skill_id: str
    question: str
    final_answer: str
    accepted_answers: list[str] = Field(default_factory=list)
    hint_ladder: list[str] = Field(default_factory=list)
    key_concepts: list[str] = Field(default_factory=list)


class StartTutor(BaseModel):
    learner_id: str
    problem_id: str | None = None      # a problem from the bank (the only option for learners)
    problem: ProblemIn | None = None   # staff/platform may supply one inline
    wrong_answers: list[str] = Field(default_factory=list)
    params: dict | None = None


def _public_turn(turn) -> dict:
    """What the learner's client sees. Guard internals stay server-side."""
    return {"text": turn.text, "phase": turn.phase, "hint_level": turn.hint_level, "sources": turn.sources,
            "done": turn.phase in ("close", "escalate")}


@router.post("/tutor/sessions")
def start_tutor(body: StartTutor, c: Context = CTX, session=DB, who: Caller = CALLER):
    if not who.can_act_for(body.learner_id):
        raise HTTPException(403, "not your session")
    lr = _treated_learner(session, body.learner_id, Purpose.TUTOR)
    if body.problem is not None:
        if who.kind != "staff":
            raise HTTPException(403, "learners start sessions from the problem bank")
        problem = Problem(**body.problem.model_dump())
    elif body.problem_id in c.problems:
        problem = c.problems[body.problem_id]
    else:
        raise HTTPException(404, "unknown problem")
    diag = c.diagnoser.diagnose(problem.skill_id, problem.question, body.wrong_answers, body.params) \
        if body.wrong_answers else None
    ts = TutorSession(problem, c.llm, index=c.index_for(lr.course_id),
                      misconception=diag.description if diag and diag.misconception_id else None)
    turn = ts.start()
    row = TutorSessionRow(learner_id=body.learner_id, problem=asdict(problem),
                          misconception=ts.misconception, transcript=ts.transcript(), phase=ts.phase.value)
    session.add(row)
    session.flush()
    c.tutor_sessions[row.id] = ts
    session.add(Intervention(learner_id=body.learner_id, course_id=lr.course_id, kind="tutor",
                             variant=problem.skill_id, status="sent", reason={"misconception": ts.misconception}))
    return {"session_id": row.id, **_public_turn(turn)}


class LearnerMessage(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


@router.post("/tutor/sessions/{sid}/messages")
def tutor_message(sid: int, body: LearnerMessage, c: Context = CTX, session=DB, who: Caller = CALLER):
    row = session.get(TutorSessionRow, sid)
    if row is None:
        raise HTTPException(404, "session not found")
    if not who.can_act_for(row.learner_id):
        raise HTTPException(403, "not your session")
    ts = c.tutor_sessions.get(sid)
    if ts is None:
        # Service restarted: replay the learner's messages. Phase transitions depend only on
        # those messages, so the rebuilt session reaches the same phase and hint level.
        ts = TutorSession(Problem(**row.problem), c.llm, misconception=row.misconception)
        ts.start()
        for m in row.transcript.get("messages", []):
            if m["role"] == "user" and not ts.done:
                ts.respond(m["content"])
        c.tutor_sessions[sid] = ts
    if ts.done:
        raise HTTPException(409, "session is closed")
    turn = ts.respond(body.text)
    row.transcript = ts.transcript()
    row.phase = ts.phase.value
    row.leaks_blocked = (row.leaks_blocked or 0) + turn.blocked_drafts
    if turn.escalate_to_mentor:
        session.add(Intervention(learner_id=row.learner_id, course_id=session.get(Learner, row.learner_id).course_id,
                                 kind="mentor_outreach", status="proposed",
                                 reason={"allocation": "tutor escalation", "skill": row.problem["skill_id"]}))
    return _public_turn(turn)


@router.get("/tutor/sessions/{sid}")
def tutor_transcript(sid: int, session=DB, actor: str = STAFF):
    row = session.get(TutorSessionRow, sid)
    if row is None:
        raise HTTPException(404, "session not found")
    return {"id": row.id, "learner_id": row.learner_id, "phase": row.phase, "leaks_blocked": row.leaks_blocked,
            "transcript": row.transcript}


def _public_problem(p: Problem) -> dict:
    return {"problem_id": p.problem_id, "skill_id": p.skill_id, "question": p.question}


@router.get("/tutor/problems")
def list_problems(skill_id: str | None = None, c: Context = CTX, who: Caller = CALLER):
    return [_public_problem(p) for p in c.problems.values() if skill_id is None or p.skill_id == skill_id]


@router.post("/tutor/problems")
def add_problem(body: ProblemIn, c: Context = CTX, actor: str = STAFF):
    c.problems[body.problem_id] = Problem(**body.model_dump())
    return _public_problem(c.problems[body.problem_id])


@router.get("/me")
def me(c: Context = CTX, session=DB, who: Caller = CALLER):
    """The learner's home view: what Grasp currently suggests for them, and why."""
    if who.kind != "learner":
        raise HTTPException(400, "learner session token required")
    lr = session.get(Learner, who.learner_id)
    if lr is None:
        raise HTTPException(404, "unknown learner")
    snap = session.execute(select(StateSnapshot).where(StateSnapshot.learner_id == lr.id)
                           .order_by(StateSnapshot.id.desc()).limit(1)).scalar_one_or_none()
    d = (snap.details or {}) if snap else {}
    treated = lr.arm != HOLDOUT
    tutor_on = treated and consent_allowed(session, lr.id, Purpose.TUTOR)
    checks_on = treated and consent_allowed(session, lr.id, Purpose.CHECKS)
    struggling = d.get("struggling_skills", [])
    ranked = sorted(c.problems.values(), key=lambda p: (p.skill_id not in struggling, p.skill_id))
    check_skills = [s for s in d.get("check_skills", []) if any(i.skill_id == s for i in c.checks.bank)]
    return {
        "learner_id": lr.id, "course_id": lr.course_id, "display_name": lr.display_name,
        "grasp_features": treated,
        "struggling_skills": struggling if treated else [],
        "suggested_problems": [_public_problem(p) for p in ranked] if tutor_on else [],
        "pending_checks": check_skills if checks_on else [],
        # Every switch the learner can flip, as the server will apply it.
        "consent": {"tutor": tutor_on, "checks": checks_on,
                    "research": consent_allowed(session, lr.id, Purpose.RESEARCH),
                    "federated": consent_allowed(session, lr.id, Purpose.FEDERATED)},
    }


class MaterialIn(BaseModel):
    course_id: str
    doc_id: str
    text: str
    skill_id: str | None = None
    title: str = ""


@router.post("/tutor/materials")
def add_material(body: MaterialIn, c: Context = CTX, actor: str = STAFF):
    n = c.index_for(body.course_id).add(body.doc_id, body.text, body.skill_id, body.title)
    return {"course_id": body.course_id, "chunks_added": n}


# ----------------------------------------------------------------------------------- checks
class CheckRequest(BaseModel):
    learner_id: str
    skill_id: str


@router.post("/checks")
def create_check(body: CheckRequest, c: Context = CTX, session=DB, who: Caller = CALLER):
    if not who.can_act_for(body.learner_id):
        raise HTTPException(403, "not your check")
    _treated_learner(session, body.learner_id, Purpose.CHECKS)
    try:
        chk = c.checks.create(body.learner_id, body.skill_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    payload = asdict(chk)
    payload["created_at"] = chk.created_at.isoformat()
    session.add(CheckRow(id=chk.check_id, learner_id=body.learner_id, skill_id=body.skill_id, payload=payload))
    return {"check_id": chk.check_id, "notice": chk.notice, "time_limit_s": chk.time_limit_s,
            "explain_prompt": chk.explain_prompt, "transfer_prompt": chk.transfer.prompt}


class CheckAnswers(BaseModel):
    explanation: str
    transfer_answer: str


@router.post("/checks/{check_id}/answers")
def answer_check(check_id: str, body: CheckAnswers, c: Context = CTX, session=DB, who: Caller = CALLER):
    row = session.get(CheckRow, check_id)
    if row is None:
        raise HTTPException(404, "check not found")
    if not who.can_act_for(row.learner_id):
        raise HTTPException(403, "not your check")
    if row.result is not None:
        raise HTTPException(409, "already answered")
    p = row.payload
    chk = Check(p["check_id"], p["learner_id"], p["skill_id"], p["explain_prompt"], TransferItem(**p["transfer"]))
    res = c.checks.grade(chk, body.explanation, body.transfer_answer)
    row.result = asdict(res)
    lr = session.get(Learner, row.learner_id)
    session.add(EventRow(learner_id=row.learner_id, course_id=lr.course_id, type=EventType.CHECK.value,
                         timestamp=chk.created_at, skill_id=row.skill_id, item_id=chk.transfer.item_id,
                         correct=res.transfer_correct, score=res.score, extra={"outcome": res.outcome}))
    return {"outcome": res.outcome, "next_step": res.next_step}


# ---------------------------------------------------------------------------------- copilot
@router.get("/copilot/{learner_id}/draft")
def copilot_draft(learner_id: str, course_name: str | None = None, c: Context = CTX, session=DB, actor: str = STAFF):
    lr = session.get(Learner, learner_id)
    if lr is None:
        raise HTTPException(404, "unknown learner")
    snap = session.execute(select(StateSnapshot).where(StateSnapshot.learner_id == learner_id)
                           .order_by(StateSnapshot.id.desc()).limit(1)).scalar_one_or_none()
    details = snap.details if snap else {}
    weekly, week = events_to_weekly(events_frame(session, learner_id=learner_id))
    inactive = int(weekly["days_since_active"].iloc[-1] // 7) if len(weekly) else 0
    missed = int(weekly["deadlines_missed"].tail(3).sum()) if len(weekly) else 0
    scores = weekly["assessment_score"].dropna() if len(weekly) else []
    iv = session.execute(select(Intervention).where(Intervention.learner_id == learner_id,
                                                    Intervention.kind == "mentor_outreach")
                         .order_by(Intervention.id.desc()).limit(1)).scalar_one_or_none()
    brief = LearnerBrief(learner_id=learner_id, display_name=lr.display_name or "", course_name=course_name or lr.course_id,
                         weeks_inactive=inactive, deadlines_missed=missed,
                         recent_assessment=float(scores.iloc[-1]) if len(scores) else None,
                         struggling_skills=details.get("struggling_skills", []),
                         reasons=details.get("drift_reasons", []),
                         expected_uplift=iv.expected_uplift if iv else None)
    d = draft_outreach(brief, c.llm if c.settings.llm_provider != "scripted" else None)
    return {"learner_id": learner_id, "summary_for_mentor": d.summary_for_mentor, "draft_message": d.message,
            "suggested_channel": d.suggested_channel, "source": d.source,
            "note": "Edit before sending. You are the sender; you can override any suggestion."}
