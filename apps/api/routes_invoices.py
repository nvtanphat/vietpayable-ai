"""Invoice inbox, search/filter, upload, detail, retry, and audited field-edit routes."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from apps.api.auth import get_settings, require_user
from apps.api.invoice_helpers import merge_line_item_edits, resolve_sort_sql
from apps.api.schemas import FieldCorrectionRequest
from domain.config import RuntimeSettings, load_yaml
from integrations.storage import DocumentStorage
from workers.db import get_conn
from workers.jobs import enqueue_job

router = APIRouter(prefix="/api/invoices", tags=["invoices"])
_EDITABLE_COLUMNS = {
    "invoice_series", "invoice_number", "invoice_date", "seller_tax_id", "seller_name",
    "buyer_tax_id", "po_reference", "subtotal_amount", "total_tax_amount", "total_amount",
}


def _detect_route(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext == ".xml":
        return "xml"
    if ext == ".pdf":
        return "digital_pdf"
    if ext in (".png", ".jpg", ".jpeg", ".webp"):
        return "photo"
    raise HTTPException(status_code=400, detail=f"Unsupported file extension: {ext}")


def _row_to_dict(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    for k in ("subtotal_amount", "total_tax_amount", "total_amount"):
        if out.get(k) is not None:
            out[k] = str(out[k])
    for k in ("created_at", "updated_at", "approved_at", "rejected_at"):
        if out.get(k) is not None:
            out[k] = out[k].isoformat()
    return out


@router.get("")
def list_invoices(
    q: str | None = None,
    status: str | None = None,
    route: str | None = None,
    exception: str | None = None,
    sort: str | None = None,
    limit: int = 50,
    offset: int = 0,
    user: dict[str, Any] = Depends(require_user),
    settings: RuntimeSettings = Depends(get_settings),
) -> list[dict[str, Any]]:
    _ = user
    safe_limit = max(1, min(200, limit))
    safe_offset = max(0, offset)
    order_sql = resolve_sort_sql(sort)
    clauses: list[str] = []
    params: list[Any] = []
    if q and q.strip():
        like = f"%{q.strip()}%"
        clauses.append(
            "(document_id ILIKE %s OR filename ILIKE %s OR COALESCE(invoice_number,'') ILIKE %s "
            "OR COALESCE(seller_name,'') ILIKE %s OR COALESCE(seller_tax_id,'') ILIKE %s OR COALESCE(po_reference,'') ILIKE %s)"
        )
        params.extend([like, like, like, like, like, like])
    if status and status.strip():
        clauses.append("status = %s")
        params.append(status.strip())
    if route and route.strip():
        clauses.append("route = %s")
        params.append(route.strip())
    if exception and exception.strip():
        clauses.append("reason_codes_json ? %s")
        params.append(exception.strip())
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = (
        "SELECT id, document_id, filename, route, status, version, invoice_number, "
        "seller_tax_id, seller_name, po_reference, total_amount, auto_ready, match_status, "
        "reliability_score, reliability_kind, reason_codes_json AS reason_codes, "
        f"erp_draft_id, created_at FROM invoices {where} ORDER BY {order_sql} LIMIT %s OFFSET %s"
    )
    params.extend([safe_limit, safe_offset])
    with get_conn(settings) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_dict(r) for r in rows]


@router.post("/upload", status_code=201)
async def upload_invoice(
    file: UploadFile = File(...),
    user: dict[str, Any] = Depends(require_user),
    settings: RuntimeSettings = Depends(get_settings),
) -> dict[str, Any]:
    sec = load_yaml("configs/matching_policy.yaml")["security"]
    filename = file.filename or "invoice.bin"
    ext = Path(filename).suffix.lower()
    if ext not in sec["allowed_extensions"]:
        raise HTTPException(status_code=400, detail=f"Disallowed file type: {ext}")
    data = await file.read()
    if not data or len(data) > min(settings.max_upload_bytes, int(sec["max_upload_bytes"])):
        raise HTTPException(status_code=413, detail="Upload empty or exceeds size limit")

    route = _detect_route(filename)
    sha, rel_key = DocumentStorage(settings.storage_root).put_bytes(data, filename)
    doc_id = f"INV-{uuid.uuid4().hex[:10].upper()}"
    with get_conn(settings) as conn:
        dup = conn.execute("SELECT id, document_id FROM invoices WHERE content_sha256 = %s", (sha,)).fetchone()
        if dup:
            raise HTTPException(status_code=409, detail=f"Duplicate document: {dup['document_id']}")
        row = conn.execute(
            "INSERT INTO invoices (document_id, content_sha256, storage_key, filename, route, status) "
            "VALUES (%s, %s, %s, %s, %s, 'queued') RETURNING id, document_id, status, route, version",
            (doc_id, sha, rel_key, filename, route),
        ).fetchone()
        assert row is not None
        inv_id = int(row["id"])
        job_id = enqueue_job(conn, inv_id, "extract", int(sec["max_job_retries"]))
        conn.execute(
            "INSERT INTO audit_events (invoice_id, actor, action, new_value_json, schema_version) "
            "VALUES (%s, %s, 'uploaded', %s::jsonb, '2.0.0')",
            (inv_id, str(user["sub"]), json.dumps({"filename": filename, "sha256": sha, "job_id": job_id})),
        )
        conn.commit()
    return {**dict(row), "job_id": job_id}


@router.get("/{invoice_id}")
def get_invoice(
    invoice_id: int,
    user: dict[str, Any] = Depends(require_user),
    settings: RuntimeSettings = Depends(get_settings),
) -> dict[str, Any]:
    _ = user
    with get_conn(settings) as conn:
        row = conn.execute("SELECT * FROM invoices WHERE id = %s", (invoice_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Invoice not found")
        events = conn.execute(
            "SELECT id, actor, action, reason, old_value_json, new_value_json, created_at "
            "FROM audit_events WHERE invoice_id = %s ORDER BY id DESC LIMIT 100",
            (invoice_id,),
        ).fetchall()
    inv = _row_to_dict(row)
    inv["reason_codes"] = list(inv.pop("reason_codes_json", None) or [])
    page_count = 1
    if Path(str(inv["filename"])).suffix.lower() == ".pdf":
        import pypdfium2 as pdfium

        raw_pdf = DocumentStorage(settings.storage_root).get_bytes(str(inv["storage_key"]))
        pdf_doc = pdfium.PdfDocument(raw_pdf)
        try:
            page_count = len(pdf_doc)
        finally:
            pdf_doc.close()
    inv["page_count"] = page_count
    from apps.api.routes_invoice_files import PREVIEW_RENDER_SCALE

    inv["preview_scale"] = PREVIEW_RENDER_SCALE if Path(str(inv["filename"])).suffix.lower() == ".pdf" else 1.0
    return {"invoice": inv, "audit_events": [_row_to_dict(e) for e in events]}


@router.post("/{invoice_id}/retry")
def retry_invoice(
    invoice_id: int,
    user: dict[str, Any] = Depends(require_user),
    settings: RuntimeSettings = Depends(get_settings),
) -> dict[str, Any]:
    sec = load_yaml("configs/matching_policy.yaml")["security"]
    with get_conn(settings) as conn:
        row = conn.execute("SELECT id, status FROM invoices WHERE id = %s FOR UPDATE", (invoice_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Invoice not found")
        if str(row["status"]) == "draft_created":
            raise HTTPException(status_code=409, detail="Cannot retry after ERPNext draft is created")
        job_id = enqueue_job(conn, invoice_id, "extract", int(sec["max_job_retries"]))
        conn.execute("UPDATE invoices SET status = 'queued', version = version + 1, updated_at = NOW() WHERE id = %s", (invoice_id,))
        conn.execute(
            "INSERT INTO audit_events (invoice_id, actor, action, new_value_json, schema_version) "
            "VALUES (%s, %s, 'retried', %s::jsonb, '2.0.0')",
            (invoice_id, str(user["sub"]), json.dumps({"job_id": job_id})),
        )
        conn.commit()
    return {"invoice_id": invoice_id, "job_id": job_id, "status": "queued"}


@router.patch("/{invoice_id}/fields")
def correct_fields(
    invoice_id: int,
    body: FieldCorrectionRequest,
    user: dict[str, Any] = Depends(require_user),
    settings: RuntimeSettings = Depends(get_settings),
) -> dict[str, Any]:
    bad_keys = set(body.updates.keys()) - _EDITABLE_COLUMNS
    if bad_keys:
        raise HTTPException(status_code=400, detail=f"Non-editable fields: {sorted(bad_keys)}")
    with get_conn(settings) as conn:
        cur = conn.execute("SELECT * FROM invoices WHERE id = %s FOR UPDATE", (invoice_id,)).fetchone()
        if not cur:
            raise HTTPException(status_code=404, detail="Invoice not found")
        if int(cur["version"]) != body.expected_version:
            raise HTTPException(status_code=409, detail="Optimistic lock conflict; refresh invoice")
        if str(cur["status"]) == "draft_created":
            raise HTTPException(status_code=409, detail="Cannot edit fields after ERPNext draft is created")
        old_vals = {k: str(cur[k]) if cur[k] is not None else None for k in body.updates}
        new_vals: dict[str, Any] = dict(body.updates)
        set_parts = [f"{k} = %s" for k in body.updates]
        params: list[Any] = [body.updates[k] for k in body.updates]
        if body.line_items is not None:
            cur_ext = dict(cur["extracted_json"] or {})
            old_lines = list(cur_ext.get("line_items") or [])
            merged_lines, prev_lines = merge_line_item_edits(old_lines, body.line_items)
            cur_ext["line_items"] = merged_lines
            set_parts.append("extracted_json = %s::jsonb")
            params.append(json.dumps(cur_ext, ensure_ascii=False))
            old_vals["line_items_count"] = str(len(prev_lines))
            new_vals["line_items_count"] = str(len(merged_lines))
        # Clear stale ARITHMETIC_MISMATCH after user balances header totals (keep other warnings).
        from decimal import Decimal

        sub_v = body.updates.get("subtotal_amount", cur["subtotal_amount"])
        tax_v = body.updates.get("total_tax_amount", cur["total_tax_amount"])
        tot_v = body.updates.get("total_amount", cur["total_amount"])
        cur_codes = list(cur["reason_codes_json"] or [])
        if sub_v is not None and tax_v is not None and tot_v is not None:
            if abs((Decimal(str(sub_v)) + Decimal(str(tax_v))) - Decimal(str(tot_v))) <= Decimal("1"):
                cur_codes = [c for c in cur_codes if c != "ARITHMETIC_MISMATCH"]
            elif "ARITHMETIC_MISMATCH" not in cur_codes:
                cur_codes.append("ARITHMETIC_MISMATCH")
            set_parts.append("reason_codes_json = %s::jsonb")
            params.append(json.dumps(sorted(set(cur_codes))))
        set_sql = ", ".join(set_parts) + (", " if set_parts else "")
        params.append(invoice_id)
        # original_extracted_json stays untouched so original AI prediction vs human edit remain separated.
        conn.execute(f"UPDATE invoices SET {set_sql}status = 'needs_review', version = version + 1, updated_at = NOW() WHERE id = %s", params)
        conn.execute(
            "INSERT INTO audit_events (invoice_id, actor, action, reason, old_value_json, new_value_json, schema_version) "
            "VALUES (%s, %s, 'user_corrected', %s, %s::jsonb, %s::jsonb, '2.0.0')",
            (invoice_id, str(user["sub"]), body.reason, json.dumps(old_vals), json.dumps(new_vals)),
        )
        conn.commit()
    return {"invoice_id": invoice_id, "version": body.expected_version + 1, "status": "needs_review"}
