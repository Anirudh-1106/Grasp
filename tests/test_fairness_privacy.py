import numpy as np
import pandas as pd
import pytest

from grasp.explain import contributions, reasons
from grasp.fairness import audit, group_metrics, targeting_audit
from grasp.features import WEEKLY_FEATURES
from grasp.models import DriftModel
from grasp.privacy import ConsentRegistry, Purpose, RetentionPolicy, pseudonymize


def test_group_metrics_detects_fnr_gap():
    rng = np.random.default_rng(0)
    n = 4000
    g = rng.choice(["a", "b"], n)
    y = (rng.random(n) < 0.3).astype(int)
    # Model is blind to positives in group b.
    p = np.where((g == "a") & (y == 1), 0.8, 0.2) + rng.normal(0, 0.05, n)
    tab = group_metrics(y, np.clip(p, 0, 1), g).set_index("group")
    assert tab.loc["b", "fnr"] > 0.9 and tab.loc["a", "fnr"] < 0.1
    rep = audit("toy", y, np.clip(p, 0, 1), {"g": g})
    assert not rep["passed"] and any("false-negative" in f for f in rep["findings"])


def test_audit_on_drift_model(sim):
    L = sim.learners
    m = DriftModel(model="lgbm", weeks=(4, 5, 6)).fit(L, sim.weekly)
    s = m.score(L, sim.weekly, 6).merge(L)
    rep = audit("drift", s.drift_outcome, s.p_drift, {c: s[c].to_numpy() for c in ["gender", "imd_band", "disability"]})
    assert set(rep["tables"]) == {"gender", "imd_band", "disability"}
    assert isinstance(rep["findings"], list)


def test_targeting_audit_recommends_floor():
    df = pd.DataFrame({"grp": ["a"] * 50 + ["b"] * 50, "drift_outcome": [1] * 100,
                       "selected": [True] * 40 + [False] * 10 + [True] * 5 + [False] * 45})
    t = targeting_audit(df, "grp").set_index("group")
    assert t.loc["b", "deprioritised"] and t.loc["b", "recommended_floor"] == 0.5
    assert not t.loc["a", "deprioritised"]


@pytest.mark.parametrize("kind", ["lgbm", "logistic"])
def test_explanations(sim, kind):
    L = sim.learners
    m = DriftModel(model=kind, weeks=(5, 6)).fit(L, sim.weekly)
    from grasp.features import weekly_snapshot
    X = weekly_snapshot(sim.weekly, 6)[WEEKLY_FEATURES].to_numpy(dtype=float)
    C = contributions(m.model, X[:20], X)
    assert C.shape == (20, len(WEEKLY_FEATURES))
    r = reasons(C[np.argmax(C.sum(1))], WEEKLY_FEATURES, X[0])
    assert r and all("raised priority" in x for x in r)


def test_pseudonymize():
    a = pseudonymize("student@college.edu", "k1")
    assert a == pseudonymize("student@college.edu", "k1")
    assert a != pseudonymize("student@college.edu", "k2")
    assert "student" not in a


def test_consent_registry():
    reg = ConsentRegistry()
    assert reg.allowed("L1", Purpose.TUTOR)
    reg.set("L1", Purpose.TUTOR, False)
    assert not reg.allowed("L1", Purpose.TUTOR)
    with pytest.raises(ValueError):
        reg.set("L1", Purpose.ESSENTIAL, False)
    reg.get("L2").is_minor = True
    assert not reg.allowed("L2", Purpose.RESEARCH)
    reg.set("L2", Purpose.RESEARCH, True)
    assert not reg.allowed("L2", Purpose.RESEARCH)        # minors: never research, even if ticked


def test_consent_defaults():
    """Research and federated training are opt-in; tutor and checks are on until switched off."""
    from grasp.privacy import consent_decision
    reg = ConsentRegistry()
    assert reg.allowed("L1", Purpose.TUTOR) and reg.allowed("L1", Purpose.CHECKS)
    assert not reg.allowed("L1", Purpose.RESEARCH) and not reg.allowed("L1", Purpose.FEDERATED)
    reg.set("L1", Purpose.FEDERATED, True)
    assert reg.allowed("L1", Purpose.FEDERATED)
    # The case that used to slip through: a minor with no recorded choice.
    assert consent_decision(Purpose.RESEARCH, None, is_minor=True) is False
    assert consent_decision(Purpose.RESEARCH, True, is_minor=False) is True


def test_retention_cutoffs():
    p = RetentionPolicy(raw_events_days=30)
    from datetime import datetime, timezone
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert p.cutoff("raw_events", now).day == 1 and p.cutoff("raw_events", now).month == 11
