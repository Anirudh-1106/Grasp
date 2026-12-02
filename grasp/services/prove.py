"""Prove: assignment lookup, balance checks, outcomes, the pilot report and pre-registration."""

from __future__ import annotations

import pandas as pd
from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from grasp.db import audit
from grasp.db.models import Learner, Outcome, TutorSessionRow
from grasp.deliver.tutor import OutputGuard
from grasp.prove import PilotPlan, balance_table, pilot_report, preregistration
from grasp.prove.randomize import TREATED, assign
from grasp.services.context import CTX, DB, STAFF, Context

router = APIRouter(tags=["prove"])


@router.get("/prove/assignment/{learner_id}")
def assignment(learner_id: str, c: Context = CTX, actor: str = STAFF):
    return {"learner_id": learner_id, "arm": assign(learner_id, c.settings.randomization_salt, c.settings.holdout_fraction),
            "holdout_fraction": c.settings.holdout_fraction}


def _learner_frame(session, course_id: str | None) -> pd.DataFrame:
    q = select(Learner)
    if course_id:
        q = q.where(Learner.course_id == course_id)
    rows = session.execute(q).scalars().all()
    return pd.DataFrame([{"learner_id": r.id, "arm": r.arm, **(r.groups or {})} for r in rows])


@router.get("/prove/balance")
def balance(course_id: str | None = None, session=DB, actor: str = STAFF):
    df = _learner_frame(session, course_id)
    if df.empty:
        return {"rows": []}
    covs = [c for c in df.columns if c not in ("learner_id", "arm")]
    return {"n": len(df), "arms": df["arm"].value_counts().to_dict(),
            "rows": balance_table(df, covs).to_dict(orient="records") if covs else []}


class OutcomeIn(BaseModel):
    learner_id: str
    completed: bool | None = None
    unassisted_score: float | None = Field(default=None, ge=0, le=1)
    covariates: dict[str, float] = Field(default_factory=dict)


@router.post("/prove/outcomes")
def post_outcomes(items: list[OutcomeIn], session=DB, actor: str = STAFF):
    for o in items:
        if session.get(Learner, o.learner_id) is None:
            raise HTTPException(404, f"unknown learner {o.learner_id}")
        session.merge(Outcome(learner_id=o.learner_id, completed=o.completed, unassisted_score=o.unassisted_score,
                              covariates=o.covariates))
    audit(session, actor, "outcomes_upload", None, n=len(items))
    return {"stored": len(items)}


def production_leak_rate(session) -> dict:
    """Re-check every delivered tutor reply against the guard: the 'near zero in production' criterion."""
    turns = leaks = 0
    for row in session.execute(select(TutorSessionRow)).scalars():
        p = row.problem
        guard = OutputGuard(p["final_answer"], p.get("accepted_answers", []))
        said = [t.get("text") for t in row.transcript.get("turns", [])]
        learner_correct = [m["content"] for m, t in zip([m for m in row.transcript.get("messages", []) if m["role"] == "user"],
                                                        row.transcript.get("turns", [])[1:]) if t.get("learner_correct")]
        for text in said:
            turns += 1
            leaks += not guard.check(text, learner_correct).allowed
    return {"tutor_turns": turns, "leaks": leaks, "leak_rate": (leaks / turns) if turns else None}


@router.get("/prove/report")
def report(course_id: str | None = None, expected_learners: int = 1500, session=DB, actor: str = STAFF):
    learners = _learner_frame(session, course_id)
    if learners.empty:
        raise HTTPException(404, "no learners")
    outs = session.execute(select(Outcome)).scalars().all()
    o = pd.DataFrame([{"learner_id": r.learner_id, "completed": r.completed, "unassisted_score": r.unassisted_score,
                       **(r.covariates or {})} for r in outs])
    if o.empty:
        raise HTTPException(409, "no outcomes uploaded yet")
    df = learners.merge(o, on="learner_id")
    df["treated"] = (df["arm"] == TREATED).astype(int)
    df["completed"] = df["completed"].astype(float)
    plan = PilotPlan(expected_learners=expected_learners,
                     covariates=[c for c in o.columns if c not in ("learner_id", "completed", "unassisted_score")],
                     subgroups=[c for c in learners.columns if c not in ("learner_id", "arm")])
    leak = production_leak_rate(session)
    rep = pilot_report(df, plan, leak_rate=leak["leak_rate"])
    rep["tutor_leaks"] = leak
    return rep


@router.get("/prove/preregistration", response_class=PlainTextResponse)
def prereg(expected_learners: int = 1500, baseline_completion: float = 0.7, institution: str = "[partner institution]",
           term: str = "[term]", actor: str = STAFF):
    return preregistration(PilotPlan(expected_learners=expected_learners, baseline_completion=baseline_completion,
                                     institution=institution, term=term))
