"""Shared service context: settings, DB sessions, models, LLM, and auth dependencies."""

from __future__ import annotations

import logging
import secrets
import threading
from collections.abc import Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from grasp.config import Settings, get_settings
from grasp.db import session_factory
from grasp.db.models import Consent, Learner
from grasp.deliver.checks import CheckService, TransferItem
from grasp.deliver.llm import LLM, get_llm
from grasp.deliver.misconception import MisconceptionDiagnoser
from grasp.deliver.tutor import CourseIndex, Problem, TutorSession
from grasp.deliver.tutor.eval import PROBLEMS as DEFAULT_PROBLEMS
from grasp.pipeline import Loop
from grasp.privacy import Purpose
from grasp.prove.randomize import assign
from grasp.registry import ModelRegistry

log = logging.getLogger("grasp")

DEFAULT_ITEM_BANK = [
    TransferItem("tf-frac-1", "fractions", "Compute 2/3 + 1/6.", "5/6"),
    TransferItem("tf-frac-2", "fractions", "Compute 3/5 + 1/10.", "7/10", ["0.7"]),
    TransferItem("tf-pct-1", "percentages", "What is 20% of 45?", "9"),
    TransferItem("tf-lin-1", "linear-equations", "Solve 4x - 3 = 13.", "4", ["x = 4"]),
]
DEFAULT_CONCEPTS = {"fractions": ["common denominator", "numerator"], "percentages": ["hundred", "percent"],
                    "linear-equations": ["both sides", "inverse"]}


@dataclass
class Context:
    settings: Settings
    SessionLocal: object
    registry: ModelRegistry
    llm: LLM
    loop: Loop
    checks: CheckService
    diagnoser: MisconceptionDiagnoser
    indexes: dict[str, CourseIndex] = field(default_factory=dict)
    tutor_sessions: dict[int, TutorSession] = field(default_factory=dict)
    # Faculty-authored problems the tutor may run on. Answers never leave the server.
    problems: dict[str, Problem] = field(default_factory=lambda: {p.problem_id: p for p in DEFAULT_PROBLEMS})

    def index_for(self, course_id: str) -> CourseIndex:
        return self.indexes.setdefault(course_id, CourseIndex())


def build_context(settings: Settings | None = None, llm: LLM | None = None, model_dir: str | Path | None = None) -> Context:
    s = settings or get_settings()
    if s.api_token and s.pseudonym_key == "dev-only-change-me":
        # Auth on means a real deployment; pseudonyms keyed with a public default are reversible.
        raise RuntimeError("set GRASP_PSEUDONYM_KEY to a secret value before enabling GRASP_API_TOKEN")
    registry = ModelRegistry(model_dir)
    llm = llm or get_llm(s.llm_provider, s.llm_model)
    return Context(settings=s, SessionLocal=session_factory(s.database_url), registry=registry, llm=llm,
                   loop=Loop(registry), checks=CheckService(DEFAULT_ITEM_BANK, DEFAULT_CONCEPTS),
                   diagnoser=MisconceptionDiagnoser(llm=llm if s.llm_provider != "scripted" else None))


def ctx(request: Request) -> Context:
    return request.app.state.ctx


def db(request: Request) -> Iterator[Session]:
    session = request.app.state.ctx.SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _session_claims(c: Context, token: str) -> dict | None:
    import jwt
    try:
        return jwt.decode(token, c.settings.pseudonym_key + ":session", algorithms=["HS256"], issuer="grasp")
    except jwt.PyJWTError:
        return None


def require_token(request: Request, authorization: str | None = Header(default=None)) -> str:
    """Staff auth: the platform API token, or a session token minted for an instructor/mentor at
    LTI launch. Disabled when GRASP_API_TOKEN is unset (dev only). Returns the actor name."""
    c: Context = request.app.state.ctx
    expected = c.settings.api_token
    if not expected:
        return "dev"
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "missing bearer token")
    token = authorization.removeprefix("Bearer ")
    if secrets.compare_digest(token, expected):
        return "staff"
    claims = _session_claims(c, token)
    if claims and "staff" in claims.get("roles", []):
        return f"mentor:{claims['sub']}"
    raise HTTPException(403, "invalid token")


