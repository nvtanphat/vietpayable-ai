"""Procurement PO and Goods Receipt API routes for real DB-backed 3-way matching."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from apps.api.auth import get_settings, require_approver, require_user
from apps.api.schemas import GoodsReceiptLineIn, PurchaseOrderLineIn
from domain.config import RuntimeSettings
from workers.db import get_conn

router = APIRouter(prefix="/api/procurement", tags=["procurement"])


def _parse_dec(raw: str, name: str) -> Decimal:
    try:
        val = Decimal(raw)
    except InvalidOperation as exc:
        raise HTTPException(status_code=400, detail=f"Invalid decimal for {name}: {raw}") from exc
    if val < 0:
        raise HTTPException(status_code=400, detail=f"{name} must be non-negative")
    return val


@router.get("/pos")
def list_purchase_orders(
    q: str | None = None,
    supplier_tax_id: str | None = None,
    user: dict[str, Any] = Depends(require_user),
    settings: RuntimeSettings = Depends(get_settings),
) -> list[dict[str, Any]]:
    _ = user
    clauses: list[str] = []
    params: list[Any] = []
    if supplier_tax_id and supplier_tax_id.strip():
        clauses.append("supplier_tax_id = %s")
        params.append(supplier_tax_id.strip())
    if q and q.strip():
        like = f"%{q.strip()}%"
        clauses.append("(po_number ILIKE %s OR supplier_name ILIKE %s OR supplier_tax_id ILIKE %s OR sku ILIKE %s)")
        params.extend([like, like, like, like])
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with get_conn(settings) as conn:
        rows = conn.execute(f"SELECT * FROM purchase_orders {where} ORDER BY po_number, po_line_id LIMIT 500", params).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        for k in ("ordered_qty", "unit_price", "already_billed_qty"):
            item[k] = str(item[k])
        if item.get("created_at") is not None:
            item["created_at"] = item["created_at"].isoformat()
        out.append(item)
    return out


@router.get("/grs")
def list_goods_receipts(
    q: str | None = None,
    po_number: str | None = None,
    user: dict[str, Any] = Depends(require_user),
    settings: RuntimeSettings = Depends(get_settings),
) -> list[dict[str, Any]]:
    _ = user
    clauses: list[str] = []
    params: list[Any] = []
    if po_number and po_number.strip():
        clauses.append("po_number = %s")
        params.append(po_number.strip())
    if q and q.strip():
        like = f"%{q.strip()}%"
        clauses.append("(gr_number ILIKE %s OR po_number ILIKE %s OR sku ILIKE %s)")
        params.extend([like, like, like])
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with get_conn(settings) as conn:
        rows = conn.execute(f"SELECT * FROM goods_receipts {where} ORDER BY gr_number, po_line_id LIMIT 500", params).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["received_qty"] = str(item["received_qty"])
        if item.get("created_at") is not None:
            item["created_at"] = item["created_at"].isoformat()
        out.append(item)
    return out


@router.post("/pos", status_code=201)
def upsert_purchase_order_line(
    body: PurchaseOrderLineIn,
    user: dict[str, Any] = Depends(require_approver),
    settings: RuntimeSettings = Depends(get_settings),
) -> dict[str, Any]:
    _ = user
    o_qty = _parse_dec(body.ordered_qty, "ordered_qty")
    price = _parse_dec(body.unit_price, "unit_price")
    billed = _parse_dec(body.already_billed_qty, "already_billed_qty")
    with get_conn(settings) as conn:
        conn.execute(
            """
            INSERT INTO purchase_orders
                (po_number, po_line_id, supplier_tax_id, supplier_name, sku, uom, ordered_qty, unit_price, already_billed_qty)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (po_number, po_line_id) DO UPDATE SET
                supplier_tax_id = EXCLUDED.supplier_tax_id,
                supplier_name = EXCLUDED.supplier_name,
                sku = EXCLUDED.sku,
                uom = EXCLUDED.uom,
                ordered_qty = EXCLUDED.ordered_qty,
                unit_price = EXCLUDED.unit_price,
                already_billed_qty = EXCLUDED.already_billed_qty
            """,
            (body.po_number, body.po_line_id, body.supplier_tax_id, body.supplier_name, body.sku, body.uom, o_qty, price, billed),
        )
        conn.commit()
    return {"po_number": body.po_number, "po_line_id": body.po_line_id, "status": "saved"}


@router.post("/grs", status_code=201)
def upsert_goods_receipt_line(
    body: GoodsReceiptLineIn,
    user: dict[str, Any] = Depends(require_approver),
    settings: RuntimeSettings = Depends(get_settings),
) -> dict[str, Any]:
    _ = user
    r_qty = _parse_dec(body.received_qty, "received_qty")
    with get_conn(settings) as conn:
        conn.execute(
            """
            INSERT INTO goods_receipts (gr_number, po_number, po_line_id, sku, uom, received_qty)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (gr_number, po_line_id) DO UPDATE SET
                po_number = EXCLUDED.po_number,
                sku = EXCLUDED.sku,
                uom = EXCLUDED.uom,
                received_qty = EXCLUDED.received_qty
            """,
            (body.gr_number, body.po_number, body.po_line_id, body.sku, body.uom, r_qty),
        )
        conn.commit()
    return {"gr_number": body.gr_number, "po_line_id": body.po_line_id, "status": "saved"}
