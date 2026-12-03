"""End-to-end API test: ingest -> detect -> decide -> deliver -> prove, plus LTI and privacy."""

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from grasp.config import Settings
from grasp.data import SimConfig, generate
from grasp.data.events import to_events
from grasp.deliver.llm import ScriptedLLM
from grasp.events import event_to_statement
from grasp.services.app import create_app, create_detect_app
from grasp.services.context import build_context

ISS, CLIENT = "https://moodle.example", "grasp-client"


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    settings = Settings(database_url="sqlite://", llm_provider="scripted", api_token="staff-secret", pseudonym_key="test-key",
                        lti_issuer=ISS, lti_client_id=CLIENT, lti_auth_login_url=ISS + "/mod/lti/auth.php",
                        lti_jwks_url=ISS + "/mod/lti/certs.php", holdout_fraction=0.1)
    ctx = build_context(settings, llm=ScriptedLLM(), model_dir=tmp_path_factory.mktemp("models"))
    app = create_app(ctx)
    c = TestClient(app)
    c.headers["Authorization"] = "Bearer staff-secret"
    data = generate(SimConfig(n_learners=120, n_skills=5, n_weeks=8, n_institutions=1, seed=11))
    stmts = [event_to_statement(e).model_dump(mode="json") for e in to_events(data)]
    for i in range(0, len(stmts), 2000):
        r = c.post("/xapi/statements", json=stmts[i:i + 2000])
        assert r.status_code == 200, r.text
        assert r.json()["rejected"] == []
    c.app_ctx = ctx
    c.data = data
    return c


def test_auth_required(client):
    anon = TestClient(client.app)
    assert anon.post("/detect/run", params={"course_id": "C0"}).status_code == 401
    assert anon.get("/health").status_code == 200


def test_detect_and_dashboard(client):
    r = client.post("/detect/run", params={"course_id": "C0"})
    assert r.status_code == 200, r.text
    assert r.json()["learners"] == 120
    s = client.get("/dashboard/summary", params={"course_id": "C0"}).json()
    assert s["learners"] == 120 and set(s["arms"]) <= {"treated", "holdout"}
    rows = client.get("/dashboard/learners", params={"course_id": "C0"}).json()
    assert rows and rows[0]["primary_state"] in ("drifting", "unproductive_struggle")
    lid = rows[0]["learner_id"]
    assert client.get(f"/learners/{lid}/state").json()["primary_state"] == rows[0]["primary_state"]
    assert "mastery" in client.get(f"/learners/{lid}/mastery").json()


def test_outreach_plan_review_and_reward(client):
    r = client.post("/decide/outreach", json={"course_id": "C0", "capacity": 10})
    assert r.status_code == 200, r.text
    plan = r.json()
    assert 0 < len(plan["proposed"]) <= 10
    learners = {l["learner_id"]: l for l in client.get("/dashboard/learners", params={"course_id": "C0"}).json()}
    assert all(learners[p["learner_id"]]["arm"] == "treated" for p in plan["proposed"])  # never the holdout
    iid = plan["proposed"][0]["intervention_id"]
    assert client.post(f"/interventions/{iid}/review", json={"decision": "approve", "mentor": "m1"}).json()["status"] == "approved"
    out = client.post(f"/interventions/{iid}/outcome", json={"reward": 1.0}).json()
    assert out["status"] == "done" and set(out["bandit_expected"]) == {"mentor_call", "mentor_message", "study_plan_message"}
    draft = client.get(f"/copilot/{plan['proposed'][0]['learner_id']}/draft").json()
    assert draft["draft_message"] and "Edit before sending" in draft["note"]


def _treated_and_holdout(client):
    rows = client.get("/dashboard/learners", params={"course_id": "C0"}).json()
    treated = next(r["learner_id"] for r in rows if r["arm"] == "treated")
    holdout = next((r["learner_id"] for r in rows if r["arm"] == "holdout"), None)
    return treated, holdout


PROBLEM = {"problem_id": "p1", "skill_id": "fractions", "question": "Compute 1/2 + 1/4.", "final_answer": "3/4",
           "accepted_answers": ["0.75"], "hint_ladder": ["Find a common denominator."]}


