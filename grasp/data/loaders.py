"""Loaders that map public datasets onto Grasp's frame layout.

Both loaders return the same column names the synthetic generator produces, so every model and
experiment runs unchanged on real data.

* OULAD (Open University Learning Analytics Dataset): https://analyse.kmi.open.ac.uk/open_dataset
  Unzip into one folder containing studentInfo.csv, studentVle.csv, studentAssessment.csv,
  assessments.csv and studentRegistration.csv.
* ASSISTments 2009-2010 skill-builder: skill_builder_data.csv (or the "corrected" variant).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd


def load_oulad(folder: str | Path, max_weeks: int = 40) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (learners, weekly). Each code_module acts as a simulated institution."""
    folder = Path(folder)
    info = pd.read_csv(folder / "studentInfo.csv", na_values=["?"])
    vle = pd.read_csv(folder / "studentVle.csv", na_values=["?"])
    sa = pd.read_csv(folder / "studentAssessment.csv", na_values=["?"])
    assess = pd.read_csv(folder / "assessments.csv", na_values=["?"])

    def key(df):
        return df["code_module"] + "_" + df["code_presentation"] + "_" + df["id_student"].astype(str)

    info["learner_id"] = key(info)
    info["course_id"] = info["code_module"] + "_" + info["code_presentation"]
    info["institution_id"] = info["code_module"]
    info["drift_outcome"] = info["final_result"].isin(["Withdrawn", "Fail"]).astype(int)
    info["imd_band"] = info["imd_band"].fillna("unknown").map(_imd_bucket)
    info["presentation"] = info["code_presentation"]
    # Day the student left the module (NaN if they never did). Evaluations must drop learners who
    # had already left by the prediction week: their "drift" is a known fact, not a prediction.
    reg_path = folder / "studentRegistration.csv"
    if reg_path.exists():
        reg = pd.read_csv(reg_path, na_values=["?"])
        reg["learner_id"] = key(reg)
        info = info.merge(reg[["learner_id", "date_unregistration"]], on="learner_id", how="left")
        info["unregistered_day"] = pd.to_numeric(info["date_unregistration"], errors="coerce")
    else:
        info["unregistered_day"] = np.nan
    learners = info[["learner_id", "course_id", "institution_id", "presentation", "gender", "age_band", "imd_band",
                     "disability", "final_result", "drift_outcome", "unregistered_day"]].copy()

    vle["learner_id"] = key(vle)
    vle["week"] = (vle["date"].clip(lower=0) // 7 + 1).astype(int)
    vle = vle[vle["week"] <= max_weeks]
    clicks = vle.groupby(["learner_id", "week"]).agg(clicks=("sum_click", "sum"),
                                                     sessions=("date", "nunique")).reset_index()

    sa = sa.merge(assess[["id_assessment", "code_module", "code_presentation", "date"]], on="id_assessment")
    sa["learner_id"] = key(sa)
    sa["week"] = (sa["date_submitted"].clip(lower=0) // 7 + 1).astype(int)
    sa["late"] = (sa["date_submitted"] > sa["date"]).astype(int)
    sa["score"] = pd.to_numeric(sa["score"], errors="coerce") / 100.0
    scores = sa.groupby(["learner_id", "week"]).agg(assessment_score=("score", "mean"),
                                                    deadlines_missed=("late", "sum")).reset_index()

    # Dense learner x week grid, so inactivity is visible as explicit zero rows.
    grid = pd.MultiIndex.from_product([learners["learner_id"], range(1, max_weeks + 1)],
                                      names=["learner_id", "week"]).to_frame(index=False)
    weekly = grid.merge(clicks, how="left").merge(scores, how="left")
    weekly[["clicks", "sessions", "deadlines_missed"]] = weekly[["clicks", "sessions", "deadlines_missed"]].fillna(0)
    weekly = weekly.merge(learners[["learner_id", "course_id"]], on="learner_id")
    weekly["minutes"] = np.nan  # not available in OULAD
    weekly = weekly.sort_values(["learner_id", "week"])
    weekly["days_since_active"] = _days_since_active(weekly)
    return learners, weekly.reset_index(drop=True)


def _imd_bucket(v: str) -> str:
    if v == "unknown" or not str(v)[:1].isdigit():
        return "unknown"
    lo = int(str(v).split("-")[0].rstrip("%"))
    return "high" if lo < 30 else ("mid" if lo < 70 else "low")   # low IMD decile = high deprivation


def _days_since_active(weekly: pd.DataFrame) -> pd.Series:
    out = np.zeros(len(weekly))
    last, prev_id = 0, None
    for idx, (lid, w, c) in enumerate(zip(weekly["learner_id"], weekly["week"], weekly["clicks"])):
        if lid != prev_id:
            last, prev_id = 0, lid
        if c > 0:
            last = w
        out[idx] = (w - last) * 7
    return pd.Series(out, index=weekly.index)


def load_assistments(path: str | Path, min_attempts_per_skill: int = 1) -> pd.DataFrame:
    """Return an attempts frame from the ASSISTments 2009-2010 skill-builder export."""
    df = pd.read_csv(path, encoding="latin-1", low_memory=False)
    df = df.dropna(subset=["skill_id"])
    df = df[df["original"] == 1] if "original" in df else df
    df = df.sort_values(["user_id", "order_id"])
    out = pd.DataFrame({
        "learner_id": "A" + df["user_id"].astype(str),
        "course_id": "school" + df.get("school_id", pd.Series(0, index=df.index)).astype(str),
        "skill_id": df["skill_id"].astype(str),
        "item_id": df["problem_id"].astype(str),
        "timestamp": pd.to_datetime(df["order_id"], unit="s", origin="2009-09-01"),  # order surrogate
        "correct": df["correct"].astype(int).astype(bool),
        "response_time_s": (pd.to_numeric(df["ms_first_response"], errors="coerce").abs() / 1000.0).clip(upper=3600),
        "hint_count": pd.to_numeric(df["hint_count"], errors="coerce").fillna(0).astype(int),
        "hint_before_attempt": (df.get("first_action", pd.Series(0, index=df.index)) == 1),
        "supervised": False,
    })
    out["attempt_number"] = out.groupby(["learner_id", "skill_id"]).cumcount() + 1
    item_p = out.groupby("item_id")["correct"].transform("mean").clip(0.02, 0.98)
    out["item_difficulty"] = -np.log(item_p / (1 - item_p))
    counts = out.groupby(["learner_id", "skill_id"])["item_id"].transform("size")
    return out[counts >= min_attempts_per_skill].reset_index(drop=True)
