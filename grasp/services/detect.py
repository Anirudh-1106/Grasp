"""Detect + Diagnose: compute learner states from stored events; misconception diagnosis."""

from __future__ import annotations

import pandas as pd
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select

from grasp.db import audit, events_frame
from grasp.db.models import Learner, StateSnapshot
from grasp.services.context import CTX, DB, STAFF, Context

router = APIRouter(tags=["detect", "diagnose"])


def _learners_frame(session, course_id: str) -> pd.DataFrame:
    rows = session.execute(select(Learner).where(Learner.course_id == course_id)).scalars().all()
    return pd.DataFrame([{"learner_id": r.id, "course_id": r.course_id, "arm": r.arm, "groups": r.groups,
                          "display_name": r.display_name} for r in rows],
                        columns=["learner_id", "course_id", "arm", "groups", "display_name"])


@router.post("/detect/run")
def run_detect(course_id: str, c: Context = CTX, session=DB, actor: str = STAFF):
    events = events_frame(session, course_id=course_id)
    if events.empty:
        raise HTTPException(404, f"no events for course {course_id}")
    learners = _learners_frame(session, course_id)
    skills, states = c.loop.detect(events, learners)
    by_learner = {lid: g for lid, g in skills.groupby("learner_id")} if len(skills) else {}
    for r in states.itertuples(index=False):
        sk = by_learner.get(r.learner_id)
        details = {
            "skills": [] if sk is None else sk[["skill_id", "state", "action"]].to_dict(orient="records"),
            "struggling_skills": list(r.struggling_skills), "check_skills": list(r.check_skills),
            "productive_skills": list(r.productive_skills), "drift_reasons": list(r.drift_reasons), "week": int(r.week),
        }
        if sk is not None and "reasons" in sk:
            details["check_reasons"] = {s: list(rs) for s, rs in zip(sk["skill_id"], sk["reasons"])
                                        if isinstance(rs, list) and s in r.check_skills}
        session.add(StateSnapshot(learner_id=r.learner_id, course_id=course_id, primary_state=r.primary_state,
                                  action=r.action, p_drift=float(r.p_drift), details=details))
    audit(session, actor, "detect", course_id, learners=len(states))
    return {"course_id": course_id, "learners": len(states),
            "states": states["primary_state"].value_counts().to_dict()}


def latest_states(session, course_id: str) -> pd.DataFrame:
    sub = (select(StateSnapshot.learner_id, func.max(StateSnapshot.id).label("mx"))
           .where(StateSnapshot.course_id == course_id).group_by(StateSnapshot.learner_id).subquery())
    rows = session.execute(select(StateSnapshot).join(sub, StateSnapshot.id == sub.c.mx)).scalars().all()
    return pd.DataFrame([{"learner_id": r.learner_id, "primary_state": r.primary_state, "action": r.action,
                          "p_drift": r.p_drift, "details": r.details, "computed_at": r.computed_at} for r in rows],
                        columns=["learner_id", "primary_state", "action", "p_drift", "details", "computed_at"])


@router.get("/courses/{course_id}/states")
def course_states(course_id: str, session=DB, actor: str = STAFF):
    df = latest_states(session, course_id)
    return {"course_id": course_id, "learners": df.to_dict(orient="records")}


@router.get("/learners/{learner_id}/state")
def learner_state(learner_id: str, session=DB, actor: str = STAFF):
    row = session.execute(select(StateSnapshot).where(StateSnapshot.learner_id == learner_id)
                          .order_by(StateSnapshot.id.desc()).limit(1)).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, "no state computed yet")
    return {"learner_id": learner_id, "primary_state": row.primary_state, "action": row.action,
            "p_drift": row.p_drift, "details": row.details, "computed_at": row.computed_at}


@router.get("/learners/{learner_id}/mastery")
def learner_mastery(learner_id: str, c: Context = CTX, session=DB, actor: str = STAFF):
    from grasp.models.kt import BKT
    from grasp.pipeline import events_to_attempts

    attempts = events_to_attempts(events_frame(session, learner_id=learner_id))
    if attempts.empty:
        return {"learner_id": learner_id, "mastery": []}
    kt = c.loop.kt or BKT()
    if c.loop.kt is None:
        kt.fit(attempts)   # cold start: fit BKT on this learner's own history (weak, but transparent)
    return {"learner_id": learner_id, "mastery": kt.mastery(attempts).to_dict(orient="records")}


class DiagnoseRequest(BaseModel):
    skill_id: str
    question: str
    wrong_answers: list[str]
    params: dict | None = None


@router.post("/diagnose/misconception")
def diagnose(req: DiagnoseRequest, c: Context = CTX, actor: str = STAFF):
    d = c.diagnoser.diagnose(req.skill_id, req.question, req.wrong_answers, req.params)
    return d.__dict__