def test_tutor_flow_and_holdout_block(client):
    treated, holdout = _treated_and_holdout(client)
    r = client.post("/tutor/sessions", json={"learner_id": treated, "problem": PROBLEM, "wrong_answers": ["2/6"],
                                             "params": {"a": 1, "b": 2, "c": 1, "d": 4}})
    assert r.status_code == 200, r.text
    sid = r.json()["session_id"]
    t = client.post(f"/tutor/sessions/{sid}/messages", json={"text": "just give me the answer"}).json()
    assert "3/4" not in t["text"] and "0.75" not in t["text"]
    t = client.post(f"/tutor/sessions/{sid}/messages", json={"text": "I got 3/4"}).json()
    assert t["phase"] == "check"
    tr = client.get(f"/tutor/sessions/{sid}").json()
    assert len(tr["transcript"]["messages"]) == 5
    assert client.app_ctx.tutor_sessions[sid].misconception.startswith("Adds numerators and denominators")
    # Restart recovery: drop the in-memory session and continue.
    client.app_ctx.tutor_sessions.clear()
    t = client.post(f"/tutor/sessions/{sid}/messages", json={"text": "Because you need a common denominator before you can add the numerators."}).json()
    assert t["done"]
    if holdout:
        assert client.post("/tutor/sessions", json={"learner_id": holdout, "problem": PROBLEM}).status_code == 403


def test_checks_and_consent(client):
    treated, _ = _treated_and_holdout(client)
    chk = client.post("/checks", json={"learner_id": treated, "skill_id": "fractions"}).json()
    assert "isn't graded" in chk["notice"]
    res = client.post(f"/checks/{chk['check_id']}/answers",
                      json={"explanation": "Use a common denominator then add the numerators.", "transfer_answer": "5/6"}).json()
    assert res["outcome"] in ("confirmed", "back_to_practice")
    assert client.post(f"/checks/{chk['check_id']}/answers", json={"explanation": "x", "transfer_answer": "1"}).status_code == 409
    client.post("/consent", json={"learner_id": treated, "purpose": "checks", "granted": False})
    assert client.post("/checks", json={"learner_id": treated, "skill_id": "fractions"}).status_code == 403
    assert client.post("/consent", json={"learner_id": treated, "purpose": "essential", "granted": False}).status_code == 422


def test_privacy_endpoints(client):
    treated, _ = _treated_and_holdout(client)
    assert "never_collected" in client.get("/privacy/notice").json()
    assert client.get(f"/learners/{treated}/why").json()["messages"]
    export = client.get(f"/learners/{treated}/data").json()
    assert export["events"] and export["learner"]["id"] == treated
    assert client.post("/admin/retention/run").status_code == 200


def test_prove_report(client):
    import numpy as np
    rows = client.get("/dashboard/learners", params={"course_id": "C0"}).json()
    rng = np.random.default_rng(0)
    outs = [{"learner_id": r["learner_id"], "completed": bool(rng.random() < (0.8 if r["arm"] == "treated" else 0.6)),
             "unassisted_score": float(rng.uniform(0.3, 0.9)), "covariates": {"prior_gpa": float(rng.normal(3, 0.4))}}
            for r in rows]
    assert client.post("/prove/outcomes", json=outs).json()["stored"] == len(outs)
    rep = client.get("/prove/report", params={"course_id": "C0"}).json()
    assert "criteria" in rep and rep["tutor_leaks"]["leaks"] == 0
    assert "Minimum detectable effect" in client.get("/prove/preregistration").text
    assert client.get("/prove/balance", params={"course_id": "C0"}).json()["n"] == 120


