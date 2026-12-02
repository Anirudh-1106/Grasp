import numpy as np
import pandas as pd
import pytest

from grasp.prove import (
    HOLDOUT, PilotPlan, assign, assign_frame, balance_table, diff_in_means, holm, lin_adjusted, mde_binary,
    pilot_report, preregistration, required_n_binary, subgroup_effects,
)


def test_assignment_stable_and_proportional():
    ids = [f"L{i}" for i in range(20000)]
    a = assign_frame(ids, "salt-1", 0.1)
    assert abs((a.arm == HOLDOUT).mean() - 0.1) < 0.01
    assert assign("L42", "salt-1") == assign("L42", "salt-1")
    other = assign_frame(ids, "salt-2", 0.1)
    assert (a.arm != other.arm).mean() > 0.1     # salt changes the draw
    with pytest.raises(ValueError):
        assign("x", "s", 1.5)


def test_balance_table():
    rng = np.random.default_rng(0)
    df = assign_frame([f"L{i}" for i in range(4000)], "s", 0.5)
    df["age"] = rng.normal(30, 5, len(df))
    df["gender"] = rng.choice(["F", "M"], len(df))
    tab = balance_table(df, ["age", "gender"])
    assert not tab["flag"].any()


def _trial(n=6000, effect=0.05, seed=0):
    rng = np.random.default_rng(seed)
    x = rng.normal(size=n)
    t = rng.random(n) < 0.5
    p = np.clip(0.6 + 0.1 * x + effect * t, 0, 1)
    return (rng.random(n) < p).astype(float), t, x


def test_diff_in_means_covers_truth():
    y, t, _ = _trial()
    e = diff_in_means(y, t)
    assert abs(e.estimate - 0.05) < 3 * e.se and e.p_value < 0.05


def test_lin_adjustment_reduces_se():
    y, t, x = _trial()
    assert lin_adjusted(y, t, x).se < diff_in_means(y, t).se


def test_null_effect_false_positive_rate():
    hits = sum(diff_in_means(*_trial(n=2000, effect=0.0, seed=s)[:2]).p_value < 0.05 for s in range(200))
    assert hits / 200 < 0.09


def test_power_calcs_consistent():
    mde = mde_binary(0.7, 3000, 0.1)
    assert 0.06 < mde < 0.09   # only 300 learners in a 10% holdout of 3000
    n = required_n_binary(0.7, mde, 0.1)
    assert abs(n - 3000) / 3000 < 0.02


def test_holm():
    assert holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])


def test_subgroup_harm_flag():
    rng = np.random.default_rng(1)
    n = 8000
    g = rng.choice(["a", "b"], n)
    t = rng.random(n) < 0.5
    p = 0.6 + np.where(g == "a", 0.08, -0.08) * t
    df = pd.DataFrame({"g": g, "treated": t, "y": (rng.random(n) < p).astype(float)})
    out = subgroup_effects(df, "y", "g").set_index("group")
    assert bool(out.loc["b", "made_worse"]) and not bool(out.loc["a", "made_worse"])


def test_prereg_and_report():
    plan = PilotPlan(expected_learners=2000)
    doc = preregistration(plan)
    assert "Minimum detectable effect" in doc and "Holm" in doc
    rng = np.random.default_rng(2)
    n = 6000
    df = pd.DataFrame({
        "treated": rng.random(n) < 0.9,
        "prior_gpa": rng.normal(3, 0.5, n),
        "early_activity": rng.normal(0, 1, n),
        "gender": rng.choice(["F", "M"], n),
    })
    df["completed"] = (rng.random(n) < 0.65 + 0.08 * df.treated + 0.05 * df.early_activity.clip(-1, 1)).astype(float)
    df["unassisted_score"] = np.clip(rng.normal(0.6 + 0.04 * df.treated + 0.1 * (df.prior_gpa - 3), 0.15), 0, 1)
    rep = pilot_report(df, plan, leak_rate=0.001)
    assert rep["criteria"]["significant_primary_lift"] and rep["criteria"]["no_subgroup_worse"]
    assert rep["success"]