LEARNER_TOKEN_TTL_S = 4 * 3600


def issue_learner_token(c: Context, learner_id: str, course_id: str, roles: list[str] | None = None) -> str:
    import time

    import jwt
    now = int(time.time())
    return jwt.encode({"sub": learner_id, "course": course_id, "roles": roles or ["learner"], "iat": now,
                       "exp": now + LEARNER_TOKEN_TTL_S, "iss": "grasp"}, c.settings.pseudonym_key + ":session", "HS256")


@dataclass
class Caller:
    kind: str                  # "staff" | "learner"
    learner_id: str | None = None
    course_id: str | None = None

    def can_act_for(self, learner_id: str) -> bool:
        return self.kind == "staff" or self.learner_id == learner_id


def caller(request: Request, authorization: str | None = Header(default=None)) -> Caller:
    """Staff bearer token, or a session token issued at LTI launch (learner or staff role)."""
    c: Context = request.app.state.ctx
    token = authorization.removeprefix("Bearer ") if authorization and authorization.startswith("Bearer ") else None
    if not c.settings.api_token and token is None:
        return Caller("staff")
    if token and c.settings.api_token and secrets.compare_digest(token, c.settings.api_token):
        return Caller("staff")
    if token:
        claims = _session_claims(c, token)
        if claims:
            kind = "staff" if "staff" in claims.get("roles", []) else "learner"
            return Caller(kind, claims["sub"], claims.get("course"))
    raise HTTPException(401, "authentication required")


def ensure_learner(session: Session, c: Context, learner_id: str, course_id: str) -> Learner:
    lr = session.get(Learner, learner_id)
    if lr is None:
        lr = Learner(id=learner_id, course_id=course_id,
                     arm=assign(learner_id, c.settings.randomization_salt, c.settings.holdout_fraction))
        session.add(lr)
        session.flush()
    return lr


def consent_allowed(session: Session, learner_id: str, purpose: Purpose) -> bool:
    row = session.execute(select(Consent).where(Consent.learner_id == learner_id, Consent.purpose == purpose.value)).scalar_one_or_none()
    if row is None:
        return True   # default per the institution's notice; non-essential purposes can be switched off
    if purpose == Purpose.RESEARCH:
        lr = session.get(Learner, learner_id)
        if lr is not None and lr.is_minor:
            return False
    return row.granted


def retention_loop(c: Context, stop: threading.Event) -> None:
    """Run the retention purge now and then every `retention_interval_hours` until stopped."""
    from grasp.db import run_retention
    from grasp.privacy import RetentionPolicy

    interval = c.settings.retention_interval_hours * 3600
    while True:
        try:
            with c.SessionLocal() as db:
                counts = run_retention(db, RetentionPolicy(raw_events_days=c.settings.raw_retention_days))
            log.info("retention purge: %s", counts)
        except Exception:                       # a failed run must not kill the API; retry next interval
            log.exception("retention purge failed")
        if stop.wait(interval):
            return


def make_app(title: str, *routers, context: Context | None = None, run_retention: bool = False) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        stop = threading.Event()
        ctx = app.state.ctx
        if run_retention and ctx.settings.retention_interval_hours > 0:
            threading.Thread(target=retention_loop, args=(ctx, stop), name="grasp-retention", daemon=True).start()
        yield
        stop.set()

    app = FastAPI(title=title, version="0.1.0", lifespan=lifespan)
    app.state.ctx = context or build_context()
    for r in routers:
        app.include_router(r)

    @app.get("/health", tags=["ops"])
    def health():
        return {"status": "ok", "service": title}

    return app


DB = Depends(db)
CTX = Depends(ctx)
STAFF = Depends(require_token)
CALLER = Depends(caller)
