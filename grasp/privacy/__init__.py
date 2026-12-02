"""Privacy-by-design utilities: pseudonymisation, purpose-bound consent, retention.

Grasp acts as the institution's data processor. Under India's DPDP Rules, 2025 (Fourth
Schedule), an educational institution may track and monitor children's behaviour for its
educational activities or their safety; Grasp processes only within that purpose. For adult
learners the institution's notice-and-consent flow applies and consent can be withdrawn per
learner and per purpose. This is a design position, not legal advice.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum


def pseudonymize(identifier: str, key: str, length: int = 20) -> str:
    """Keyed, deterministic pseudonym. Without the key the mapping cannot be reversed or rebuilt."""
    return "p_" + hmac.new(key.encode(), identifier.encode(), hashlib.sha256).hexdigest()[:length]


class Purpose(str, Enum):
    ESSENTIAL = "essential"            # state detection that drives the institution's own support
    TUTOR = "tutor"                    # learner-facing AI tutor
    CHECKS = "checks"                  # verification checks
    MENTOR_OUTREACH = "mentor_outreach"
    RESEARCH = "research"              # use of de-identified aggregates in publications
    FEDERATED = "federated"            # contributing model updates to the cross-institution model


NON_ESSENTIAL = {Purpose.TUTOR, Purpose.CHECKS, Purpose.RESEARCH, Purpose.FEDERATED}


@dataclass
class ConsentRecord:
    learner_id: str
    granted: dict[Purpose, bool] = field(default_factory=lambda: {p: True for p in Purpose})
    is_minor: bool = False
    history: list[tuple[datetime, Purpose, bool]] = field(default_factory=list)


class ConsentRegistry:
    """In-memory registry; the service layer persists the same records in the database."""

    def __init__(self):
        self._records: dict[str, ConsentRecord] = {}

    def get(self, learner_id: str) -> ConsentRecord:
        return self._records.setdefault(learner_id, ConsentRecord(learner_id))

    def set(self, learner_id: str, purpose: Purpose, granted: bool):
        if purpose == Purpose.ESSENTIAL and not granted:
            raise ValueError("essential processing is governed by the institution's notice; "
                             "opting out of it means leaving Grasp-supported courses")
        rec = self.get(learner_id)
        rec.granted[purpose] = granted
        rec.history.append((datetime.now(timezone.utc), purpose, granted))

    def allowed(self, learner_id: str, purpose: Purpose) -> bool:
        rec = self.get(learner_id)
        if rec.is_minor and purpose == Purpose.RESEARCH:
            return False      # no research use of minors' data beyond the educational purpose
        return rec.granted.get(purpose, False)


@dataclass(frozen=True)
class RetentionPolicy:
    raw_events_days: int = 180       # raw telemetry deleted after this window
    tutor_transcripts_days: int = 365
    derived_features_days: int = 3 * 365
    audit_log_days: int = 7 * 365

    def cutoff(self, kind: str, now: datetime | None = None) -> datetime:
        now = now or datetime.now(timezone.utc)
        days = {"raw_events": self.raw_events_days, "tutor_transcripts": self.tutor_transcripts_days,
                "derived_features": self.derived_features_days, "audit_log": self.audit_log_days}[kind]
        return now - timedelta(days=days)


__all__ = ["pseudonymize", "Purpose", "NON_ESSENTIAL", "ConsentRecord", "ConsentRegistry", "RetentionPolicy"]
