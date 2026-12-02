import numpy as np
import pandas as pd
import pytest
from scipy.special import expit

from grasp.data import simulate_pilot_outcome
from grasp.decide import (
    AtheyLogisticUplift, RiskTargeting, TLearner, ThompsonBandit, XLearner, allocate, auuc, evaluate_policy,
    policy_value,
)


@pytest.fixture(scope="module")
def pilot(sim):
    rng = np.random.default_rng(0)
    L = pd.concat([sim.learners] * 6, ignore_index=True)   # enlarge for stable effect estimates
    t = (rng.random(len(L)) < 0.5).astype(int)
    y = simulate_pilot_outcome(L, t, seed=1)
    # Baseline risk prediction with noise, as a real drift model would give.
    p_base = expit(np.log(L.true_p0 / (1 - L.true_p0)) + rng.normal(0, 0.3, len(L)))
    X = L[["ability"]].to_numpy()
    return L, X, t, y, p_base.to_numpy()


def test_prior_prefers_intermediate_risk():
    m = AtheyLogisticUplift.prior()
    u = m.predict_uplift(None, np.array([0.05, 0.5, 0.95]))
    assert u[1] > u[0] and u[1] > u[2]


def test_athey_fit_recovers_inverted_u(pilot):
    L, X, t, y, p = pilot
    m = AtheyLogisticUplift().fit(X, t, y, p)
    u = m.predict_uplift(X, np.array([0.1, 0.5, 0.97]))
    assert u[1] > u[0] and u[1] > u[2]


@pytest.mark.parametrize("cls", [AtheyLogisticUplift, TLearner, XLearner])
def test_uplift_beats_risk_targeting(pilot, cls):
    L, X, t, y, p = pilot
    half = len(L) // 2
    model = cls().fit(X[:half], t[:half], y[:half], p[:half])
    score = model.predict_uplift(X[half:], p[half:])
    risk = RiskTargeting().predict_uplift(X[half:], p[half:])
    true_u = L.true_uplift.to_numpy()[half:]
    assert policy_value(true_u, score, 0.2) > policy_value(true_u, risk, 0.2)
    assert np.corrcoef(score, true_u)[0, 1] > 0.3


def test_auuc_orders_models(pilot):
    L, X, t, y, p = pilot
    good = auuc(L.true_uplift.to_numpy(), t, y)
    rand = auuc(np.random.default_rng(1).random(len(t)), t, y)
    assert good > rand


def test_allocate_respects_capacity_and_floors():
    df = pd.DataFrame({"uplift": [0.3, 0.25, 0.2, 0.1, 0.05, -0.1], "grp": ["a", "a", "a", "a", "b", "b"]})
    out = allocate(df, capacity=3, group_col="grp", group_floors={"b": 0.34})
    assert out["selected"].sum() == 3
    assert out.loc[4, "selected"] and "floor" in out.loc[4, "reason"]
    assert not out.loc[5, "selected"]   # negative uplift is never selected, even under a floor
    plain = allocate(df, capacity=10)
    assert plain["selected"].sum() == 5


def test_bandit_learns_and_logs_propensities():
    rng = np.random.default_rng(0)
    arms = ["call", "message", "study_plan"]
    b = ThompsonBandit(arms, n_features=1, floor=0.1, seed=0)
    logs = []
    for _ in range(1500):
        x = rng.normal(size=1)
        d = b.choose(x)
        assert 0.1 / 3 - 1e-9 <= d.propensity <= 1
        true = {"call": 0.6 + 0.2 * x[0], "message": 0.4, "study_plan": 0.3 - 0.2 * x[0]}[d.arm]
        r = float(rng.random() < np.clip(true, 0, 1))
        b.update(x, d.arm, r)
        logs.append((x[0], arms.index(d.arm), d.propensity, r))
    est = b.expected_rewards([1.0])
    assert max(est, key=est.get) == "call"
    X = np.array([[l[0]] for l in logs])
    a = np.array([l[1] for l in logs])
    p = np.array([l[2] for l in logs])
    r = np.array([l[3] for l in logs])
    always_call = lambda X: np.tile([1.0, 0.0, 0.0], (len(X), 1))
    always_plan = lambda X: np.tile([0.0, 0.0, 1.0], (len(X), 1))
    v_call = evaluate_policy(X, a, p, r, always_call, 3, n_boot=50)
    v_plan = evaluate_policy(X, a, p, r, always_plan, 3, n_boot=50)
    assert abs(v_call["dr"] - 0.6) < 0.08
    assert v_call["dr"] > v_plan["dr"]


def test_bandit_state_roundtrip():
    b = ThompsonBandit(["a", "b"], 2, seed=1)
    b.update([1, 2], "a", 1.0)
    b2 = ThompsonBandit(["a", "b"], 2, seed=1)
    b2.load_state(b.state())
    assert b2.expected_rewards([1, 2]) == b.expected_rewards([1, 2])
