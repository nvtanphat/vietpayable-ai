"""Durable PostgreSQL job queue, transactional outbox, and PO quantity reservations."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

import psycopg


def enqueue_job(
    conn: psycopg.Connection[dict[str, Any]],
    invoice_id: int,
    job_type: str,
    max_attempts: int = 3,
) -> int:
    """Insert a queued durable job and corresponding transactional outbox event."""
    row = conn.execute(
        "INSERT INTO jobs (invoice_id, job_type, status, max_attempts) "
        "VALUES (%s, %s, 'queued', %s) RETURNING id",
        (invoice_id, job_type, max_attempts),
    ).fetchone()
    assert row is not None
    job_id = int(row["id"])
    payload = json.dumps({"job_id": job_id, "invoice_id": invoice_id, "job_type": job_type})
    conn.execute(
        "INSERT INTO outbox_events (event_type, aggregate_id, payload_json) VALUES (%s, %s, %s::jsonb)",
        ("job.queued", str(invoice_id), payload),
    )
    return job_id


def claim_next_job(
    conn: psycopg.Connection[dict[str, Any]],
    worker_id: str,
    lease_seconds: int = 120,
) -> dict[str, Any] | None:
    """Atomically claim one queued or expired-lease job using SKIP LOCKED."""
    row = conn.execute(
        """
        WITH candidate AS (
            SELECT id FROM jobs
            WHERE (status = 'queued')
               OR (status = 'leased' AND lease_expires_at < NOW())
            ORDER BY id
            FOR UPDATE SKIP LOCKED
            LIMIT 1
        )
        UPDATE jobs j
        SET status = 'leased',
            lease_owner = %s,
            lease_expires_at = NOW() + make_interval(secs => %s),
            attempts = j.attempts + 1,
            updated_at = NOW()
        FROM candidate c
        WHERE j.id = c.id
        RETURNING j.*
        """,
        (worker_id, lease_seconds),
    ).fetchone()
    return dict(row) if row else None


def complete_job(conn: psycopg.Connection[dict[str, Any]], job_id: int) -> None:
    conn.execute(
        "UPDATE jobs SET status = 'done', lease_expires_at = NULL, updated_at = NOW() WHERE id = %s",
        (job_id,),
    )


def fail_job(conn: psycopg.Connection[dict[str, Any]], job_row: dict[str, Any], error: str) -> str:
    """Retry bounded times, then route exhausted jobs to dead_letter."""
    status = "dead_letter" if int(job_row["attempts"]) >= int(job_row["max_attempts"]) else "queued"
    conn.execute(
        "UPDATE jobs SET status = %s, last_error = %s, lease_owner = NULL, lease_expires_at = NULL, updated_at = NOW() WHERE id = %s",
        (status, error[:1000], int(job_row["id"])),
    )
    return status


def reserve_po_quantity(
    conn: psycopg.Connection[dict[str, Any]],
    po_number: str,
    po_line_id: str,
    invoice_id: int,
    qty: Decimal,
    eligible_total: Decimal,
) -> bool:
    """Transactionally reserve PO line qty preventing concurrent over-allocation."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (po_line_id,))
    row = conn.execute(
        "SELECT COALESCE(SUM(reserved_qty), 0) AS used FROM po_reservations "
        "WHERE po_line_id = %s AND status = 'active' AND invoice_id <> %s",
        (po_line_id, invoice_id),
    ).fetchone()
    already_used = Decimal(str(row["used"])) if row else Decimal("0")
    if already_used + qty > eligible_total:
        return False
    conn.execute(
        """
        INSERT INTO po_reservations (po_number, po_line_id, invoice_id, reserved_qty, status)
        VALUES (%s, %s, %s, %s, 'active')
        ON CONFLICT (po_line_id, invoice_id)
        DO UPDATE SET reserved_qty = EXCLUDED.reserved_qty, status = 'active'
        """,
        (po_number, po_line_id, invoice_id, qty),
    )
    return True


def release_invoice_reservations(conn: psycopg.Connection[dict[str, Any]], invoice_id: int) -> None:
    conn.execute(
        "UPDATE po_reservations SET status = 'released' WHERE invoice_id = %s AND status = 'active'",
        (invoice_id,),
    )
