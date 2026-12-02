import pytest
from sklearn.metrics import roc_auc_score

from grasp.models import DriftModel, HollowDetector, StruggleDetector, learner_states, skill_states
from grasp.models.kt import BKT, DKT, SimpleKT


@pytest.mark.parametrize("kind", ["logistic", "lgbm", "gru"])
def test_struggle_detector_beats_chance(split, kind):
    train, test, _ = split
    det = StruggleDetector(k=5, model=kind).fit(train)
    rep = det.evaluate(test)
    assert rep["roc_auc"] > 0.6
    live = det.score_current(test)
    assert live["p_struggle"].between(0, 1).all()


@pytest.mark.parametrize("mode", ["rule", "anomaly", "supervised"])
def test_hollow_detector(split, sim, mode):
    train, test, _ = split
    det = HollowDetector(mode=mode).fit(train, sim.checks)
    rep = det.evaluate(test, sim.checks)
    assert rep["roc_auc"] > 0.75
    scored = det.score(test)
    assert {"schedule_check", "reasons"} <= set(scored.columns)
    # Checks only go to learners whose practice looks mastered.
    assert (scored.loc[scored.schedule_check, "practice_correct"] >= 0.7).all()


@pytest.mark.parametrize("kind", ["logistic", "lgbm", "gru"])
def test_drift_model(sim, split, kind):
    _, _, train_ids = split
    L = sim.learners
    tr, te = L[L.learner_id.isin(train_ids)], L[~L.learner_id.isin(train_ids)]
    m = DriftModel(model=kind, weeks=(3, 4, 5, 6)).fit(tr, sim.weekly[sim.weekly.learner_id.isin(train_ids)])
    assert m.evaluate(te, sim.weekly, 6)["roc_auc"] > 0.6
    lt = m.lead_time(te, sim.weekly, threshold=0.4, weeks=range(3, 9))
    assert lt["caught"] <= lt["drifted"]


@pytest.mark.parametrize("cls,kw", [(BKT, {}), (DKT, {"epochs": 4}), (SimpleKT, {"epochs": 4})])
def test_knowledge_tracing(split, cls, kw):
    train, test, _ = split
    model = cls(**kw).fit(train)
    p = model.predict_proba(test)
    m = p.notna()
    assert m.mean() > 0.95
    assert roc_auc_score(test.correct[m], p[m]) > 0.6
    mast = model.mastery(test[test.learner_id == test.learner_id.iloc[0]])
    assert mast["p_mastery"].between(0, 1).all()


def test_bkt_recovers_parameters():
    import numpy as np
    import pandas as pd
    rng = np.random.default_rng(0)
    rows = []
    L0, T, G, S = 0.2, 0.25, 0.15, 0.08
    for i in range(600):
        known = rng.random() < L0
        for n in range(12):
            c = rng.random() < ((1 - S) if known else G)
            rows.append(("L%d" % i, "S", n, c))
            if not known and rng.random() < T:
                known = True
    df = pd.DataFrame(rows, columns=["learner_id", "skill_id", "timestamp", "correct"])
    p = BKT().fit(df).params["S"]
    assert abs(p.T - T) < 0.07 and abs(p.G - G) < 0.07 and abs(p.S - S) < 0.05 and abs(p.L0 - L0) < 0.1


def test_states_pipeline(sim, split):
    train, test, train_ids = split
    det = StruggleDetector(k=5).fit(train)
    hol = HollowDetector().fit(train)
    L = sim.learners
    drift = DriftModel(model="logistic", weeks=(4, 5, 6)).fit(L[L.learner_id.isin(train_ids)], sim.weekly)
    sk = skill_states(test, det.score_current(test), hol.score(test), BKT().fit(train).mastery(test))
    ls = learner_states(sk, drift.score(L[~L.learner_id.isin(train_ids)], sim.weekly, 6))
    assert set(ls["primary_state"]) <= {"drifting", "unproductive_struggle", "hollow_mastery", "productive_struggle", "on_track"}
    # Productive struggle never triggers an intervention.
    assert (sk.loc[sk.state == "productive_struggle", "action"] == "none").all()
    hollow_share = ls.merge(L[["learner_id", "archetype"]]).groupby("archetype")["primary_state"].apply(lambda s: (s == "hollow_mastery").mean())
    assert hollow_share["hollow"] > hollow_share["productive"]
