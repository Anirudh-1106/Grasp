import warnings

import pytest

from grasp.data import SimConfig, generate

warnings.filterwarnings("ignore")


@pytest.fixture(scope="session")
def sim():
    return generate(SimConfig(n_learners=300, n_skills=6, n_weeks=12, seed=3))


@pytest.fixture(scope="session")
def split(sim):
    ids = sorted(sim.learners["learner_id"])
    train_ids = set(ids[: int(len(ids) * 0.7)])
    a = sim.attempts
    return a[a["learner_id"].isin(train_ids)], a[~a["learner_id"].isin(train_ids)], train_ids
