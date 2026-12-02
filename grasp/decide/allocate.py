"""Allocate scarce help (tutor sessions, mentor calls) under a capacity budget.

Greedy by expected uplift, with two guardrails:
* learners with non-positive expected uplift are never chosen (help that does not help is waste,
  and can harm);
* optional per-group floors reserve a minimum share of capacity for a group the fairness audit
  showed was being systematically deprioritised.
"""

from __future__ import annotations

import pandas as pd


def allocate(candidates: pd.DataFrame, capacity: int, score_col: str = "uplift",
             group_col: str | None = None, group_floors: dict[str, float] | None = None,
             min_uplift: float = 0.0) -> pd.DataFrame:
    """Return the candidates with `selected` (bool) and `reason` columns.

    group_floors maps group value -> minimum share of `capacity` (e.g. {"Y": 0.1}).
    """
    df = candidates.copy()
    df["selected"] = False
    df["reason"] = ""
    eligible = df[score_col] > min_uplift
    df.loc[~eligible, "reason"] = "expected uplift not positive"
    remaining = capacity
    if group_col and group_floors:
        for grp, share in group_floors.items():
            quota = int(round(share * capacity))
            pool = df[eligible & (df[group_col] == grp) & ~df["selected"]].nlargest(quota, score_col)
            take = pool.index[:remaining]
            df.loc[take, "selected"] = True
            df.loc[take, "reason"] = f"group floor ({group_col}={grp})"
            remaining -= len(take)
    if remaining > 0:
        pool = df[eligible & ~df["selected"]].nlargest(remaining, score_col)
        df.loc[pool.index, "selected"] = True
        df.loc[pool.index, "reason"] = "top expected uplift"
    df.loc[eligible & ~df["selected"], "reason"] = "below capacity cut-off"
    return df
