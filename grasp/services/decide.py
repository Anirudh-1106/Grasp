"""Decide: plan mentor outreach under capacity by expected uplift; mentors approve or override;
outcomes feed the bandit (Prove -> Decide)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from grasp.db import audit
from grasp.db.models import Intervention, Learner
from grasp.services.context import CTX, DB, STAFF, Context
from grasp.services.detect import _learners_frame, latest_states

router = APIRouter(tags=["decide"])


class PlanRequest(BaseModel):
    course_id: str
    capacity: int | None = None
    group_col: str | None = None
    group_floors: dict[str, float] | None = None


@router.post("/decide/outreach")
def plan_outreach(req: PlanRequest, c: Context = CTX, session=DB, actor: str = STAFF):
    states = latest_states(session, req.course_id)
    if states.empty:
        raise HTTPException(409, "run /detect/run first")
    learners = _learners_frame(session, req.course_id)
    capacity = req.capacity or c.settings.mentor_calls_per_week
    plan = c.loop.plan_outreach(states, learners, capacity, req.group_col, req.group_floors)
    created = []
    for r in plan[plan["selected"]].itertuples(index=False):
        reasons = (states.set_index("learner_id").loc[r.learner_id, "details"] or {}).get("drift_reasons", [])
        iv = Intervention(learner_id=r.learner_id, course_id=req.course_id, kind="mentor_outreach",
                          variant=r.channel, propensity=float(r.propensity), expected_uplift=float(r.uplift),
                          context=list(r.context), status="proposed",
                          reason={"allocation": r.reason, "drivers": reasons})
        session.add(iv)
        session.flush()
        created.append({"intervention_id": iv.id, "learner_id": r.learner_id, "channel": r.channel,
                        "expected_uplift": round(float(r.uplift), 4), "p_drift": round(float(r.p_drift), 4),
                        "why": reasons, "allocation": r.reason})
    skipped = plan[~plan["selected"]][["learner_id", "reason"]].to_dict(orient="records")
    audit(session, actor, "plan_outreach", req.course_id, proposed=len(created), capacity=capacity)
    return {"capacity": capacity, "proposed": created, "not_selected": skipped}


@router.get("/interventions")
def list_interventions(course_id: str, status: str | None = None, session=DB, actor: str = STAFF):
    q = select(Intervention).where(Intervention.course_id == course_id)
    if status:
        q = q.where(Intervention.status == status)
    rows = session.execute(q.order_by(Intervention.expected_uplift.desc().nulls_last())).scalars().all()
    return [{"id": r.id, "learner_id": r.learner_id, "kind": r.kind, "variant": r.variant, "status": r.status,
             "expected_uplift": r.expected_uplift, "reason": r.reason, "reward": r.reward} for r in rows]


class Review(BaseModel):
    decision: str                # approve | override
    mentor: str
    note: str | None = None


@router.post("/interventions/{iid}/review")
def review(iid: int, body: Review, session=DB, actor: str = STAFF):
    iv = session.get(Intervention, iid)
    if iv is None:
        raise HTTPException(404, "intervention not found")
    if body.decision not in ("approve", "override"):
        raise HTTPException(422, "decision must be approve or override")
    iv.status = "approved" if body.decision == "approve" else "overridden"
    audit(session, body.mentor, f"intervention_{body.decision}", str(iid), note=body.note)
    return {"id": iid, "status": iv.status}


class Reward(BaseModel):
    reward: float                # e.g. 1 = re-engaged within 7 days


@router.post("/interventions/{iid}/outcome")
def record_outcome(iid: int, body: Reward, c: Context = CTX, session=DB, actor: str = STAFF):
    iv = session.get(Intervention, iid)
    if iv is None:
        raise HTTPException(404, "intervention not found")
    iv.reward = body.reward
    iv.status = "done"
    if iv.kind == "mentor_outreach" and iv.variant and iv.context:
        c.loop.record_reward(iv.context, iv.variant, body.reward)
    audit(session, actor, "intervention_outcome", str(iid), reward=body.reward)
    return {"id": iid, "status": iv.status, "bandit_expected": c.loop.bandit.expected_rewards(iv.context or [0, 0, 0])}


@router.get("/learners/{learner_id}/arm")
def learner_arm(learner_id: str, session=DB, actor: str = STAFF):
    lr = session.get(Learner, learner_id)
    if lr is None:
        raise HTTPException(404, "unknown learner")
    return {"learner_id": learner_id, "arm": lr.arm}
