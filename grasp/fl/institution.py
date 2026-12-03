"""The institution side of a real federated deployment.

`institution_dataset` turns one institution's own database into the drift training set its
federated client trains on. It is the only place production data meets FL, so it enforces the
data rules there:

- only learners who granted `federated` consent are included (no record means no);
- minors are excluded unless the institution explicitly opts them in, which needs verifiable
  parental consent under DPDP s.9 (see docs/privacy/README.md);
- only learners with a recorded outcome contribute labels;
- features come from `events_to_weekly`, the same code the serving path uses.

Raw rows never leave this function's caller: the client sends model updates only, optionally
with DP-SGD noise and secure aggregation.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from grasp.db import events_frame
from grasp.db.models import Consent, Learner, Outcome
from grasp.features.weekly import WEEKLY_FEATURES, weekly_snapshot
from grasp.fl.simulate import ClientData
from grasp.pipeline import events_to_weekly
from grasp.privacy import Purpose


def federated_learner_ids(db: Session, include_minors: bool = False) -> set[str]:
    q = (select(Consent.learner_id).join(Learner, Learner.id == Consent.learner_id)
         .where(Consent.purpose == Purpose.FEDERATED.value, Consent.granted.is_(True)))
    if not include_minors:
        q = q.where(Learner.is_minor.is_(False))
    return set(db.execute(q).scalars())


def institution_dataset(db: Session, name: str, weeks=(3, 4, 5, 6), test_frac: float = 0.3, seed: int = 0,
                        include_minors: bool = False) -> ClientData:
    """Drift snapshots for consenting learners with a known outcome, split by learner into
    train and test (a learner's weekly snapshots never straddle the split)."""
    allowed = federated_learner_ids(db, include_minors)
    outcomes = {o.learner_id: o.completed for o in db.execute(select(Outcome)).scalars()
                if o.completed is not None and o.learner_id in allowed}
    empty = np.zeros((0, len(WEEKLY_FEATURES)), dtype=np.float32)
    if not outcomes:
        return ClientData(name, empty, np.zeros(0, np.float32), empty, np.zeros(0, np.float32))
    ev = events_frame(db)
    ev = ev[ev["learner_id"].isin(outcomes.keys())]
    weekly, _ = events_to_weekly(ev)
    snaps = pd.concat([weekly_snapshot(weekly, w) for w in weeks if w <= weekly["week"].max()], ignore_index=True)
    snaps = snaps[snaps["learner_id"].isin(outcomes.keys())]
    snaps["drift_outcome"] = snaps["learner_id"].map(lambda i: 0.0 if outcomes[i] else 1.0)
    rng = np.random.default_rng(seed)
    ids = snaps["learner_id"].unique()
    test_ids = set(rng.choice(ids, int(len(ids) * test_frac), replace=False))
    test = snaps["learner_id"].isin(test_ids).to_numpy()
    X = snaps[WEEKLY_FEATURES].to_numpy(dtype=np.float32)
    y = snaps["drift_outcome"].to_numpy(dtype=np.float32)
    return ClientData(name, X[~test], y[~test], X[test], y[test])


def local_standardizer(data: ClientData) -> tuple[np.ndarray, np.ndarray]:
    """Fallback feature scaling from local data only, for a client that joins without the
    secure-aggregated statistics round."""
    mu = data.X_train.mean(axis=0) if len(data.X_train) else np.zeros(data.X_train.shape[1], np.float32)
    sd = data.X_train.std(axis=0) if len(data.X_train) else np.ones(data.X_train.shape[1], np.float32)
    return mu.astype(np.float32), np.where(sd > 0, sd, 1.0).astype(np.float32)
