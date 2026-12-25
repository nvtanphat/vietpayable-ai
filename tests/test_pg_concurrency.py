"""Integration tests against real PostgreSQL 16 (job queue, outbox, PO reservation safety)."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest

from domain.config import RuntimeSettings
from workers.db import apply_migrations, get_conn
from workers.jobs import (
    claim_next_job,
    complete_job,
    enqueue_job,
    fail_job,
    release_invoice_reservations,
    reserve_po_quantity,
)

pytestmark = pytest.mark.skipif(
    not os.environ.get("DATABASE_URL", "").startswith(("postgresql://", "postgres://")),
    reason="DATABASE_URL PostgreSQL instance required",
)


def _insert_dummy_invoice(settings: RuntimeSettings, doc_id: str) -> int:
    with get_conn(settings) as conn:
        row = conn.execute(
            "INSERT INTO invoices (document_id, content_sha256, storage_key, filename, route, status) "
            "VALUES (%s, %s, 'aa/test.xml', 'test.xml', 'xml', 'queued') "
            "ON CONFLICT (document_id) DO UPDATE SET status = 'queued' RETURNING id",
            (doc_id, f"sha-{doc_id}"),
        ).fetchone()
        assert row is not None
        conn.commit()
        return int(row["id"])


def test_durable_job_outbox_and_dead_letter() -> None:
    settings = RuntimeSettings()
    apply_migrations(settings)
    inv_id = _insert_dummy_invoice(settings, "PG-JOB-001")
    with get_conn(settings) as conn:
        conn.execute("DELETE FROM jobs WHERE invoice_id = %s", (inv_id,))
        jid = enqueue_job(conn, inv_id, "extract", max_attempts=2)
        outbox = conn.execute("SELECT count(*) AS c FROM outbox_events WHERE aggregate_id = %s", (str(inv_id),)).fetchone()
        assert outbox is not None and int(outbox["c"]) >= 1
        conn.commit()

        claimed1 = claim_next_job(conn, "w1", lease_seconds=60)
        assert claimed1 is not None and int(claimed1["id"]) == jid
        assert fail_job(conn, claimed1, "transient") == "queued"
        conn.commit()

        claimed2 = claim_next_job(conn, "w2", lease_seconds=60)
        assert claimed2 is not None and int(claimed2["attempts"]) == 2
        assert fail_job(conn, claimed2, "permanent") == "dead_letter"
        conn.commit()

        # Re-queue and complete cleanly
        conn.execute("UPDATE jobs SET status = 'queued', attempts = 0 WHERE id = %s", (jid,))
        conn.commit()
        claimed3 = claim_next_job(conn, "w3", lease_seconds=60)
        assert claimed3 is not None
        complete_job(conn, jid)
        conn.commit()


def test_concurrent_po_reservation_prevents_over_allocation() -> None:
    settings = RuntimeSettings()
    apply_migrations(settings)
    inv_a = _insert_dummy_invoice(settings, "PG-RES-A")
    inv_b = _insert_dummy_invoice(settings, "PG-RES-B")
    with get_conn(settings) as conn:
        release_invoice_reservations(conn, inv_a)
        release_invoice_reservations(conn, inv_b)
        conn.commit()

    def attempt(inv_id: int) -> bool:
        with get_conn(settings) as conn:
            ok = reserve_po_quantity(conn, "PO-CONC-1", "PO-CONC-1-1", inv_id, Decimal("60"), Decimal("100"))
            conn.commit()
            return ok

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, [inv_a, inv_b]))
    with get_conn(settings) as conn:
        conn.execute("DELETE FROM invoices WHERE document_id IN ('PG-JOB-001', 'PG-RES-A', 'PG-RES-B')")
        conn.commit()
    # Exactly one 60-unit reservation can fit inside 100 eligible units.
    assert sorted(results) == [False, True]
