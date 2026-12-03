"""Engine/session helpers and data-access functions shared by the services."""

from __future__ import annotations

from datetime import datetime
from functools import lru_cache

import pandas as pd
from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from grasp.db.models import (
    AuditLog, Base, CheckRow, Consent, EventRow, Intervention, Learner, Outcome, StateSnapshot, TutorSessionRow,
)


@lru_cache(maxsize=8)
def get_engine(url: str) -> Engine:
    kw = {}
    if url.startswith("sqlite"):
        kw["connect_args"] = {"check_same_thread": False}
        if url in ("sqlite://", "sqlite:///:memory:"):
            kw["poolclass"] = StaticPool
    engine = create_engine(url, future=True, **kw)
    Base.metadata.create_all(engine)
    if engine.dialect.name == "postgresql":
        enable_timescale(engine)
    return engine


def enable_timescale(engine: Engine) -> bool:
    """Turn `events` into a TimescaleDB hypertable partitioned on event time, when the extension
    is available. Idempotent. Returns whether events is a hypertable afterwards.

    Hypertables need the partitioning column in every unique index, so the primary key becomes
    (id, timestamp); ids stay unique because they come from one sequence."""
    with engine.begin() as c:
        if c.execute(text("SELECT 1 FROM pg_available_extensions WHERE name = 'timescaledb'")).first() is None:
            return False
        c.execute(text("CREATE EXTENSION IF NOT EXISTS timescaledb"))
        done = c.execute(text("SELECT 1 FROM timescaledb_information.hypertables "
                              "WHERE hypertable_name = 'events'")).first()
        if done is None:
            c.execute(text("ALTER TABLE events DROP CONSTRAINT IF EXISTS events_pkey"))
            c.execute(text('ALTER TABLE events ADD PRIMARY KEY (id, "timestamp")'))
            c.execute(text("SELECT create_hypertable('events', 'timestamp', migrate_data => true)"))
    return True


def session_factory(url: str) -> sessionmaker:
    return sessionmaker(bind=get_engine(url), expire_on_commit=False)


def audit(db: Session, actor: str, action: str, target: str | None = None, **details):
    db.add(AuditLog(actor=actor, action=action, target=target, details=details))


def events_frame(db: Session, course_id: str | None = None, learner_id: str | None = None) -> pd.DataFrame:
    q = select(EventRow)
    if course_id:
        q = q.where(EventRow.course_id == course_id)
    if learner_id:
        q = q.where(EventRow.learner_id == learner_id)
    rows = db.execute(q.order_by(EventRow.timestamp)).scalars().all()
    cols = ["learner_id", "course_id", "type", "timestamp", "skill_id", "item_id", "correct", "attempt_number",
            "response_time_s", "hint_count", "hint_before_attempt", "score", "item_difficulty", "session_id", "extra"]
    return pd.DataFrame([{c: getattr(r, c) for c in cols} for r in rows], columns=cols)


def purge_raw_events(db: Session, before: datetime) -> int:
    res = db.execute(delete(EventRow).where(EventRow.timestamp < before))
    return res.rowcount or 0


def purge_tutor_transcripts(db: Session, before: datetime) -> int:
    """Drop transcripts of tutor sessions started before the cutoff. Session rows are removed too:
    without the transcript they carry nothing but the problem id."""
    res = db.execute(delete(TutorSessionRow).where(TutorSessionRow.created_at < before))
    return res.rowcount or 0


def run_retention(db: Session, policy, actor: str = "retention-job") -> dict:
    """Apply every retention window in one pass and audit it. Idempotent, so replicas or a cron
    job running it at the same time only repeat deletes that already happened."""
    counts = {
        "raw_events_deleted": purge_raw_events(db, policy.cutoff("raw_events")),
        "tutor_sessions_deleted": purge_tutor_transcripts(db, policy.cutoff("tutor_transcripts")),
        "snapshots_deleted": db.execute(delete(StateSnapshot)
                                        .where(StateSnapshot.computed_at < policy.cutoff("derived_features"))).rowcount or 0,
        "audit_entries_deleted": db.execute(delete(AuditLog)
                                            .where(AuditLog.at < policy.cutoff("audit_log"))).rowcount or 0,
    }
    audit(db, actor, "retention_purge", None, **counts)
    db.commit()
    return counts


def erase_learner(db: Session, learner_id: str) -> dict:
    """Right to erasure: remove the learner's raw and derived data; keep an audit entry."""
    counts = {}
    for model in (EventRow, StateSnapshot, Intervention, TutorSessionRow, CheckRow, Consent, Outcome):
        counts[model.__tablename__] = db.execute(delete(model).where(model.learner_id == learner_id)).rowcount or 0
    counts["learners"] = db.execute(delete(Learner).where(Learner.id == learner_id)).rowcount or 0
    return counts


__all__ = ["get_engine", "session_factory", "audit", "events_frame", "purge_raw_events", "erase_learner"]
