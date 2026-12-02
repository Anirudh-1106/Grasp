"""Internal event model. Every detector consumes this flat shape, whatever the source."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class EventType(str, Enum):
    ATTEMPT = "attempt"            # an answer submitted to a practice or assessment item
    HINT = "hint"                  # a hint requested
    SESSION_START = "session_start"
    SESSION_END = "session_end"
    VISIBILITY = "visibility"      # page hidden/visible (Page Visibility API, platform page only)
    VIDEO = "video"                # play / pause / seek / ratechange
    WRITING = "writing"            # process summary of a written answer (no content retained)
    DEADLINE_MISSED = "deadline_missed"
    ASSESSMENT = "assessment"      # graded assessment score
    CHECK = "check"                # an unassisted verification check result
    WITHDRAWAL = "withdrawal"


class Event(BaseModel):
    learner_id: str
    course_id: str
    type: EventType
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    skill_id: str | None = None
    item_id: str | None = None
    correct: bool | None = None
    attempt_number: int | None = None
    response_time_s: float | None = None
    hint_count: int | None = None
    hint_before_attempt: bool | None = None
    score: float | None = None            # 0..1 for assessments and checks
    item_difficulty: float | None = None  # IRT-style difficulty, if known
    session_id: str | None = None
    # Numeric/categorical extras (video action, writing-process features). Never raw text.
    extra: dict[str, Any] = Field(default_factory=dict)
