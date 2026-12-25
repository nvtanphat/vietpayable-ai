"""PostgreSQL connection and migration helpers (no SQLite fallback)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

from domain.config import RuntimeSettings, repo_root


@contextmanager
def get_conn(settings: RuntimeSettings) -> Iterator[psycopg.Connection[dict[str, Any]]]:
    """Open a PostgreSQL connection with dict rows, failing closed if unconfigured."""
    dsn = settings.require_database()
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        yield conn


def apply_migrations(settings: RuntimeSettings) -> list[str]:
    """Apply ordered SQL migrations under infra/migrations/ idempotently."""
    mig_dir: Path = repo_root() / "infra" / "migrations"
    sql_files = sorted(mig_dir.glob("*.sql"))
    applied: list[str] = []
    with get_conn(settings) as conn:
        for mf in sql_files:
            conn.execute(mf.read_text(encoding="utf-8"))
            applied.append(mf.name)
        conn.commit()
    return applied
