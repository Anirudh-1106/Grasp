"""The production FL data path admits only consenting adults with outcomes."""

from datetime import datetime, timedelta, timezone

import numpy as np

from grasp.db import session_factory
from grasp.db.models import Consent, EventRow, Learner, Outcome
from grasp.fl.institution import federated_learner_ids, institution_dataset, local_standardizer


def _db(tmp_path):
    S = session_factory(f"sqlite:///{tmp_path / 'fl.db'}")
    t0 = datetime(2026, 1, 5, tzinfo=timezone.utc)
    rng = np.random.default_rng(0)
    with S() as db:
        for i in range(60):
            lid = f"L{i}"
            db.add(Learner(id=lid, course_id="C", arm="treated", is_minor=(i % 10 == 0)))
            if i % 3 != 0:                                   # a third never consented
                db.add(Consent(learner_id=lid, purpose="federated", granted=(i % 7 != 0)))
            db.add(Outcome(learner_id=lid, completed=bool(rng.random() < 0.7)))
            for d in range(0, 42, 2):
                db.add(EventRow(learner_id=lid, course_id="C", type="attempt", timestamp=t0 + timedelta(days=d),
                                session_id=f"{lid}-{d}", correct=True))
        db.commit()
    return S


def test_only_consenting_adults(tmp_path):
    S = _db(tmp_path)
    with S() as db:
        ids = federated_learner_ids(db)
        expected = {f"L{i}" for i in range(60) if i % 3 != 0 and i % 7 != 0 and i % 10 != 0}
        assert ids == expected
        assert federated_learner_ids(db, include_minors=True) > ids


def test_dataset_shapes_and_no_leakage(tmp_path):
    S = _db(tmp_path)
    with S() as db:
        d = institution_dataset(db, "inst-a")
    n_learners = len({f"L{i}" for i in range(60) if i % 3 != 0 and i % 7 != 0 and i % 10 != 0})
    assert len(d.X_train) + len(d.X_test) == n_learners * 4        # four weekly snapshots each
    assert np.isfinite(d.X_train).all() and set(np.unique(d.y_train)) <= {0.0, 1.0}
    mu, sd = local_standardizer(d)
    assert (sd > 0).all() and mu.shape == (d.X_train.shape[1],)


def test_empty_when_nobody_consented(tmp_path):
    S = session_factory(f"sqlite:///{tmp_path / 'e.db'}")
    with S() as db:
        d = institution_dataset(db, "inst-b")
    assert len(d.X_train) == 0 and len(d.X_test) == 0
