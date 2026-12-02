"""Pilot report and pre-registration.

`preregistration()` produces the document to register (e.g. on OSF) *before* launch.
`pilot_report()` runs the registered analysis and states the success criteria verbatim:
  1. statistically significant lift in completion or unassisted scores over the holdout;
  2. no subgroup made worse off;
  3. tutor answer-leak rate near zero in production logs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from grasp.prove.analysis import diff_in_means, holm, lin_adjusted, mde_binary, mde_continuous, subgroup_effects


@dataclass
class PilotPlan:
    title: str = "Grasp pilot: effect of targeted learning support on completion and unassisted mastery"
    institution: str = "[partner institution]"
    term: str = "[term]"
    expected_learners: int = 1500
    baseline_completion: float = 0.70
    unassisted_score_sd: float = 0.20
    holdout_fraction: float = 0.10
    alpha: float = 0.05
    power: float = 0.80
    subgroups: list[str] = field(default_factory=lambda: ["gender", "age_band", "imd_band", "disability", "language"])
    covariates: list[str] = field(default_factory=lambda: ["prior_gpa", "early_activity"])
    leak_rate_ceiling: float = 0.005


def preregistration(plan: PilotPlan) -> str:
    mde_c = mde_binary(plan.baseline_completion, plan.expected_learners, plan.holdout_fraction, plan.alpha, plan.power)
    mde_s = mde_continuous(plan.unassisted_score_sd, plan.expected_learners, plan.holdout_fraction, plan.alpha, plan.power, r2=0.3)
    return f"""# Pre-registration: {plan.title}

Date: {date.today().isoformat()} - Institution: {plan.institution} - Term: {plan.term}

## Design
Individual randomisation at enrolment by a salted SHA-256 hash of the learner id. {plan.holdout_fraction:.0%} of
learners form a permanent holdout that receives every service the institution already provides, but none of
Grasp's additional interventions. Within the treated arm, a contextual bandit keeps a fixed exploration floor.

## Hypotheses
H1. Assignment to Grasp increases course completion relative to the holdout.
H2. Assignment to Grasp increases scores on unassisted, supervised assessments.
H3 (guardrail). No pre-specified subgroup ({", ".join(plan.subgroups)}) is made worse off on either primary outcome.

## Outcomes
Primary: course completion (binary); unassisted supervised assessment score (0-1).
Secondary: time-to-mastery per concept; wheel-spinning episodes resolved; mentor hours per retained learner.
Guardrail: learner satisfaction; opt-out rate; complaints; tutor answer-leak rate (ceiling {plan.leak_rate_ceiling:.1%}).

## Analysis plan
Intention-to-treat. Primary estimator: Lin (2013) regression-adjusted difference in means with HC2 standard
errors, adjusting for pre-treatment covariates ({", ".join(plan.covariates)}). Unadjusted difference in means is
reported alongside. The two primary outcomes are Holm-corrected at alpha = {plan.alpha}. Subgroup effects are
Holm-corrected within each dimension; a subgroup is "made worse" if its corrected effect is negative and
significant.

## Power
Expected learners: {plan.expected_learners}. Baseline completion: {plan.baseline_completion:.0%}.
Minimum detectable effect at {plan.power:.0%} power: {mde_c * 100:.1f} percentage points on completion;
{mde_s:.3f} on the unassisted score (SD {plan.unassisted_score_sd}, covariate R^2 = 0.3).
If these MDEs are larger than the effects judged realistic, the pilot is extended to more courses before launch
rather than run underpowered.

## Data and ethics
Approved by the partner's ethics committee before launch. Learners receive notice of processing and may opt out
of non-essential features. No state label is used for grades, admission, placement or progression.
"""


MIN_HOLDOUT = 100


def pilot_report(df: pd.DataFrame, plan: PilotPlan, leak_rate: float | None = None) -> dict:
    """df: one row per learner with columns treated (0/1), completed (0/1), unassisted_score,
    plan.covariates and plan.subgroups."""
    covs = [c for c in plan.covariates if c in df]
    prim = []
    for outcome in ["completed", "unassisted_score"]:
        d = df.dropna(subset=[outcome])
        Xo = d[covs].to_numpy(dtype=float) if covs else np.zeros((len(d), 1))
        n, frac = len(d), float(1 - d["treated"].mean()) if len(d) else plan.holdout_fraction
        # Power actually achieved with these group sizes: the smallest true effect this sample
        # detects 80% of the time. Effects reported below it are not distinguishable from noise.
        mde = (mde_binary(float(d[outcome].mean()), n, frac, plan.alpha) if outcome == "completed"
               else mde_continuous(float(d[outcome].std()), n, frac, plan.alpha))
        n_control = int((1 - d["treated"]).sum())
        prim.append({"unadjusted": diff_in_means(d[outcome], d["treated"], outcome).as_dict(),
                     "adjusted": lin_adjusted(d[outcome], d["treated"], Xo, outcome).as_dict(),
                     "achieved_mde": round(mde, 5),
                     # Normal-approximation intervals get unreliable with few holdout learners.
                     "small_holdout": n_control < MIN_HOLDOUT})
    p_adj = holm([p["adjusted"]["p_value"] for p in prim])
    for p, ph in zip(prim, p_adj):
        p["adjusted"]["p_holm"] = round(ph, 5)
    subgroup_tables = []
    for g in plan.subgroups:
        if g in df:
            for outcome in ["completed", "unassisted_score"]:
                t = subgroup_effects(df.dropna(subset=[outcome]), outcome, g)
                t.insert(1, "outcome", outcome)
                subgroup_tables.append(t)
    sub = pd.concat(subgroup_tables, ignore_index=True) if subgroup_tables else pd.DataFrame()
    any_worse = bool(sub["made_worse"].eq(True).any()) if "made_worse" in sub else False
    lift = any(p["adjusted"]["estimate"] > 0 and p["adjusted"]["p_holm"] < plan.alpha for p in prim)
    criteria = {
        "significant_primary_lift": lift,
        "no_subgroup_worse": not any_worse,
        "leak_rate_ok": None if leak_rate is None else leak_rate <= plan.leak_rate_ceiling,
    }
    sub = sub.astype(object).where(sub.notna(), None)   # JSON has no NaN ("too few learners" rows)
    return {"primary": prim, "subgroups": sub.to_dict(orient="records"), "criteria": criteria,
            "success": lift and not any_worse and (criteria["leak_rate_ok"] in (True, None))}
