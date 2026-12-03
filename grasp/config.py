"""Runtime settings, read from environment variables prefixed with GRASP_."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str) -> str:
    return os.environ.get(f"GRASP_{name}", default)


@dataclass(frozen=True)
class Settings:
    institution_id: str = field(default_factory=lambda: _env("INSTITUTION_ID", "demo-institution"))
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", "sqlite:///./grasp.db"))
    # Secret used to pseudonymise learner identifiers (HMAC). Must be set in production.
    pseudonym_key: str = field(default_factory=lambda: _env("PSEUDONYM_KEY", "dev-only-change-me"))
    # Salt for holdout randomisation. Fixed per pilot so assignment is stable and auditable.
    randomization_salt: str = field(default_factory=lambda: _env("RANDOMIZATION_SALT", "grasp-pilot-1"))
    holdout_fraction: float = field(default_factory=lambda: float(_env("HOLDOUT_FRACTION", "0.10")))
    # Raw events older than this are deleted; derived features are kept.
    raw_retention_days: int = field(default_factory=lambda: int(_env("RAW_RETENTION_DAYS", "180")))
    # "anthropic" for the real tutor, "scripted" for an offline deterministic stand-in.
    llm_provider: str = field(default_factory=lambda: _env("LLM_PROVIDER", "scripted"))
    llm_model: str = field(default_factory=lambda: _env("LLM_MODEL", "claude-opus-5-5"))
    tutor_sessions_per_day: int = field(default_factory=lambda: int(_env("TUTOR_SESSIONS_PER_DAY", "200")))
    mentor_calls_per_week: int = field(default_factory=lambda: int(_env("MENTOR_CALLS_PER_WEEK", "40")))
    lti_issuer: str = field(default_factory=lambda: _env("LTI_ISSUER", ""))
    lti_client_id: str = field(default_factory=lambda: _env("LTI_CLIENT_ID", ""))
    lti_jwks_url: str = field(default_factory=lambda: _env("LTI_JWKS_URL", ""))
    lti_auth_login_url: str = field(default_factory=lambda: _env("LTI_AUTH_LOGIN_URL", ""))
    lti_redirect_uri: str = field(default_factory=lambda: _env("LTI_REDIRECT_URI", "http://localhost:8000/lti/launch"))
    # PEM file with the tool's LTI signing key. Unset: one key is generated and kept in the database.
    lti_private_key_file: str = field(default_factory=lambda: _env("LTI_PRIVATE_KEY_FILE", ""))
    # How often the API process runs the retention purge in the background. 0 disables it (run
    # `grasp retention` from cron instead).
    retention_interval_hours: float = field(default_factory=lambda: float(_env("RETENTION_INTERVAL_HOURS", "24")))
    # Bearer token required on write APIs. Empty disables auth (local development only).
    api_token: str = field(default_factory=lambda: _env("API_TOKEN", ""))
    # Origins allowed to call the API from a browser: the dashboard dev server and LMS pages that
    # embed the SDK. Comma-separated.
    cors_origins: str = field(default_factory=lambda: _env("CORS_ORIGINS", "http://localhost:5173"))


def get_settings() -> Settings:
    return Settings()
