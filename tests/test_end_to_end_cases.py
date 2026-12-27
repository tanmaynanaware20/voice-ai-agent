"""End-to-end integration test running all 8 PDF test cases against live DBs."""

from __future__ import annotations

import pytest

from src.cli.run_test_cases import run_all_test_cases
from src.config import load_settings
from src.db.mongo_repo import MongoRepository
from src.db.postgres_repo import PostgresRepository


def _dbs_available() -> bool:
    settings = load_settings()
    try:
        pg_ok = PostgresRepository(settings.postgres_dsn).ping()
        mongo = MongoRepository(settings.mongo_uri, settings.mongo_db_name)
        try:
            mongo_ok = mongo.ping()
        finally:
            mongo.close()
        return pg_ok and mongo_ok
    except Exception:
        return False


@pytest.mark.skipif(not _dbs_available(), reason="PostgreSQL and/or MongoDB not reachable")
def test_all_8_assignment_cases_pass_end_to_end() -> None:
    use_offline = not load_settings().has_openrouter_key
    results = run_all_test_cases(offline_fallback=use_offline)
    assert len(results) == 8
    failures = [r for r in results if not r["passed"]]
    assert not failures, f"Failed cases: {failures}"