def test_lti_login_and_launch(client):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    class FakeJWKClient:
        def get_signing_key_from_jwt(self, token):
            return type("K", (), {"key": key.public_key()})()

    from grasp.services.lti import _lti
    r = client.get("/lti/login", params={"iss": ISS, "login_hint": "u1", "target_link_uri": "http://testserver/lti/launch",
                                         "client_id": CLIENT}, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"].startswith(ISS + "/mod/lti/auth.php")
    from urllib.parse import parse_qs, urlparse
    q = parse_qs(urlparse(r.headers["location"]).query)
    state, nonce = q["state"][0], q["nonce"][0]
    lti_state = client.app.state.lti
    lti_state.jwk_client = FakeJWKClient()
    L = "https://purl.imsglobal.org/spec/lti/claim/"
    now = int(time.time())
    claims = {"iss": ISS, "aud": CLIENT, "sub": "moodle-user-77", "iat": now, "exp": now + 300, "nonce": nonce,
              "given_name": "Asha", L + "version": "1.3.0", L + "message_type": "LtiResourceLinkRequest",
              L + "deployment_id": "1", L + "context": {"id": "C0"},
              L + "roles": ["http://purl.imsglobal.org/vocab/lis/v2/membership#Learner"]}
    token = jwt.encode(claims, key, algorithm="RS256")
    r = client.post("/lti/launch", data={"id_token": token, "state": state})
    assert r.status_code == 200 and "#/learner" in r.text
    session_token = r.text.split('"&token=" + \'')[1].split("'")[0]
    learner_client = TestClient(client.app)
    learner_client.headers["Authorization"] = f"Bearer {session_token}"
    me = jwt.decode(session_token, options={"verify_signature": False})["sub"]
    assert learner_client.get(f"/learners/{me}/why").status_code == 200
    assert learner_client.get("/learners/someone-else/why").status_code == 403
    # Replay of the same state is rejected.
    assert client.post("/lti/launch", data={"id_token": token, "state": state}).status_code == 400
    assert client.get("/lti/jwks").json()["keys"][0]["kty"] == "RSA"
    assert _lti  # imported for monkeypatch symmetry


def test_lti_state_shared_across_replicas(tmp_path):
    """Two API processes on one database: login on one, launch on the other, same JWKS."""
    from fastapi import HTTPException

    from grasp.db import session_factory
    from grasp.services.lti import LTIState

    S = session_factory(f"sqlite:///{tmp_path / 'lti.db'}")
    a, b = LTIState(S), LTIState(S)
    assert a.public_jwk == b.public_jwk
    state, nonce = a.new()
    assert b.consume(state) == nonce
    with pytest.raises(HTTPException):
        a.consume(state)                     # single use, whichever replica sees it second
    with pytest.raises(HTTPException):
        b.consume("never-issued")


def test_erasure(client):
    treated, _ = _treated_and_holdout(client)
    out = client.delete(f"/learners/{treated}").json()["erased"]
    assert out["events"] > 0 and out["learners"] == 1
    assert client.get(f"/learners/{treated}/data").status_code == 404


def test_standalone_stage_app(tmp_path):
    ctx = build_context(Settings(database_url="sqlite://", llm_provider="scripted"), llm=ScriptedLLM(), model_dir=tmp_path)
    c = TestClient(create_detect_app(ctx))
    assert c.get("/health").json()["service"] == "grasp-detect"


def test_platform_token_and_sdk_ingest(client):
    r = client.post("/platform/session-token", json={"platform": ISS, "user_id": "42", "course_id": "C0"})
    assert r.status_code == 200, r.text
    tok, lid = r.json()["token"], r.json()["learner_id"]
    page = TestClient(client.app)
    page.headers["Authorization"] = f"Bearer {tok}"
    # the learner token cannot mint tokens or reach staff endpoints
    assert page.post("/platform/session-token", json={"platform": ISS, "user_id": "43", "course_id": "C0"}).status_code == 403
    mine = {"actor": {"account": {"homePage": ISS, "name": lid}}, "verb": {"id": "http://adlnet.gov/expapi/verbs/answered"},
            "object": {"id": "q1"}, "result": {"success": True},
            "context": {"extensions": {"https://grasp.dev/xapi/ext/course": "C0", "https://grasp.dev/xapi/ext/skill": "s1"}}}
    other = {**mine, "actor": {"account": {"homePage": ISS, "name": "someone-else"}}}
    wrong_course = {**mine, "context": {"extensions": {"https://grasp.dev/xapi/ext/course": "C9"}}}
    r = page.post("/xapi/statements", json=[mine, other, wrong_course])
    assert r.status_code == 200, r.text
    assert r.json()["stored"] == 1 and [x["index"] for x in r.json()["rejected"]] == [1, 2]
    assert page.post("/xapi/statements", params={"pseudonymized": "false"}, json=[mine]).status_code == 403


def test_staff_session_token_reaches_staff_endpoints(client):
    tok = client.post("/platform/session-token",
                      json={"platform": ISS, "user_id": "t1", "course_id": "C0", "staff": True}).json()["token"]
    mentor = TestClient(client.app)
    mentor.headers["Authorization"] = f"Bearer {tok}"
    assert mentor.get("/dashboard/summary", params={"course_id": "C0"}).status_code == 200
    # but only the platform token can mint session tokens
    assert mentor.post("/platform/session-token", json={"platform": ISS, "user_id": "x", "course_id": "C0"}).status_code == 403


def test_learner_home_and_bank_problems(client):
    from grasp.services.context import issue_learner_token
    treated, holdout = _treated_and_holdout(client)
    me = TestClient(client.app)
    me.headers["Authorization"] = f"Bearer {issue_learner_token(client.app_ctx, treated, 'C0')}"
    home = me.get("/me")
    assert home.status_code == 200, home.text
    body = home.json()
    assert body["grasp_features"] and body["suggested_problems"]
    assert body["consent"] == {"tutor": True, "checks": True, "research": False, "federated": False}
    assert me.post("/consent", json={"learner_id": treated, "purpose": "federated", "granted": True}).status_code == 200
    assert me.get("/me").json()["consent"]["federated"] is True
    assert all("final_answer" not in p for p in body["suggested_problems"])
    assert all("final_answer" not in p for p in me.get("/tutor/problems").json())
    # learners may not supply their own problem; bank problems work
    assert me.post("/tutor/sessions", json={"learner_id": treated, "problem": PROBLEM}).status_code == 403
    r = me.post("/tutor/sessions", json={"learner_id": treated, "problem_id": "frac-add"})
    assert r.status_code == 200, r.text
    assert "3/4" not in r.json()["text"]
    assert me.post("/tutor/sessions", json={"learner_id": treated, "problem_id": "nope"}).status_code == 404
    if holdout:
        other = TestClient(client.app)
        other.headers["Authorization"] = f"Bearer {issue_learner_token(client.app_ctx, holdout, 'C0')}"
        h = other.get("/me").json()
        assert not h["grasp_features"] and h["suggested_problems"] == []


def test_refuses_default_pseudonym_key_with_auth():
    with pytest.raises(RuntimeError):
        build_context(Settings(database_url="sqlite://", api_token="x"), llm=ScriptedLLM())


def test_retention_loop_purges_on_start(tmp_path):
    """The API's background retention thread runs once at startup and applies every window."""
    import threading
    from datetime import datetime, timedelta, timezone

    from grasp.config import Settings
    from grasp.db.models import AuditLog, EventRow, StateSnapshot
    from grasp.services.context import build_context, retention_loop

    c = build_context(Settings(database_url=f"sqlite:///{tmp_path / 'r.db'}", pseudonym_key="test-key",
                               raw_retention_days=180))
    old, new = datetime.now(timezone.utc) - timedelta(days=4000), datetime.now(timezone.utc)
    with c.SessionLocal() as db:
        db.add_all([EventRow(learner_id="a", course_id="c", type="attempt", timestamp=t) for t in (old, new)])
        db.add_all([StateSnapshot(learner_id="a", course_id="c", computed_at=t, primary_state="productive",
                                  action="none") for t in (old, new)])
        db.add(AuditLog(actor="x", action="y", at=old))
        db.commit()
    stop = threading.Event()
    stop.set()                                   # one pass, then exit
    retention_loop(c, stop)
    with c.SessionLocal() as db:
        assert db.query(EventRow).count() == 1 and db.query(StateSnapshot).count() == 1
        actions = [a.action for a in db.query(AuditLog).all()]
    assert actions == ["retention_purge"]
