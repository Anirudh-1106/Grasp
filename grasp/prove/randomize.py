"""Permanent randomised holdout.

Assignment is a pure function of (salt, learner id): stable across services and restarts,
reproducible by an auditor, and impossible to game by re-enrolling under the same id. Holdout
learners still receive every service the institution already provides; the holdout only
withholds Grasp's *additional* interventions.
"""

from __future__ import annotations

import hashlib

import numpy as np
import pandas as pd

HOLDOUT = "holdout"
TREATED = "treated"


def _unit(salt: str, learner_id: str) -> float:
    h = hashlib.sha256(f"{salt}:{learner_id}".encode()).digest()
    return int.from_bytes(h[:8], "big") / 2 ** 64


def assign(learner_id: str, salt: str, holdout_fraction: float = 0.10) -> str:
    if not 0 < holdout_fraction < 1:
        raise ValueError("holdout_fraction must be in (0, 1)")
    return HOLDOUT if _unit(salt, learner_id) < holdout_fraction else TREATED


def assign_frame(learner_ids, salt: str, holdout_fraction: float = 0.10) -> pd.DataFrame:
    ids = list(learner_ids)
    return pd.DataFrame({"learner_id": ids, "arm": [assign(i, salt, holdout_fraction) for i in ids]})


def balance_table(df: pd.DataFrame, covariates: list[str], arm_col: str = "arm") -> pd.DataFrame:
    """Standardised mean differences (treated - holdout). |SMD| > 0.1 deserves a look."""
    rows = []
    t = df[df[arm_col] == TREATED]
    c = df[df[arm_col] == HOLDOUT]
    for cov in covariates:
        if not pd.api.types.is_numeric_dtype(df[cov]) or isinstance(df[cov].dtype, pd.CategoricalDtype):
            for level in sorted(df[cov].dropna().unique()):
                a, b = (t[cov] == level).astype(float), (c[cov] == level).astype(float)
                rows.append(_smd(f"{cov}={level}", a, b))
        else:
            rows.append(_smd(cov, t[cov].astype(float), c[cov].astype(float)))
    return pd.DataFrame(rows)


def _smd(name, a, b):
    pooled = np.sqrt((a.var(ddof=1) + b.var(ddof=1)) / 2)
    smd = (a.mean() - b.mean()) / pooled if pooled > 0 else 0.0
    return {"covariate": name, "treated_mean": round(a.mean(), 4), "holdout_mean": round(b.mean(), 4),
            "smd": round(float(smd), 4), "flag": abs(smd) > 0.1}
