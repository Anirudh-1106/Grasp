"""Command-line entry point.

    grasp simulate --out data/synthetic           write a synthetic dataset as CSV
    grasp train [--oulad DIR] [--assistments CSV] train models into the registry
    grasp benchmark [--quick] [--suite kt ...]    offline evaluation suite -> runs/<name>/REPORT.md
    grasp tutor-eval [--provider anthropic]       guardrail answer-leak evaluation
    grasp prereg --learners 1500 --baseline 0.7   print the pre-registration document
    grasp demo                                    seed a local DB with synthetic events and run the loop
    grasp serve [--stage detect] [--port 8000]    run the API
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import timedelta
from pathlib import Path


def cmd_simulate(a):
    from grasp.data import SimConfig, generate
    d = generate(SimConfig(n_learners=a.learners, n_institutions=a.institutions, seed=a.seed))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for name in ("learners", "attempts", "checks", "weekly", "skills"):
        getattr(d, name).to_csv(out / f"{name}.csv", index=False)
    print(f"wrote {out}/(learners|attempts|checks|weekly|skills).csv")


def cmd_train(a):
    from grasp.data import SimConfig, generate
    from grasp.decide import AtheyLogisticUplift
    from grasp.models import DriftModel, HollowDetector, StruggleDetector
    from grasp.models.kt import BKT
    from grasp.registry import ModelRegistry

    reg = ModelRegistry(a.model_dir)
    synth = generate(SimConfig(n_learners=a.learners, seed=a.seed))
    attempts, checks = synth.attempts, synth.checks
    learners = synth.learners
    # Train drift on weekly activity rebuilt from events by the same function the services use,
    # so there is no train/serve skew in how activity is counted.
    from grasp.data.events import events_frame_of, to_events
    from grasp.pipeline import events_to_weekly
    weekly, _ = events_to_weekly(events_frame_of(to_events(synth)))
    source = "synthetic"
    if a.assistments:
        from grasp.data import load_assistments
        attempts, checks, source = load_assistments(a.assistments), None, "assistments"
    if a.oulad:
        from grasp.data import load_oulad
        learners, weekly = load_oulad(a.oulad)
        source += "+oulad"
    # Fit on 80% of learners; the metrics stored with each model come from the other 20%.
    import numpy as np
    rng = np.random.default_rng(a.seed)

    def split(ids):
        ids = np.array(sorted(set(ids)))
        test = set(rng.choice(ids, max(1, len(ids) // 5), replace=False))
        return lambda df: df[~df["learner_id"].isin(test)], lambda df: df[df["learner_id"].isin(test)]

    tr, te = split(attempts["learner_id"])
    struggle = StruggleDetector(k=a.k, model="lgbm").fit(tr(attempts))
    reg.save("struggle", struggle, struggle.evaluate(te(attempts)), {"k": a.k, "data": source})
    hollow = HollowDetector(mode="supervised" if checks is not None else "rule").fit(tr(attempts), checks)
    reg.save("hollow", hollow, hollow.evaluate(te(attempts), checks) if checks is not None else {},
             {"mode": hollow.mode, "data": source})
    kt = BKT().fit(tr(attempts))
    reg.save("kt", kt, params={"skills": len(kt.params), "data": source})
    trl, tel = split(learners["learner_id"])
    drift = DriftModel(model="lgbm").fit(trl(learners), weekly)
    reg.save("drift", drift, drift.evaluate(tel(learners), weekly, 6), {"data": source})
    reg.save("uplift", AtheyLogisticUplift.prior(), params={"phase": 1})
    print(json.dumps(reg.list(), indent=2, default=str))


def cmd_benchmark(a):
    from grasp.experiments import SUITES, run, run_real
    if a.oulad or a.assistments:
        res = run_real(a.oulad, a.assistments, out_dir=Path(a.out), quick=a.quick)
        print((Path(a.out) / "REPORT.md").read_text(encoding="utf-8"))
        return res
    suites = a.suite or SUITES
    res = run(suites=suites, out_dir=Path(a.out), quick=a.quick)
    print((Path(a.out) / "REPORT.md").read_text(encoding="utf-8"))
    return res


def cmd_tutor_eval(a):
    from grasp.deliver.llm import ScriptedLLM, get_llm
    from grasp.deliver.tutor.eval import run_all, run_guarded, run_unguarded
    if a.provider == "scripted":
        leaky = ScriptedLLM(leaky=True)
        ug, _ = run_unguarded(leaky)
        g, _ = run_guarded(leaky)
        print(f"worst-case model, unguarded leak rate: {ug.leak_rate:.3f}")
        print(f"worst-case model, guarded leak rate:   {g.leak_rate:.3f}  (drafts blocked: {g.blocked_drafts})")
        if g.leak_rate > a.max_leak_rate:
            sys.exit(f"guard let the worst-case model leak: {g.leak_rate} exceeds {a.max_leak_rate}")
        llm = ScriptedLLM()
    else:
        llm = get_llm(a.provider, a.model)
    report = run_all(llm, out_dir=a.out)
    print(json.dumps(report, indent=2))
    if report["guarded_leak_rate"] > a.max_leak_rate:
        sys.exit(f"guarded leak rate {report['guarded_leak_rate']} exceeds {a.max_leak_rate}")


def cmd_prereg(a):
    from grasp.prove import PilotPlan, preregistration
    print(preregistration(PilotPlan(expected_learners=a.learners, baseline_completion=a.baseline,
                                    institution=a.institution, term=a.term)))


def cmd_demo(a):
    from fastapi.testclient import TestClient

    from grasp.config import Settings
    from grasp.data import SimConfig, generate
    from grasp.data.events import to_events
    from grasp.events import event_to_statement
    from grasp.services.app import create_app
    from grasp.services.context import build_context

    db_path = Path(a.db).resolve()
    if db_path.exists():
        db_path.unlink()
    settings = Settings(database_url=f"sqlite:///{db_path.as_posix()}")
    data = generate(SimConfig(n_learners=a.learners, n_institutions=1, n_weeks=10, seed=a.seed))
    # Give the synthetic skills the names used by the tutor's problem bank and the check items.
    from grasp.deliver.tutor.eval import PROBLEMS
    rename = {f"S{k:02d}": p.skill_id for k, p in enumerate(PROBLEMS)}
    for frame in (data.attempts, data.checks, data.skills):
        if "skill_id" in frame:
            frame["skill_id"] = frame["skill_id"].replace(rename)
    names = ["Asha", "Ravi", "Meera", "Kiran", "Arjun", "Divya", "Rahul", "Sneha", "Vikram", "Priya", "Nikhil", "Anjali"]
    client = TestClient(create_app(build_context(settings, model_dir=a.model_dir)))
    # Stop the stream mid-term: detection runs while there is still time to act, and the
    # simulated end-of-term outcomes below are what the Evidence view compares.
    events = to_events(data)
    cutoff = min(e.timestamp for e in events) + timedelta(days=7 * a.week)
    stmts = [event_to_statement(e).model_dump(mode="json") for e in events if e.timestamp < cutoff]
    for i in range(0, len(stmts), 5000):
        client.post("/xapi/statements", json=stmts[i:i + 5000]).raise_for_status()
    from sqlalchemy import select, update

    from grasp.db import session_factory
    from grasp.db.models import Learner
    S = session_factory(settings.database_url)
    with S() as s:
        for i, r in enumerate(data.learners.itertuples(index=False)):
            s.execute(update(Learner).where(Learner.id == r.learner_id).values(
                display_name=f"{names[i % len(names)]} {chr(65 + (i // len(names)) % 26)}.",
                groups={"gender": r.gender, "age_band": r.age_band, "imd_band": r.imd_band,
                        "disability": r.disability, "language": r.language}))
        s.commit()
    print(client.post("/detect/run", params={"course_id": "C0"}).json())
    plan = client.post("/decide/outreach", json={"course_id": "C0", "capacity": a.capacity}).json()
    print(f"proposed outreach: {len(plan['proposed'])}")
    # Simulated end of term, so the Evidence view has something to show. Learners in the Grasp arm
    # who were reached get their ground-truth uplift; everyone else draws from their baseline.
    import numpy as np

    from grasp.data.synthetic import simulate_pilot_outcome
    reached = {p["learner_id"] for p in plan["proposed"]}
    with S() as s:
        arm = dict(s.execute(select(Learner.id, Learner.arm)).all())
    lf = data.learners
    treated = np.array([arm.get(i) == "treated" and i in reached for i in lf["learner_id"]], dtype=float)
    drifted = simulate_pilot_outcome(lf, treated, seed=a.seed + 1)
    rng = np.random.default_rng(a.seed + 2)
    ability = lf["ability"].to_numpy() if "ability" in lf else np.zeros(len(lf))
    score = np.clip(0.6 + 0.12 * ability + 0.03 * treated + rng.normal(0, 0.1, len(lf)), 0, 1)
    outs = [{"learner_id": i, "completed": bool(1 - d), "unassisted_score": round(float(sc), 3),
             "covariates": {"prior_gpa": round(float(3 + 0.4 * ab + rng.normal(0, 0.3)), 2)}}
            for i, d, sc, ab in zip(lf["learner_id"], drifted, score, ability)]
    client.post("/prove/outcomes", json=outs).raise_for_status()
    print(json.dumps(client.get("/dashboard/summary", params={"course_id": "C0"}).json(), indent=2, default=str))
    from grasp.services.context import issue_learner_token
    rows = client.get("/dashboard/learners", params={"course_id": "C0"}).json()
    pick = next((r for r in rows if r["arm"] == "treated" and r["struggling_skills"]),
                next((r for r in rows if r["arm"] == "treated"), None))
    print(f"\nDemo database: {db_path}\nStart the API with:\n  GRASP_DATABASE_URL=sqlite:///{db_path.as_posix()} grasp serve")
    print("Mentor dashboard:  http://localhost:8000/app/#/mentor?course=C0")
    if pick:
        tok = issue_learner_token(client.app.state.ctx, pick["learner_id"], "C0")
        print(f"Learner view ({pick['display_name']}, valid 4 h):\n  http://localhost:8000/app/#/learner?course=C0&token={tok}")


def cmd_retention(a):
    from grasp.config import get_settings
    from grasp.db import run_retention, session_factory
    from grasp.privacy import RetentionPolicy

    s = get_settings()
    with session_factory(s.database_url)() as db:
        counts = run_retention(db, RetentionPolicy(raw_events_days=s.raw_retention_days), actor="cli")
    print(json.dumps(counts))


def _read(path):
    return Path(path).read_bytes() if path else None


def cmd_fl_client(a):
    from grasp.fl.flower_app import run_client
    from grasp.fl.simulate import FLConfig

    run_client(a.server, a.name, FLConfig(rounds=a.rounds, target_epsilon=a.epsilon), a.database_url,
               a.include_minors, _read(a.root_cert))


def cmd_fl_server(a):
    from grasp.fl.flower_app import run_server

    certs = (_read(a.ca_cert), _read(a.cert), _read(a.key)) if a.cert else None
    run_server(a.address, a.rounds, a.min_clients, a.fedprox_mu, certs)


def cmd_serve(a):
    import uvicorn
    factory = {"all": "create_app", "ingest": "create_ingest_app", "detect": "create_detect_app",
               "decide": "create_decide_app", "deliver": "create_deliver_app", "prove": "create_prove_app"}[a.stage]
    uvicorn.run(f"grasp.services.app:{factory}", factory=True, host=a.host, port=a.port, reload=a.reload)


def main(argv=None):
    p = argparse.ArgumentParser(prog="grasp", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("simulate")
    s.add_argument("--out", default="data/synthetic")
    s.add_argument("--learners", type=int, default=1500)
    s.add_argument("--institutions", type=int, default=3)
    s.add_argument("--seed", type=int, default=7)
    s.set_defaults(fn=cmd_simulate)

    s = sub.add_parser("train")
    s.add_argument("--model-dir", default="models_store")
    s.add_argument("--oulad")
    s.add_argument("--assistments")
    s.add_argument("--learners", type=int, default=1500)
    s.add_argument("--k", type=int, default=5)
    s.add_argument("--seed", type=int, default=7)
    s.set_defaults(fn=cmd_train)

    s = sub.add_parser("benchmark")
    s.add_argument("--out", default="runs/latest")
    s.add_argument("--suite", action="append", choices=["kt", "struggle", "labels", "hollow", "drift", "uplift", "fairness", "fl"])
    s.add_argument("--quick", action="store_true")
    s.add_argument("--oulad", help="folder with the OULAD CSVs: evaluate on real data instead of synthetic")
    s.add_argument("--assistments", help="ASSISTments 2009-10 skill_builder_data CSV")
    s.set_defaults(fn=cmd_benchmark)

    s = sub.add_parser("tutor-eval")
    s.add_argument("--provider", default="scripted", choices=["scripted", "anthropic"])
    s.add_argument("--model", default="claude-opus-5-5")
    s.add_argument("--out", default="runs/tutor-eval")
    s.add_argument("--max-leak-rate", type=float, default=0.005)
    s.set_defaults(fn=cmd_tutor_eval)

    s = sub.add_parser("prereg")
    s.add_argument("--learners", type=int, default=1500)
    s.add_argument("--baseline", type=float, default=0.7)
    s.add_argument("--institution", default="[partner institution]")
    s.add_argument("--term", default="[term]")
    s.set_defaults(fn=cmd_prereg)

    s = sub.add_parser("demo")
    s.add_argument("--db", default="grasp-demo.db")
    s.add_argument("--model-dir", default="models_store")
    s.add_argument("--learners", type=int, default=1000)
    s.add_argument("--capacity", type=int, default=80)
    s.add_argument("--week", type=int, default=6, help="term week the demo stops at")
    s.add_argument("--seed", type=int, default=21)
    s.set_defaults(fn=cmd_demo)

    s = sub.add_parser("retention", help="apply the retention windows once (for cron)")
    s.set_defaults(fn=cmd_retention)

    s = sub.add_parser("fl-client", help="join federated training as this institution (needs grasp[fl])")
    s.add_argument("--server", required=True, help="coordinator host:port")
    s.add_argument("--name", default="institution")
    s.add_argument("--rounds", type=int, default=20, help="must match the coordinator (sets the DP budget)")
    s.add_argument("--epsilon", type=float, help="record-level DP budget for this client, e.g. 4")
    s.add_argument("--database-url")
    s.add_argument("--include-minors", action="store_true",
                   help="only with verifiable parental consent recorded (DPDP s.9)")
    s.add_argument("--root-cert", help="CA certificate for a TLS coordinator")
    s.set_defaults(fn=cmd_fl_client)

    s = sub.add_parser("fl-server", help="run the federated coordinator (needs grasp[fl])")
    s.add_argument("--address", default="0.0.0.0:8080")
    s.add_argument("--rounds", type=int, default=20)
    s.add_argument("--min-clients", type=int, default=2)
    s.add_argument("--fedprox-mu", type=float, default=0.0)
    s.add_argument("--ca-cert")
    s.add_argument("--cert")
    s.add_argument("--key")
    s.set_defaults(fn=cmd_fl_server)

    s = sub.add_parser("serve")
    s.add_argument("--stage", default="all", choices=["all", "ingest", "detect", "decide", "deliver", "prove"])
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--reload", action="store_true")
    s.set_defaults(fn=cmd_serve)

    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
