"""Synthetic learning telemetry with known ground truth.

The simulator exists so every part of the loop can be built, tested and demonstrated before
a pilot produces real data. It is not a substitute for OULAD/ASSISTments or pilot data, and
no result computed on it is reported as evidence.

Each learner gets a latent ability, a group profile (for fairness audits) and an archetype:

* productive   - learns through early errors (BKT with healthy learn rate)
* wheel_spin   - on some skills, learn rate is ~0: many attempts, no mastery, hint abuse/avoidance
* hollow       - unsupervised practice is fast and correct (AI-assisted) but knowledge does not
                 grow, so unassisted checks reveal the gap
* drifter      - weekly activity decays from a random week; ends in withdrawal/inactivity

Institutions differ (non-IID) in ability mean and drift prevalence, which the federated
learning simulation relies on. Treatment effects are heterogeneous and inverted-U in baseline
risk, mirroring Athey, Keleher & Spiess: intermediate-risk learners benefit most and the very
highest-risk learners can be slightly harmed by outreach.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

ARCHETYPES = ("productive", "wheel_spin", "hollow", "drifter")
GROUPS = {
    "gender": (["F", "M"], [0.5, 0.5]),
    "age_band": (["0-35", "35-55", "55+"], [0.7, 0.25, 0.05]),
    "imd_band": (["low", "mid", "high"], [0.3, 0.4, 0.3]),   # deprivation band
    "disability": (["N", "Y"], [0.9, 0.1]),
    "language": (["en", "hi", "ta"], [0.5, 0.3, 0.2]),       # language of instruction
}


@dataclass
class SimConfig:
    n_learners: int = 1500
    n_skills: int = 8
    n_weeks: int = 16
    n_institutions: int = 3
    seed: int = 7
    archetype_probs: tuple[float, float, float, float] = (0.55, 0.15, 0.12, 0.18)
    max_attempts: int = 15
    start: datetime = field(default_factory=lambda: datetime(2026, 7, 1, tzinfo=timezone.utc))


@dataclass
class SyntheticData:
    learners: pd.DataFrame
    attempts: pd.DataFrame
    checks: pd.DataFrame
    weekly: pd.DataFrame
    skills: pd.DataFrame


def _sigmoid(x):
    return 1.0 / (1.0 + np.exp(-x))


def generate(cfg: SimConfig | None = None) -> SyntheticData:
    cfg = cfg or SimConfig()
    rng = np.random.default_rng(cfg.seed)

    skills = pd.DataFrame({
        "skill_id": [f"S{k:02d}" for k in range(cfg.n_skills)],
        "difficulty": rng.normal(0.0, 0.8, cfg.n_skills).round(3),
        "base_time_s": rng.uniform(30, 90, cfg.n_skills).round(1),
    })

    # Institutions differ in ability and drift prevalence (non-IID).
    inst_shift = rng.normal(0.0, 0.4, cfg.n_institutions)
    inst_drift = np.clip(rng.normal(1.0, 0.35, cfg.n_institutions), 0.4, 1.8)

    rows = []
    for i in range(cfg.n_learners):
        inst = int(rng.integers(cfg.n_institutions))
        probs = np.array(cfg.archetype_probs, dtype=float)
        probs[3] *= inst_drift[inst]
        probs /= probs.sum()
        arche = ARCHETYPES[int(rng.choice(4, p=probs))]
        g = {k: rng.choice(v[0], p=v[1]) for k, v in GROUPS.items()}
        ability = rng.normal(inst_shift[inst], 1.0)
        # Deprivation correlates weakly with ability, so fairness audits have something to find.
        ability -= {"low": 0.0, "mid": 0.1, "high": 0.3}[g["imd_band"]]
        rows.append({
            "learner_id": f"L{i:05d}",
            "institution_id": f"I{inst}",
            "course_id": f"C{inst}",
            "archetype": arche,
            "ability": round(float(ability), 4),
            "speed": round(float(np.exp(rng.normal(0, 0.25))), 4),
            **g,
        })
    learners = pd.DataFrame(rows)

    attempts, checks = _simulate_practice(learners, skills, cfg, rng)
    weekly, drift = _simulate_weekly(learners, cfg, rng)
    learners = learners.merge(drift, on="learner_id")
    learners = _attach_treatment_effects(learners, weekly, rng)
    return SyntheticData(learners=learners, attempts=attempts, checks=checks, weekly=weekly, skills=skills)


def _simulate_practice(learners, skills, cfg, rng):
    att_rows, chk_rows = [], []
    guess, slip = 0.2, 0.1
    for lr in learners.itertuples(index=False):
        n_spin = int(rng.integers(1, 4)) if lr.archetype == "wheel_spin" else 0
        spin_skills = set(rng.choice(len(skills), size=n_spin, replace=False)) if n_spin else set()
        hint_style = rng.choice(["abuse", "avoid"]) if lr.archetype == "wheel_spin" else "normal"
        quit_after = int(rng.integers(4, 9)) if lr.archetype == "drifter" else cfg.max_attempts
        t = cfg.start + timedelta(hours=float(rng.uniform(0, 72)))
        for s_idx, sk in enumerate(skills.itertuples(index=False)):
            p_known = 0.35 * _sigmoid(lr.ability - sk.difficulty - 0.5)
            if s_idx in spin_skills:
                p_learn = 0.01
            elif lr.archetype == "hollow":
                p_learn = 0.05    # the AI did the work; little is learned
            else:
                p_learn = 0.08 + 0.3 * _sigmoid(lr.ability - sk.difficulty)
            known = rng.random() < p_known
            streak, n = 0, 0
            limit = min(cfg.max_attempts, quit_after) if s_idx >= 3 else cfg.max_attempts
            while n < limit:
                n += 1
                supervised = rng.random() < 0.15
                ai_assisted = lr.archetype == "hollow" and not supervised and rng.random() < 0.85
                if ai_assisted:
                    correct = rng.random() < 0.95
                    rt = sk.base_time_s * 0.22 * float(np.exp(rng.normal(0, 0.2)))
                    paste_ratio = float(np.clip(rng.normal(0.7, 0.15), 0, 1))
                    linearity = float(np.clip(rng.normal(0.95, 0.03), 0, 1))
                else:
                    correct = rng.random() < ((1 - slip) if known else guess)
                    rt = sk.base_time_s * lr.speed * float(np.exp(0.25 * sk.difficulty + rng.normal(0, 0.35)))
                    if s_idx in spin_skills:
                        rt *= 1.3
                    paste_ratio = float(np.clip(rng.normal(0.03, 0.03), 0, 1))
                    linearity = float(np.clip(rng.normal(0.55, 0.12), 0, 1))
                if hint_style == "abuse" and s_idx in spin_skills:
                    hints = int(rng.poisson(2.5))
                elif hint_style == "avoid":
                    hints = 0
                else:
                    hints = int(rng.random() < (0.1 if known else 0.3))
                att_rows.append((lr.learner_id, lr.course_id, sk.skill_id, f"{sk.skill_id}-Q{n:02d}",
                                 t, n, bool(correct), round(rt, 2), float(sk.difficulty), hints,
                                 bool(hints > 0 and rng.random() < 0.6), supervised,
                                 round(paste_ratio, 3), round(linearity, 3)))
                t += timedelta(seconds=rt + float(rng.uniform(5, 60)))
                streak = streak + 1 if correct else 0
                if not known and rng.random() < p_learn:
                    known = True
                if streak >= 3:
                    break
            # Unassisted, supervised check after practice on the skill.
            p_check = 0.88 if known else 0.22
            chk_rows.append((lr.learner_id, lr.course_id, sk.skill_id, t + timedelta(hours=1),
                             round(float(np.clip(rng.normal(p_check, 0.1), 0, 1)), 3), bool(known)))
            t += timedelta(hours=float(rng.uniform(12, 72)))
    attempts = pd.DataFrame(att_rows, columns=[
        "learner_id", "course_id", "skill_id", "item_id", "timestamp", "attempt_number", "correct",
        "response_time_s", "item_difficulty", "hint_count", "hint_before_attempt", "supervised",
        "paste_ratio", "linearity"])
    checks = pd.DataFrame(chk_rows, columns=["learner_id", "course_id", "skill_id", "timestamp",
                                             "check_score", "truly_mastered"])
    return attempts, checks


def _simulate_weekly(learners, cfg, rng):
    rows, outcome = [], []
    for lr in learners.itertuples(index=False):
        base = float(np.exp(rng.normal(3.3 + 0.2 * lr.ability, 0.4)))
        drift_week = int(rng.integers(3, cfg.n_weeks - 2)) if lr.archetype == "drifter" else cfg.n_weeks + 99
        decay = float(rng.uniform(0.35, 0.7))
        last_active = 0
        withdrew_week = None
        for w in range(1, cfg.n_weeks + 1):
            mult = 1.0 if w < drift_week else decay ** (w - drift_week + 1)
            clicks = int(rng.poisson(base * mult * float(np.exp(rng.normal(0, 0.25)))))
            if withdrew_week is not None:
                clicks = 0
            sessions = int(min(clicks // 8 + (clicks > 0), 14))
            if clicks > 0:
                last_active = w
            missed = int(rng.random() < (0.05 + (0.5 if w >= drift_week else 0.0)))
            score = np.nan
            if w % 4 == 0:
                sc = _sigmoid(0.8 * lr.ability + 0.6 - (1.2 if w >= drift_week else 0)) + rng.normal(0, 0.08)
                score = float(np.clip(sc, 0, 1)) if clicks > 0 else 0.0
            rows.append((lr.learner_id, lr.course_id, w, clicks, sessions, round(clicks * 1.7, 1),
                         missed, score, (w - last_active) * 7))
            if withdrew_week is None and w >= drift_week and mult < 0.08 and rng.random() < 0.5:
                withdrew_week = w
        low_perf_fail = rng.random() < 0.08 * _sigmoid(-lr.ability)
        drifted = withdrew_week is not None or (cfg.n_weeks - last_active) >= 2 or low_perf_fail
        outcome.append({"learner_id": lr.learner_id, "drift_outcome": int(drifted),
                        "drift_week": drift_week if drift_week <= cfg.n_weeks else -1,
                        "withdrew_week": withdrew_week if withdrew_week is not None else -1})
    weekly = pd.DataFrame(rows, columns=["learner_id", "course_id", "week", "clicks", "sessions",
                                         "minutes", "deadlines_missed", "assessment_score",
                                         "days_since_active"])
    return weekly, pd.DataFrame(outcome)


def _attach_treatment_effects(learners, weekly, rng):
    """Ground-truth effect of mentor outreach on P(drift), used only to evaluate uplift models."""
    early = weekly[weekly.week <= 4].groupby("learner_id").agg(
        clicks=("clicks", "mean"), missed=("deadlines_missed", "sum"))
    df = learners.join(early, on="learner_id")
    z = -2.4 - 0.7 * df["ability"] - 0.02 * (df["clicks"] - 30) + 0.5 * df["missed"]
    z += np.where(df["archetype"] == "drifter", 3.0, 0.0)
    p0 = _sigmoid(z)
    # Inverted-U benefit; slight harm at the very top of the risk distribution.
    tau = -0.30 * 4 * p0 * (1 - p0) + 0.06 * (p0 > 0.85)
    tau += rng.normal(0, 0.02, len(df))
    learners = learners.copy()
    learners["true_p0"] = p0.round(4).values
    learners["true_uplift"] = (-tau).round(4).values   # positive = outreach reduces drift
    return learners


def simulate_pilot_outcome(learners: pd.DataFrame, treated: np.ndarray, seed: int = 0) -> np.ndarray:
    """Draw drift outcomes under a treatment assignment, using the ground-truth effects.

    Uses its own random stream (spawn key), so a caller that drew the assignment from
    `default_rng(seed)` with the same seed does not get outcomes correlated with treatment.
    """
    rng = np.random.default_rng(np.random.SeedSequence(seed, spawn_key=(0x0C, 0x7E)))
    p = np.clip(learners["true_p0"].to_numpy() - treated * learners["true_uplift"].to_numpy(), 0.001, 0.999)
    return (rng.random(len(p)) < p).astype(int)
