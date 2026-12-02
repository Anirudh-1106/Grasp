"""Read models for the mentor/faculty dashboard."""

from __future__ import annotations

import pandas as pd
from fastapi import APIRouter
from sqlalchemy import func, select

from grasp.db.models import CheckRow, Intervention, Learner, TutorSessionRow
from grasp.services.context import DB, STAFF
from grasp.services.detect import latest_states

router = APIRouter(tags=["dashboard"])

PRIORITY = {"drifting": 0, "unproductive_struggle": 1, "hollow_mastery": 2, "productive_struggle": 3, "on_track": 4}


@router.get("/dashboard/summary")
def summary(course_id: str, session=DB, actor: str = STAFF):
    states = latest_states(session, course_id)
    arms = dict(session.execute(select(Learner.arm, func.count()).where(Learner.course_id == course_id)
                                .group_by(Learner.arm)).all())
    ivs = dict(session.execute(select(Intervention.status, func.count()).where(Intervention.course_id == course_id)
                               .group_by(Intervention.status)).all())
    learner_ids = select(Learner.id).where(Learner.course_id == course_id)
    tutor = session.execute(select(func.count(TutorSessionRow.id), func.coalesce(func.sum(TutorSessionRow.leaks_blocked), 0))
                            .where(TutorSessionRow.learner_id.in_(learner_ids))).one()
    checks = session.execute(select(CheckRow).where(CheckRow.learner_id.in_(learner_ids))).scalars().all()
    outcomes = {}
    for k in checks:
        if k.result:
            outcomes[k.result["outcome"]] = outcomes.get(k.result["outcome"], 0) + 1
    by_arm = {}
    if not states.empty:
        arm_rows = session.execute(select(Learner.id, Learner.arm).where(Learner.course_id == course_id)).all()
        st = states.merge(pd.DataFrame(arm_rows, columns=["learner_id", "arm"]), on="learner_id")
        by_arm = {arm: g["primary_state"].value_counts().to_dict() for arm, g in st.groupby("arm")}
        by_arm_drift = st.groupby("arm")["p_drift"].mean().round(4).to_dict()
    else:
        by_arm_drift = {}
    return {
        "course_id": course_id,
        "learners": int(sum(arms.values())), "arms": arms,
        "states": states["primary_state"].value_counts().to_dict() if not states.empty else {},
        "states_by_arm": by_arm, "mean_p_drift_by_arm": by_arm_drift,
        "interventions": ivs,
        "tutor_sessions": int(tutor[0]), "tutor_drafts_blocked": int(tutor[1]),
        "checks": {"total": len(checks), **outcomes},
        "computed_at": states["computed_at"].max() if not states.empty else None,
    }


@router.get("/dashboard/learners")
def learners(course_id: str, state: str | None = None, limit: int = 200, session=DB, actor: str = STAFF):
    states = latest_states(session, course_id)
    if states.empty:
        return []
    meta = {r.id: r for r in session.execute(select(Learner).where(Learner.course_id == course_id)).scalars()}
    uplift = {r.learner_id: r for r in session.execute(
        select(Intervention).where(Intervention.course_id == course_id, Intervention.kind == "mentor_outreach")
        .order_by(Intervention.id)).scalars()}
    rows = []
    for r in states.itertuples(index=False):
        if state and r.primary_state != state:
            continue
        m = meta.get(r.learner_id)
        iv = uplift.get(r.learner_id)
        d = r.details or {}
        rows.append({
            "learner_id": r.learner_id, "display_name": m.display_name if m else None, "arm": m.arm if m else None,
            "primary_state": r.primary_state, "action": r.action, "p_drift": round(r.p_drift, 4),
            "struggling_skills": d.get("struggling_skills", []), "check_skills": d.get("check_skills", []),
            "productive_skills": d.get("productive_skills", []), "why": d.get("drift_reasons", []),
            "check_reasons": d.get("check_reasons", {}),
            "expected_uplift": iv.expected_uplift if iv else None, "intervention_id": iv.id if iv else None,
            "intervention_status": iv.status if iv else None, "channel": iv.variant if iv else None,
        })
    rows.sort(key=lambda x: (PRIORITY.get(x["primary_state"], 9), -(x["expected_uplift"] or 0), -x["p_drift"]))
    return rows[:limit]
