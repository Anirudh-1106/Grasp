"""Database schema. One deployment per institution: raw learner data never leaves it.

PostgreSQL (+ TimescaleDB for the events hypertable, pgvector for course chunks) in production;
SQLite for local development and tests. Learner ids are pseudonyms.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Learner(Base):
    __tablename__ = "learners"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)          # pseudonym
    course_id: Mapped[str] = mapped_column(String(128), index=True)
    display_name: Mapped[str | None] = mapped_column(String(128), nullable=True)  # shown to mentors only
    arm: Mapped[str] = mapped_column(String(16))                           # treated | holdout
    groups: Mapped[dict] = mapped_column(JSON, default=dict)               # fairness attributes, if provided
    is_minor: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EventRow(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    learner_id: Mapped[str] = mapped_column(String(64), index=True)
    course_id: Mapped[str] = mapped_column(String(128), index=True)
    type: Mapped[str] = mapped_column(String(32))
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    skill_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    item_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    correct: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    attempt_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    response_time_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    hint_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    hint_before_attempt: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    item_difficulty: Mapped[float | None] = mapped_column(Float, nullable=True)
    session_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    extra: Mapped[dict] = mapped_column(JSON, default=dict)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (Index("ix_events_course_time", "course_id", "timestamp"),)


class StateSnapshot(Base):
    __tablename__ = "state_snapshots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    learner_id: Mapped[str] = mapped_column(String(64), index=True)
    course_id: Mapped[str] = mapped_column(String(128), index=True)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    primary_state: Mapped[str] = mapped_column(String(32))
    action: Mapped[str] = mapped_column(String(32))
    p_drift: Mapped[float] = mapped_column(Float, default=0.0)
    details: Mapped[dict] = mapped_column(JSON, default=dict)   # per-skill states, reasons, explanations


class Intervention(Base):
    __tablename__ = "interventions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    learner_id: Mapped[str] = mapped_column(String(64), index=True)
    course_id: Mapped[str] = mapped_column(String(128), index=True)
    kind: Mapped[str] = mapped_column(String(32))            # tutor | verification_check | mentor_outreach
    variant: Mapped[str | None] = mapped_column(String(64), nullable=True)   # bandit arm
    propensity: Mapped[float | None] = mapped_column(Float, nullable=True)
    expected_uplift: Mapped[float | None] = mapped_column(Float, nullable=True)
    context: Mapped[list] = mapped_column(JSON, default=list)               # bandit context vector
    status: Mapped[str] = mapped_column(String(16), default="proposed")    # proposed|approved|sent|done|overridden
    reason: Mapped[dict] = mapped_column(JSON, default=dict)
    reward: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class TutorSessionRow(Base):
    __tablename__ = "tutor_sessions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    learner_id: Mapped[str] = mapped_column(String(64), index=True)
    problem: Mapped[dict] = mapped_column(JSON)
    misconception: Mapped[str | None] = mapped_column(Text, nullable=True)
    transcript: Mapped[dict] = mapped_column(JSON, default=dict)
    phase: Mapped[str] = mapped_column(String(16), default="elicit")
    leaks_blocked: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CheckRow(Base):
    __tablename__ = "checks"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    learner_id: Mapped[str] = mapped_column(String(64), index=True)
    skill_id: Mapped[str] = mapped_column(String(128))
    payload: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Consent(Base):
    __tablename__ = "consents"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    learner_id: Mapped[str] = mapped_column(String(64), index=True)
    purpose: Mapped[str] = mapped_column(String(32))
    granted: Mapped[bool] = mapped_column(Boolean)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    __table_args__ = (UniqueConstraint("learner_id", "purpose"),)


class Outcome(Base):
    """End-of-term outcomes for the pilot analysis (one row per learner)."""
    __tablename__ = "outcomes"
    learner_id: Mapped[str] = mapped_column(String(64), ForeignKey("learners.id"), primary_key=True)
    completed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    unassisted_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    covariates: Mapped[dict] = mapped_column(JSON, default=dict)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    actor: Mapped[str] = mapped_column(String(128))
    action: Mapped[str] = mapped_column(String(64))
    target: Mapped[str | None] = mapped_column(String(128), nullable=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)


class LTILaunchState(Base):
    """OIDC state and nonce between /lti/login and /lti/launch. Kept in the database, not in
    process memory, so any replica can finish a launch another one started."""

    __tablename__ = "lti_states"
    state: Mapped[str] = mapped_column(String(64), primary_key=True)
    nonce: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class LTIKey(Base):
    """The tool's RS256 signing key, shared by every replica (unless GRASP_LTI_PRIVATE_KEY_FILE is set)."""

    __tablename__ = "lti_keys"
    kid: Mapped[str] = mapped_column(String(32), primary_key=True)
    private_pem: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
