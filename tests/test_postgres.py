"""Runs against a real PostgreSQL (TimescaleDB + pgvector) when GRASP_TEST_PG_URL is set, as in CI.

    GRASP_TEST_PG_URL=postgresql+psycopg://grasp:grasp@localhost:5432/grasp pytest tests/test_postgres.py
"""

import os
from datetime import datetime, timedelta, timezone

import pytest

URL = os.environ.get("GRASP_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set GRASP_TEST_PG_URL to run PostgreSQL tests")


def test_events_hypertable_and_roundtrip():
    from sqlalchemy import text

    from grasp.db import enable_timescale, events_frame, get_engine, session_factory
    from grasp.db.models import EventRow

    engine = get_engine(URL)
    assert enable_timescale(engine)          # idempotent second call
    with engine.connect() as c:
        assert c.execute(text("SELECT 1 FROM timescaledb_information.hypertables WHERE hypertable_name='events'")).first()
    S = session_factory(URL)
    t0 = datetime(2026, 1, 5, tzinfo=timezone.utc)
    with S() as s:
        s.add_all([EventRow(learner_id="pg-l1", course_id="pg-c", type="attempt", timestamp=t0 + timedelta(days=i),
                            skill_id="s", correct=bool(i % 2), extra={"k": i}) for i in range(3)])
        s.commit()
        df = events_frame(s, learner_id="pg-l1")
    assert len(df) >= 3 and set(df["extra"].map(lambda e: e.get("k"))) >= {0, 1, 2}


def test_pgvector_index():
    pytest.importorskip("pgvector")
    from grasp.deliver.tutor.retrieval import PgVectorIndex

    idx = PgVectorIndex(URL.replace("postgresql+psycopg://", "postgresql://"))
    idx.add("pg-test-course", "doc1", "To add fractions, first rewrite them with a common denominator.", "fractions", "Notes")
    idx.add("pg-test-course", "doc2", "Photosynthesis turns light into chemical energy.", "biology", "Notes")
    hits = idx.search("pg-test-course", "how do I add fractions", k=1)
    assert hits and "denominator" in hits[0][0].text
