"""Attempt-level features.

Personalisation is done by normalisation, not per-learner models: each response time is first
compared with what the item usually takes (difficulty), then with the learner's own running
baseline of those residuals. A learner who is always quick is not flagged for being quick.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

EARLY_FEATURES = [
    "n_attempts", "correct_rate", "last_correct", "max_streak", "final_streak", "correct_slope",
    "hint_mean", "hint_before_rate", "hint_any_rate", "rt_item_z_mean", "rt_item_z_last",
    "rt_slope", "wrong_after_hint_rate", "difficulty_mean", "learner_prior_mastery",
]

HOLLOW_FEATURES = [
    "practice_correct", "unsup_speed_z", "unsup_speed_self_z", "paste_mean", "linearity_mean",
    "sup_minus_unsup_correct", "fast_correct_rate", "n_unsupervised",
]


def add_attempt_features(attempts: pd.DataFrame) -> pd.DataFrame:
    """Add rt_item_z (vs item/skill norm) and rt_self_z (vs learner's own running baseline)."""
    df = attempts.sort_values(["learner_id", "timestamp"]).copy()
    log_rt = np.log(df["response_time_s"].clip(lower=0.5))
    key = "item_id" if df["item_id"].nunique() < len(df) / 3 else "skill_id"
    grp = log_rt.groupby(df[key])
    sd = grp.transform("std").fillna(0)
    df["rt_item_z"] = ((log_rt - grp.transform("mean")) / sd.where(sd > 1e-6, 1.0)).clip(-5, 5)
    # Learner baseline: expanding mean/std of their own earlier residuals (shifted: no leakage).
    x = df["rt_item_z"]
    g = df.groupby("learner_id")
    n_prev = g.cumcount()                                   # earlier attempts by this learner
    s_prev = g["rt_item_z"].cumsum() - x
    ss_prev = (x ** 2).groupby(df["learner_id"]).cumsum() - x ** 2
    base_mean = (s_prev / n_prev.where(n_prev > 0)).fillna(0.0)
    var = (ss_prev - n_prev * base_mean ** 2) / (n_prev - 1).where(n_prev > 1)
    base_std = np.sqrt(var.clip(lower=0)).fillna(1.0).clip(lower=0.3)
    df["rt_self_z"] = ((x - base_mean) / base_std).clip(-6, 6)
    return df


def early_sequence_features(attempts: pd.DataFrame, k: int) -> pd.DataFrame:
    """Summarise the first k attempts of every learner-skill sequence.

    `learner_prior_mastery` is the share of the learner's *earlier* skills (by start time) on
    which they reached three-in-a-row, a cheap stand-in for a knowledge-tracing prior.
    """
    if "rt_item_z" not in attempts:
        attempts = add_attempt_features(attempts)
    df = attempts.sort_values(["learner_id", "skill_id", "attempt_number"])
    prior = _prior_mastery(df)
    keys = ["learner_id", "skill_id"]
    h = df.groupby(keys, sort=False).head(k).copy()
    g = h.groupby(keys, sort=False)
    h["c"] = h["correct"].astype(float)
    h["pos"] = g.cumcount().astype(float)
    h["hint_any"] = (h["hint_count"] > 0).astype(float)
    h["hba"] = h["hint_before_attempt"].astype(float)
    # Current run of consecutive correct answers, per sequence.
    run_id = (h["c"] == 0).astype(int).groupby([h[c] for c in keys]).cumsum()
    h["streak"] = h["c"] * (h.groupby(keys + [run_id], sort=False).cumcount() + 1)
    prev_hint = g["hint_count"].shift(1)
    h["after_hint"] = (prev_hint > 0).astype(float)
    h["wrong_after_hint"] = ((prev_hint > 0) & (h["c"] == 0)).astype(float)
    for col in ("c", "rt_item_z"):
        h[f"pos_{col}"] = h["pos"] * h[col]
    h["pos2"] = h["pos"] ** 2
    a = g.agg(
        n_attempts=("c", "size"), correct_rate=("c", "mean"), last_correct=("c", "last"),
        max_streak=("streak", "max"), final_streak=("streak", "last"),
        hint_mean=("hint_count", "mean"), hint_before_rate=("hba", "mean"), hint_any_rate=("hint_any", "mean"),
        rt_item_z_mean=("rt_item_z", "mean"), rt_item_z_last=("rt_item_z", "last"),
        difficulty_mean=("item_difficulty", "mean"), n_after_hint=("after_hint", "sum"),
        n_wrong_after_hint=("wrong_after_hint", "sum"), pos_mean=("pos", "mean"), pos2_mean=("pos2", "mean"),
        pos_c=("pos_c", "mean"), pos_rt=("pos_rt_item_z", "mean"),
    ).reset_index()
    var_x = (a["pos2_mean"] - a["pos_mean"] ** 2).where(lambda v: v > 1e-9)
    a["correct_slope"] = ((a["pos_c"] - a["pos_mean"] * a["correct_rate"]) / var_x).fillna(0.0)
    a["rt_slope"] = ((a["pos_rt"] - a["pos_mean"] * a["rt_item_z_mean"]) / var_x).fillna(0.0)
    a["wrong_after_hint_rate"] = (a["n_wrong_after_hint"] / a["n_after_hint"].where(a["n_after_hint"] > 0)).fillna(0.0)
    a["learner_prior_mastery"] = [prior.get(t, 0.5) for t in zip(a["learner_id"], a["skill_id"])]
    return a[keys + EARLY_FEATURES]


def _prior_mastery(df: pd.DataFrame) -> dict[tuple[str, str], float]:
    starts = df.groupby(["learner_id", "skill_id"])["timestamp"].min().reset_index()
    mastered = df.groupby(["learner_id", "skill_id"])["correct"].apply(_reached_mastery).rename("m").reset_index()
    seq = starts.merge(mastered).sort_values(["learner_id", "timestamp"])
    out = {}
    for lid, g in seq.groupby("learner_id", sort=False):
        done = total = 0
        for sid, m in zip(g["skill_id"], g["m"]):
            out[(lid, sid)] = (done + 1) / (total + 2)    # Laplace-smoothed
            done += int(m)
            total += 1
    return out


def _reached_mastery(correct: pd.Series, run: int = 3) -> bool:
    streak = 0
    for v in correct:
        streak = streak + 1 if v else 0
        if streak >= run:
            return True
    return False


def hollow_features(attempts: pd.DataFrame) -> pd.DataFrame:
    """Per learner-skill signals for hollow mastery.

    Fast-and-correct unsupervised work, paste-heavy or linear (transcribed) answers, and a gap
    between unsupervised and supervised correctness. None of these is evidence of misconduct;
    together they only justify scheduling a short unassisted check.
    """
    if "rt_self_z" not in attempts:
        attempts = add_attempt_features(attempts)
    df = attempts.copy()
    if "supervised" not in df:
        df["supervised"] = False
    for col in ("paste_ratio", "linearity"):
        if col not in df:
            df[col] = np.nan
    rows = []
    for (lid, sid), g in df.groupby(["learner_id", "skill_id"], sort=False):
        un = g[~g["supervised"]]
        su = g[g["supervised"]]
        fast_correct = ((un["rt_item_z"] < -1.0) & un["correct"]).mean() if len(un) else 0.0
        rows.append({
            "learner_id": lid, "skill_id": sid,
            "practice_correct": g["correct"].mean(),
            "unsup_speed_z": un["rt_item_z"].mean() if len(un) else 0.0,
            "unsup_speed_self_z": un["rt_self_z"].mean() if len(un) else 0.0,
            "paste_mean": un["paste_ratio"].mean() if un["paste_ratio"].notna().any() else 0.0,
            "linearity_mean": un["linearity"].mean() if un["linearity"].notna().any() else 0.5,
            "sup_minus_unsup_correct": (su["correct"].mean() - un["correct"].mean()) if len(su) and len(un) else 0.0,
            "fast_correct_rate": fast_correct,
            "n_unsupervised": len(un),
        })
    return pd.DataFrame(rows)
