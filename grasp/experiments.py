"""Offline evaluation suite (the "Evaluation plan" of the proposal).

Splits are temporal: models are trained on one presentation (cohort) of a course and tested on
the next. On synthetic data, two cohorts are generated with different seeds; on OULAD the
loader's presentations are used. Every deep model is reported next to its simple baseline.

Results on synthetic data validate the *pipeline*, not the science: the simulator's effects are
assumptions. Published numbers must come from OULAD/ASSISTments and the pilot.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from grasp.data import SimConfig, SyntheticData, generate, simulate_pilot_outcome
from grasp.decide import AtheyLogisticUplift, RiskTargeting, TLearner, XLearner, allocate, auuc, policy_value
from grasp.fairness import audit, targeting_audit
from grasp.fl import FLConfig, benchmark as fl_benchmark, build_clients
from grasp.models import DriftModel, HollowDetector, attempts_to_detection
from grasp.models.common import calibration_table
from grasp.models.kt import BKT, DKT, SimpleKT
from grasp.models.labels import LABEL_VARIANTS, wheel_spin_labels


def cohorts(cfg: SimConfig | None = None) -> tuple[SyntheticData, SyntheticData]:
    cfg = cfg or SimConfig()
    a = generate(cfg)
    b = generate(replace(cfg, seed=cfg.seed + 1000))
    for d, tag in ((a, "A"), (b, "B")):
        for frame in (d.learners, d.attempts, d.checks, d.weekly):
            frame["learner_id"] = tag + frame["learner_id"]
        d.learners["presentation"] = tag
    return a, b


def bench_kt(train: SyntheticData, test: SyntheticData, epochs: int = 10) -> pd.DataFrame:
    rows = []
    for model in (BKT(), DKT(epochs=epochs), SimpleKT(epochs=epochs)):
        model.fit(train.attempts)
        p = model.predict_proba(test.attempts)
        m = p.notna()
        y = test.attempts["correct"][m]
        rows.append({"model": model.name, "auc": round(roc_auc_score(y, p[m]), 4),
                     "accuracy": round(float(((p[m] > 0.5) == y).mean()), 4)})
    return pd.DataFrame(rows)


def bench_struggle(train, test, ks=(3, 4, 5, 6, 7)) -> pd.DataFrame:
    return attempts_to_detection(train.attempts, test.attempts, ks=ks)


def bench_label_sensitivity(data: SyntheticData) -> pd.DataFrame:
    """How much do the wheel-spinning prevalence and censoring change across definitions?"""
    rows = []
    for name, rule in LABEL_VARIANTS.items():
        lab = wheel_spin_labels(data.attempts, rule)
        rows.append({"label": name, "run": rule.run, "window": rule.window,
                     "wheel_spin_rate": round(float(lab["wheel_spin"].mean()), 4),
                     "censored_share": round(float(lab["wheel_spin"].isna().mean()), 4)})
    base = wheel_spin_labels(data.attempts, LABEL_VARIANTS["beck_gong"]).set_index(["learner_id", "skill_id"])["wheel_spin"]
    for r in rows:
        other = wheel_spin_labels(data.attempts, LABEL_VARIANTS[r["label"]]).set_index(["learner_id", "skill_id"])["wheel_spin"]
        both = base.notna() & other.notna()
        r["agreement_with_beck_gong"] = round(float((base[both] == other[both]).mean()), 4)
    return pd.DataFrame(rows)


def bench_hollow(train, test) -> pd.DataFrame:
    rows = []
    for mode in ("rule", "anomaly", "supervised"):
        det = HollowDetector(mode=mode).fit(train.attempts, train.checks)
        rows.append({"mode": mode, **det.evaluate(test.attempts, test.checks)})
    return pd.DataFrame(rows)


def bench_drift(train, test, eval_week: int = 6) -> tuple[pd.DataFrame, dict]:
    rows, models = [], {}
    for kind in ("logistic", "lgbm", "gru"):
        m = DriftModel(model=kind).fit(train.learners, train.weekly)
        models[kind] = m
        rep = m.evaluate(test.learners, test.weekly, eval_week)
        lt = m.lead_time(test.learners, test.weekly, threshold=0.5)
        rows.append({**rep, "median_lead_weeks": lt["median_lead_weeks"], "recall_at_0.5": lt["recall"]})
    best = max(rows, key=lambda r: r["pr_auc"])["model"]
    s = models[best].score(test.learners, test.weekly, eval_week).merge(test.learners)
    return pd.DataFrame(rows), {"best": best, "calibration": calibration_table(s["drift_outcome"], s["p_drift"])}


def bench_uplift(train, test, budget: float = 0.2, seed: int = 0) -> pd.DataFrame:
    """Simulated pilot on the test cohort: half randomised for fitting, half for evaluation.

    Run twice: with baseline risk from the trained drift model, and with a well-calibrated
    noisy-oracle risk. This separates the targeting method from the quality of the risk model
    it sits on, since uplift-by-baseline-risk can only be as good as that baseline.
    """
    drift = DriftModel(model="lgbm").fit(train.learners, train.weekly)
    L0 = test.learners.merge(drift.score(test.learners, test.weekly, 6)[["learner_id", "p_drift"]])
    L0 = pd.concat([L0] * 4, ignore_index=True)        # enlarge for stable estimates
    rng = np.random.default_rng(seed)
    t = (rng.random(len(L0)) < 0.5).astype(int)
    y = simulate_pilot_outcome(L0, t, seed=seed + 1)
    true_u = L0["true_uplift"].to_numpy()
    p0 = np.clip(L0["true_p0"].to_numpy(), 1e-3, 1 - 1e-3)
    baselines = {
        "drift_model": np.clip(L0["p_drift"].to_numpy(), 1e-3, 1 - 1e-3),
        "noisy_oracle": 1 / (1 + np.exp(-(np.log(p0 / (1 - p0)) + rng.normal(0, 0.3, len(L0))))),
    }
    X = np.zeros((len(L0), 1))             # no oracle features: models see baseline risk only
    fit, ev = np.arange(len(L0)) < len(L0) // 2, np.arange(len(L0)) >= len(L0) // 2
    rows = []
    for base_name, p in baselines.items():
        base_auc = roc_auc_score(y[t == 0], p[t == 0])
        for name, model in [("risk", RiskTargeting()), ("athey_prior", AtheyLogisticUplift.prior()),
                            ("athey_fitted", AtheyLogisticUplift()), ("t_learner", TLearner()), ("x_learner", XLearner())]:
            if name not in ("risk", "athey_prior"):
                model.fit(X[fit], t[fit], y[fit], p[fit])
            sc = model.predict_uplift(X[ev], p[ev])
            rows.append({"baseline": base_name, "baseline_auc": round(base_auc, 3), "policy": name,
                         "auuc": round(auuc(sc, t[ev], y[ev]), 5),
                         f"true_uplift_captured_at_{budget:.0%}": round(policy_value(true_u[ev], sc, budget), 5)})
    return pd.DataFrame(rows)


def bench_fairness(train, test) -> dict:
    drift = DriftModel(model="lgbm").fit(train.learners, train.weekly)
    s = drift.score(test.learners, test.weekly, 6).merge(test.learners)
    rep = audit("drift_lgbm", s["drift_outcome"], s["p_drift"],
                {g: s[g].to_numpy() for g in ["gender", "age_band", "imd_band", "disability", "language"]})
    s["uplift"] = AtheyLogisticUplift.prior().predict_uplift(None, s["p_drift"].to_numpy())
    plan = allocate(s, capacity=int(len(s) * 0.15), score_col="uplift")
    tgt = targeting_audit(plan, "imd_band")
    return {"model_audit": rep, "targeting_audit_imd_band": tgt.to_dict(orient="records")}


def bench_fl(train, test, epsilons=(None, 8.0, 4.0, 1.0), rounds: int = 20) -> pd.DataFrame:
    learners = pd.concat([train.learners, test.learners])
    weekly = pd.concat([train.weekly, test.weekly])
    clients = build_clients(learners, weekly)
    return fl_benchmark(clients, FLConfig(rounds=rounds), epsilons=epsilons)


SUITES = ("kt", "struggle", "labels", "hollow", "drift", "uplift", "fairness", "fl")


def run(suites=SUITES, out_dir: str | Path = "runs/latest", cfg: SimConfig | None = None, quick: bool = False) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    cfg = cfg or SimConfig(n_learners=600 if quick else 1500)
    train, test = cohorts(cfg)
    results: dict = {"data": "synthetic", "n_learners_per_cohort": cfg.n_learners,
                     "note": "Synthetic results validate the pipeline only; report OULAD/ASSISTments/pilot numbers."}
    if "kt" in suites:
        results["kt"] = bench_kt(train, test, epochs=4 if quick else 10).to_dict(orient="records")
    if "struggle" in suites:
        results["struggle"] = bench_struggle(train, test, ks=(3, 5, 7) if quick else (3, 4, 5, 6, 7)).to_dict(orient="records")
    if "labels" in suites:
        results["labels"] = bench_label_sensitivity(test).to_dict(orient="records")
    if "hollow" in suites:
        results["hollow"] = bench_hollow(train, test).to_dict(orient="records")
    if "drift" in suites:
        table, extra = bench_drift(train, test)
        results["drift"] = table.to_dict(orient="records")
        results["drift_calibration"] = extra
    if "uplift" in suites:
        results["uplift"] = bench_uplift(train, test).to_dict(orient="records")
    if "fairness" in suites:
        results["fairness"] = bench_fairness(train, test)
    if "fl" in suites:
        results["fl"] = bench_fl(train, test, epsilons=(None, 4.0) if quick else (None, 8.0, 4.0, 1.0),
                                 rounds=20).to_dict(orient="records")
    (out / "results.json").write_text(json.dumps(results, indent=2, default=_json_default), encoding="utf-8")
    (out / "REPORT.md").write_text(to_markdown(results), encoding="utf-8")
    return results


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if np.isnan(o) else float(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    return str(o)


def to_markdown(results: dict) -> str:
    lines = ["# Grasp offline evaluation", "", f"> {results['note']}", ""]
    for key in ("kt", "struggle", "labels", "hollow", "drift", "uplift", "fl"):
        if key in results:
            lines += [f"## {key}", "", pd.DataFrame(results[key]).to_markdown(index=False), ""]
    if "fairness" in results:
        f = results["fairness"]
        lines += ["## fairness", "", "Findings:", *[f"- {x}" for x in f["model_audit"]["findings"] or ["none"]], "",
                  pd.DataFrame(f["targeting_audit_imd_band"]).to_markdown(index=False), ""]
    return "\n".join(lines)


__all__ = ["run", "cohorts", "SUITES", "bench_kt", "bench_struggle", "bench_hollow", "bench_drift", "bench_uplift",
           "bench_fairness", "bench_fl", "bench_label_sensitivity"]


# --------------------------------------------------------------------------- public datasets

REAL_NOTE = ("Public datasets. OULAD: drift, fairness and federated learning, temporal split (train on "
             "earlier presentations, test on the latest). ASSISTments 2009-10: knowledge tracing and "
             "unproductive-struggle detection, split by learner. Hollow mastery and uplift need check "
             "outcomes and randomised outreach, which no public dataset has; the pilot supplies them.")


def _still_enrolled(learners: pd.DataFrame, week: int) -> pd.DataFrame:
    """Drop learners who had already left the module by the end of `week`: their outcome is known
    at prediction time, and keeping them would inflate every drift metric."""
    left = learners["unregistered_day"] if "unregistered_day" in learners else pd.Series(np.nan, index=learners.index)
    return learners[left.isna() | (left > week * 7)]


def bench_oulad(learners: pd.DataFrame, weekly: pd.DataFrame, eval_week: int = 6, quick: bool = False) -> dict:
    from grasp.models.common import binary_report
    from grasp.models.heuristics import HeuristicDrift

    test_pres = sorted(learners["presentation"].unique())[-1]
    train_l = _still_enrolled(learners[learners["presentation"] != test_pres], 3)
    test_l = _still_enrolled(learners[learners["presentation"] == test_pres], eval_week)
    train_w = weekly[weekly["learner_id"].isin(train_l["learner_id"])]
    test_w = weekly[weekly["learner_id"].isin(test_l["learner_id"])]
    out: dict = {"split": {"test_presentation": test_pres, "train_learners": len(train_l), "test_learners": len(test_l),
                           "test_prevalence": round(float(test_l["drift_outcome"].mean()), 4), "eval_week": eval_week}}

    rows, models = [], {}
    hs = HeuristicDrift().score(test_l, test_w, eval_week).merge(test_l[["learner_id", "drift_outcome"]])
    rows.append({"model": "heuristic (no training)", "week": eval_week, **binary_report(hs["drift_outcome"], hs["p_drift"])})
    for kind in ("logistic", "lgbm") if quick else ("logistic", "lgbm", "gru"):
        m = DriftModel(model=kind).fit(train_l, train_w)
        models[kind] = m
        lt = m.lead_time(test_l, test_w, threshold=0.5, weeks=range(eval_week, 21))
        rows.append({**m.evaluate(test_l, test_w, eval_week), "median_lead_weeks": lt["median_lead_weeks"],
                     "recall_at_0.5": lt["recall"]})
    out["drift"] = rows

    by_week = []
    for w in (4, 6, 8, 12):
        tl = _still_enrolled(test_l, w)
        tw = test_w[test_w["learner_id"].isin(tl["learner_id"])]
        by_week.append({"week": w, "n": len(tl), "prevalence": round(float(tl["drift_outcome"].mean()), 4),
                        **{k: v for k, v in models["lgbm"].evaluate(tl, tw, w).items() if k in ("roc_auc", "pr_auc")}})
    out["drift_by_week"] = by_week

    s = models["lgbm"].score(test_l, test_w, eval_week).merge(test_l)
    rep = audit("drift_lgbm", s["drift_outcome"], s["p_drift"],
                {g: s[g].astype(str).to_numpy() for g in ["gender", "age_band", "imd_band", "disability"]})
    s["uplift"] = AtheyLogisticUplift.prior().predict_uplift(None, s["p_drift"].to_numpy())
    plan = allocate(s, capacity=int(len(s) * 0.15), score_col="uplift")
    out["fairness"] = {"model_audit": rep,
                       "targeting_audit_imd_band": targeting_audit(plan, "imd_band").to_dict(orient="records")}

    fl_learners = _still_enrolled(learners, 3)
    clients = build_clients(fl_learners, weekly[weekly["learner_id"].isin(fl_learners["learner_id"])])
    out["fl_clients"] = [{"module": c.name, "train": len(c.X_train), "test": len(c.X_test)} for c in clients]
    out["fl"] = fl_benchmark(clients, FLConfig(rounds=10 if quick else 20),
                             epsilons=(None, 4.0) if quick else (None, 8.0, 4.0, 1.0)).to_dict(orient="records")
    return out


def bench_assistments(attempts: pd.DataFrame, quick: bool = False, seed: int = 0) -> dict:
    from types import SimpleNamespace

    ids = attempts["learner_id"].unique()
    rng = np.random.default_rng(seed)
    test_ids = set(rng.choice(ids, int(len(ids) * 0.2), replace=False))
    is_test = attempts["learner_id"].isin(test_ids)
    train, test = SimpleNamespace(attempts=attempts[~is_test]), SimpleNamespace(attempts=attempts[is_test])
    return {
        "split": {"learners": int(len(ids)), "test_learners": len(test_ids), "attempts": int(len(attempts)),
                  "skills": int(attempts["skill_id"].nunique())},
        "kt": bench_kt(train, test, epochs=3 if quick else 8).to_dict(orient="records"),
        "struggle": bench_struggle(train, test, ks=(3, 5, 7) if quick else (3, 4, 5, 6, 7)).to_dict(orient="records"),
        "labels": bench_label_sensitivity(test).to_dict(orient="records"),
    }


def run_real(oulad: str | Path | None = None, assistments: str | Path | None = None,
             out_dir: str | Path = "runs/real", quick: bool = False) -> dict:
    from grasp.data import load_assistments, load_oulad

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    results: dict = {"data": "public", "note": REAL_NOTE}
    if oulad:
        learners, weekly = load_oulad(oulad)
        results["oulad"] = bench_oulad(learners, weekly, quick=quick)
    if assistments:
        results["assistments"] = bench_assistments(load_assistments(assistments), quick=quick)
    (out / "results.json").write_text(json.dumps(results, indent=2, default=_json_default), encoding="utf-8")
    (out / "REPORT.md").write_text(real_to_markdown(results), encoding="utf-8")
    return results


def real_to_markdown(results: dict) -> str:
    lines = ["# Grasp evaluation on public data", "", f"> {results['note']}", ""]
    for ds in ("oulad", "assistments"):
        if ds not in results:
            continue
        r = results[ds]
        lines += [f"# {ds.upper()}", "", "Split: " + ", ".join(f"{k}={v}" for k, v in r["split"].items()), ""]
        for key in ("drift", "drift_by_week", "fl_clients", "fl", "kt", "struggle", "labels"):
            if key in r:
                lines += [f"## {key}", "", pd.DataFrame(r[key]).to_markdown(index=False), ""]
        if "fairness" in r:
            f = r["fairness"]
            lines += ["## fairness", "", "Findings:", *[f"- {x}" for x in f["model_audit"]["findings"] or ["none"]], "",
                      pd.DataFrame(f["targeting_audit_imd_band"]).to_markdown(index=False), ""]
    return "\n".join(lines)
