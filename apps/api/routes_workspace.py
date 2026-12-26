"""Real PostgreSQL-backed overview, supplier directory, and audit log endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from apps.api.auth import get_settings, require_user
from domain.config import RuntimeSettings
from workers.db import get_conn

router = APIRouter(prefix="/api", tags=["workspace"])


@router.get("/overview")
def get_overview(
    user: dict[str, Any] = Depends(require_user),
    settings: RuntimeSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Return live SQL aggregates from PostgreSQL (zero hardcoded dashboard metrics)."""
    _ = user
    with get_conn(settings) as conn:
        tot_row = conn.execute(
            "SELECT COUNT(*) AS cnt, "
            "COALESCE(SUM(total_amount), 0) AS total_amt, "
            "COALESCE(SUM(CASE WHEN status IN ('needs_review', 'ready_for_approval') THEN total_amount ELSE 0 END), 0) AS pending_amt "
            "FROM invoices"
        ).fetchone()
        st_rows = conn.execute("SELECT status, COUNT(*) AS cnt FROM invoices GROUP BY status").fetchall()
        mt_rows = conn.execute("SELECT match_status, COUNT(*) AS cnt FROM invoices GROUP BY match_status").fetchall()
        po_cnt = conn.execute("SELECT COUNT(DISTINCT po_number) AS cnt FROM purchase_orders").fetchone()
        gr_cnt = conn.execute("SELECT COUNT(DISTINCT gr_number) AS cnt FROM goods_receipts").fetchone()
        recent_inv = conn.execute(
            "SELECT id, document_id, seller_name, invoice_number, total_amount, status, match_status, created_at "
            "FROM invoices ORDER BY id DESC LIMIT 6"
        ).fetchall()
        recent_ev = conn.execute(
            "SELECT ae.id, ae.invoice_id, i.document_id, ae.actor, ae.action, ae.reason, ae.created_at "
            "FROM audit_events ae JOIN invoices i ON i.id = ae.invoice_id "
            "ORDER BY ae.id DESC LIMIT 8"
        ).fetchall()

    return {
        "total_invoices": int((tot_row or {}).get("cnt") or 0),
        "total_amount": str((tot_row or {}).get("total_amt") or "0"),
        "pending_amount": str((tot_row or {}).get("pending_amt") or "0"),
        "po_count": int((po_cnt or {}).get("cnt") or 0),
        "gr_count": int((gr_cnt or {}).get("cnt") or 0),
        "by_status": {str(r["status"]): int(r["cnt"]) for r in st_rows},
        "by_match_status": {str(r["match_status"]): int(r["cnt"]) for r in mt_rows},
        "recent_invoices": [
            {
                "id": int(r["id"]),
                "document_id": str(r["document_id"]),
                "seller_name": r["seller_name"],
                "invoice_number": r["invoice_number"],
                "total_amount": str(r["total_amount"]) if r["total_amount"] is not None else None,
                "status": str(r["status"]),
                "match_status": str(r["match_status"]),
                "created_at": r["created_at"].isoformat() if r["created_at"] is not None else "",
            }
            for r in recent_inv
        ],
        "recent_events": [
            {
                "id": int(r["id"]),
                "invoice_id": int(r["invoice_id"]),
                "document_id": str(r["document_id"]),
                "actor": str(r["actor"]),
                "action": str(r["action"]),
                "reason": r["reason"],
                "created_at": r["created_at"].isoformat() if r["created_at"] is not None else "",
            }
            for r in recent_ev
        ],
    }


@router.get("/suppliers")
def list_suppliers(
    q: str | None = None,
    user: dict[str, Any] = Depends(require_user),
    settings: RuntimeSettings = Depends(get_settings),
) -> list[dict[str, Any]]:
    """Aggregate real suppliers across purchase_orders and invoices tables."""
    _ = user
    sql = """
        WITH po_agg AS (
            SELECT supplier_tax_id AS tax_id,
                   MAX(NULLIF(supplier_name, '')) AS name,
                   COUNT(DISTINCT po_number) AS po_count
            FROM purchase_orders
            WHERE supplier_tax_id IS NOT NULL AND supplier_tax_id <> ''
            GROUP BY supplier_tax_id
        ),
        inv_agg AS (
            SELECT seller_tax_id AS tax_id,
                   MAX(NULLIF(seller_name, '')) AS name,
                   COUNT(*) AS invoice_count,
                   COALESCE(SUM(total_amount), 0) AS total_invoiced
            FROM invoices
            WHERE seller_tax_id IS NOT NULL AND seller_tax_id <> ''
            GROUP BY seller_tax_id
        )
        SELECT COALESCE(p.tax_id, i.tax_id) AS tax_id,
               COALESCE(i.name, p.name, '') AS name,
               COALESCE(p.po_count, 0) AS po_count,
               COALESCE(i.invoice_count, 0) AS invoice_count,
               COALESCE(i.total_invoiced, 0) AS total_invoiced
        FROM po_agg p FULL OUTER JOIN inv_agg i ON p.tax_id = i.tax_id
    """
    params: list[Any] = []
    if q and q.strip():
        like = f"%{q.strip()}%"
        sql += " WHERE COALESCE(p.tax_id, i.tax_id) ILIKE %s OR COALESCE(i.name, p.name, '') ILIKE %s"
        params.extend([like, like])
    sql += " ORDER BY total_invoiced DESC, tax_id ASC LIMIT 300"
    with get_conn(settings) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [
        {
            "tax_id": str(r["tax_id"]),
            "name": str(r["name"] or ""),
            "po_count": int(r["po_count"]),
            "invoice_count": int(r["invoice_count"]),
            "total_invoiced": str(r["total_invoiced"]),
        }
        for r in rows
    ]


@router.get("/audit-logs")
def list_audit_logs(
    q: str | None = None,
    action: str | None = None,
    limit: int = 100,
    offset: int = 0,
    user: dict[str, Any] = Depends(require_user),
    settings: RuntimeSettings = Depends(get_settings),
) -> list[dict[str, Any]]:
    """Return global immutable audit trail across all invoices."""
    _ = user
    safe_limit = max(1, min(300, limit))
    safe_offset = max(0, offset)
    clauses: list[str] = []
    params: list[Any] = []
    if action and action.strip():
        clauses.append("ae.action = %s")
        params.append(action.strip())
    if q and q.strip():
        like = f"%{q.strip()}%"
        clauses.append("(i.document_id ILIKE %s OR ae.actor ILIKE %s OR ae.action ILIKE %s OR COALESCE(ae.reason,'') ILIKE %s)")
        params.extend([like, like, like, like])
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = (
        "SELECT ae.id, ae.invoice_id, i.document_id, ae.actor, ae.action, ae.reason, ae.created_at "
        f"FROM audit_events ae JOIN invoices i ON i.id = ae.invoice_id {where} "
        "ORDER BY ae.id DESC LIMIT %s OFFSET %s"
    )
    params.extend([safe_limit, safe_offset])
    with get_conn(settings) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [
        {
            "id": int(r["id"]),
            "invoice_id": int(r["invoice_id"]),
            "document_id": str(r["document_id"]),
            "actor": str(r["actor"]),
            "action": str(r["action"]),
            "reason": r["reason"],
            "created_at": r["created_at"].isoformat() if r["created_at"] is not None else "",
        }
        for r in rows
    ]
