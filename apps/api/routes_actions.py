"""Authentication, approval, rejection, verified ERPNext draft creation, and export routes."""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from apps.api.auth import create_access_token, get_settings, require_approver, require_user, verify_password
from apps.api.invoice_helpers import check_approval_blockers, invoice_row_to_export_record
from apps.api.schemas import ApproveRequest, BatchExportRequest, LoginRequest, RejectRequest, RematchRequest
from domain.config import RuntimeSettings
from integrations.erpnext import ErpIntegrationError, ErpNextClient
from integrations.exporter import export_invoice_json, export_invoices_excel
from workers.db import get_conn
from workers.matching_db import check_duplicate_invoice, run_db_three_way_match

router = APIRouter(prefix="/api", tags=["actions"])


@router.post("/auth/login")
def login(body: LoginRequest, settings: RuntimeSettings = Depends(get_settings)) -> dict[str, Any]:
    with get_conn(settings) as conn:
        user = conn.execute("SELECT username, password_hash, role FROM users WHERE username = %s", (body.username,)).fetchone()
    if not user or not verify_password(body.password, str(user["password_hash"])):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = create_access_token(str(user["username"]), str(user["role"]), settings)
    return {"access_token": token, "token_type": "bearer", "username": user["username"], "role": user["role"]}


@router.post("/invoices/{invoice_id}/approve")
def approve_invoice(
    invoice_id: int,
    body: ApproveRequest,
    user: dict[str, Any] = Depends(require_approver),
    settings: RuntimeSettings = Depends(get_settings),
) -> dict[str, Any]:
    with get_conn(settings) as conn:
        cur = conn.execute("SELECT * FROM invoices WHERE id = %s FOR UPDATE", (invoice_id,)).fetchone()
        if not cur:
            raise HTTPException(status_code=404, detail="Invoice not found")
        if int(cur["version"]) != body.expected_version:
            raise HTTPException(status_code=409, detail="Optimistic lock conflict; refresh invoice")
        if str(cur["status"]) not in ("needs_review", "ready_for_approval"):
            raise HTTPException(status_code=409, detail=f"Cannot approve invoice in status '{cur['status']}'")
        blockers = check_approval_blockers(dict(cur))
        if blockers:
            raise HTTPException(status_code=409, detail=f"Approval blocked by business errors: {', '.join(blockers)}")
        conn.execute(
            "UPDATE invoices SET status = 'approved', approved_by = %s, approved_at = NOW(), "
            "version = version + 1, updated_at = NOW() WHERE id = %s",
            (str(user["sub"]), invoice_id),
        )
        conn.execute(
            "INSERT INTO audit_events (invoice_id, actor, action, reason, old_value_json, new_value_json, schema_version) "
            "VALUES (%s, %s, 'approved', %s, %s::jsonb, %s::jsonb, '2.0.0')",
            (invoice_id, str(user["sub"]), body.reason, json.dumps({"status": cur["status"], "version": cur["version"]}), json.dumps({"status": "approved", "version": body.expected_version + 1})),
        )
        conn.commit()
    return {"invoice_id": invoice_id, "status": "approved", "version": body.expected_version + 1}


@router.post("/invoices/{invoice_id}/reject")
def reject_invoice(
    invoice_id: int,
    body: RejectRequest,
    user: dict[str, Any] = Depends(require_approver),
    settings: RuntimeSettings = Depends(get_settings),
) -> dict[str, Any]:
    with get_conn(settings) as conn:
        cur = conn.execute("SELECT id, status, version FROM invoices WHERE id = %s FOR UPDATE", (invoice_id,)).fetchone()
        if not cur:
            raise HTTPException(status_code=404, detail="Invoice not found")
        if int(cur["version"]) != body.expected_version:
            raise HTTPException(status_code=409, detail="Optimistic lock conflict; refresh invoice")
        if str(cur["status"]) == "draft_created":
            raise HTTPException(status_code=409, detail="Cannot reject invoice after ERPNext draft is created")
        conn.execute(
            "UPDATE invoices SET status = 'rejected', rejected_by = %s, rejected_at = NOW(), "
            "rejection_reason = %s, auto_ready = FALSE, version = version + 1, updated_at = NOW() WHERE id = %s",
            (str(user["sub"]), body.reason, invoice_id),
        )
        conn.execute(
            "INSERT INTO audit_events (invoice_id, actor, action, reason, old_value_json, new_value_json, schema_version) "
            "VALUES (%s, %s, 'rejected', %s, %s::jsonb, %s::jsonb, '2.0.0')",
            (invoice_id, str(user["sub"]), body.reason, json.dumps({"status": cur["status"], "version": cur["version"]}), json.dumps({"status": "rejected", "version": body.expected_version + 1})),
        )
        conn.commit()
    return {"invoice_id": invoice_id, "status": "rejected", "version": body.expected_version + 1}


@router.post("/invoices/{invoice_id}/create-erp-draft")
def create_erp_draft(
    invoice_id: int,
    user: dict[str, Any] = Depends(require_approver),
    settings: RuntimeSettings = Depends(get_settings),
) -> dict[str, Any]:
    try:
        erp = ErpNextClient(settings)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=f"ERPNext unavailable (no mock fallback): {exc}") from exc

    with get_conn(settings) as conn:
        inv = conn.execute("SELECT * FROM invoices WHERE id = %s FOR UPDATE", (invoice_id,)).fetchone()
        if not inv:
            raise HTTPException(status_code=404, detail="Invoice not found")
        if str(inv["status"]) != "approved":
            raise HTTPException(status_code=409, detail="Human approval required before ERPNext draft creation")
        ext_ref = str(inv["document_id"])
        extracted = inv["extracted_json"] or {}
        items = []
        for ln in extracted.get("line_items", []):
            item_row: dict[str, Any] = {
                "item_code": (ln.get("sku") or {}).get("normalized"),
                "qty": str((ln.get("quantity") or {}).get("normalized") or "0"),
                "rate": str((ln.get("unit_price") or {}).get("normalized") or "0"),
            }
            for link_key in ("purchase_order", "po_detail", "purchase_receipt", "pr_detail"):
                if ln.get(link_key):
                    item_row[link_key] = str(ln[link_key])
            items.append(item_row)
        payload: dict[str, Any] = {
            "supplier": str(inv["seller_name"] or ""),
            "bill_date": str(inv["invoice_date"] or ""),
            "currency": str(inv["currency"] or "VND"),
            "items": items,
        }
        tax_raw = inv.get("total_tax_amount")
        if tax_raw is not None and Decimal(str(tax_raw)) > Decimal("0"):
            tax_acct = erp.lookup_tax_account()
            if tax_acct:
                payload["taxes"] = [{
                    "charge_type": "Actual",
                    "account_head": tax_acct,
                    "description": "VAT (from invoice)",
                    "tax_amount": str(tax_raw),
                }]
        try:
            draft = erp.create_draft_purchase_invoice(payload, external_ref=ext_ref)
            persisted = erp.fetch_purchase_invoice(draft.draft_id)
        except ErpIntegrationError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        docstatus = int(persisted.get("docstatus", -1))
        if docstatus != 0:
            raise HTTPException(status_code=502, detail=f"ERPNext draft docstatus expected 0, got {docstatus}")
        snap = {"name": persisted.get("name"), "supplier": persisted.get("supplier"), "docstatus": docstatus, "grand_total": persisted.get("grand_total"), "items": len(persisted.get("items") or [])}
        snap_sha = hashlib.sha256(json.dumps(snap, sort_keys=True, default=str).encode("utf-8")).hexdigest()
        conn.execute(
            "UPDATE invoices SET status = 'draft_created', erp_draft_id = %s, erp_snapshot_sha256 = %s, version = version + 1, updated_at = NOW() WHERE id = %s",
            (draft.draft_id, snap_sha, invoice_id),
        )
        conn.execute(
            "INSERT INTO audit_events (invoice_id, actor, action, new_value_json, schema_version) "
            "VALUES (%s, %s, 'erp_draft_created', %s::jsonb, '2.0.0')",
            (invoice_id, str(user["sub"]), json.dumps({"erp_draft_id": draft.draft_id, "already_existed": draft.already_existed, "verified_readback": snap, "snapshot_sha256": snap_sha}, default=str)),
        )
        conn.commit()
    return {"invoice_id": invoice_id, "erp_draft_id": draft.draft_id, "already_existed": draft.already_existed, "docstatus": docstatus, "verified_snapshot": snap}


@router.get("/invoices/{invoice_id}/export")
def export_invoice(
    invoice_id: int,
    fmt: str = Query(default="json", pattern="^(json|xlsx)$"),
    user: dict[str, Any] = Depends(require_user),
    settings: RuntimeSettings = Depends(get_settings),
) -> Response:
    _ = user
    with get_conn(settings) as conn:
        inv = conn.execute("SELECT * FROM invoices WHERE id = %s", (invoice_id,)).fetchone()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    record = invoice_row_to_export_record(dict(inv))
    if fmt == "xlsx":
        return Response(content=export_invoices_excel([record]), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="{inv["document_id"]}.xlsx"'})
    return Response(content=export_invoice_json(record), media_type="application/json", headers={"Content-Disposition": f'attachment; filename="{inv["document_id"]}.json"'})


@router.post("/invoices/export-batch")
def export_invoices_batch(
    body: BatchExportRequest,
    user: dict[str, Any] = Depends(require_user),
    settings: RuntimeSettings = Depends(get_settings),
) -> Response:
    """Export selected invoices into a single multi-row Excel ledger workbook."""
    _ = user
    with get_conn(settings) as conn:
        rows = conn.execute("SELECT * FROM invoices WHERE id = ANY(%s) ORDER BY id DESC", (body.invoice_ids,)).fetchall()
    if not rows:
        raise HTTPException(status_code=404, detail="No matching invoices found")
    records = [invoice_row_to_export_record(dict(r)) for r in rows]
    return Response(
        content=export_invoices_excel(records),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="vietpayable-batch.xlsx"'},
    )


@router.post("/invoices/{invoice_id}/rematch")
def rematch_invoice(
    invoice_id: int,
    body: RematchRequest,
    user: dict[str, Any] = Depends(require_user),
    settings: RuntimeSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Re-run real PostgreSQL 3-way PO/GR matching after human edit or PO selection."""
    with get_conn(settings) as conn:
        cur = conn.execute("SELECT * FROM invoices WHERE id = %s FOR UPDATE", (invoice_id,)).fetchone()
        if not cur:
            raise HTTPException(status_code=404, detail="Invoice not found")
        if int(cur["version"]) != body.expected_version:
            raise HTTPException(status_code=409, detail="Optimistic lock conflict; refresh invoice")
        if str(cur["status"]) == "draft_created":
            raise HTTPException(status_code=409, detail="Cannot rematch after ERPNext draft is created")
        ext = dict(cur["extracted_json"] or {})
        po_ref = body.po_reference.strip() if body.po_reference is not None else cur["po_reference"]
        if body.po_reference is not None:
            ext["po_reference"] = {**(ext.get("po_reference") or {}), "normalized": po_ref or None, "source": "user_corrected"}
        for hdr in ("seller_tax_id", "invoice_series", "invoice_number", "total_amount", "subtotal_amount", "total_tax_amount"):
            if cur[hdr] is not None:
                ext[hdr] = {**(ext.get(hdr) or {}), "normalized": str(cur[hdr])}
        dup = check_duplicate_invoice(conn, invoice_id, cur["seller_tax_id"], cur["invoice_series"], cur["invoice_number"])
        comp_total = sum((Decimal(str((ln.get("line_amount") or {}).get("normalized") or "0")) for ln in ext.get("line_items") or []), Decimal("0")) + Decimal(str(cur["total_tax_amount"] or "0"))
        match_status, match_codes, match_detail, _ = run_db_three_way_match(conn, dict(cur), ext, comp_total, dup)
        existing_reasons = [c for c in (cur["reason_codes_json"] or []) if c in ("HUMAN_REVIEW_VLM_ROUTE", "XML_SIGNATURE_UNVERIFIED")]
        merged_reasons = sorted(set(existing_reasons + match_codes))
        conn.execute(
            "UPDATE invoices SET po_reference = %s, extracted_json = %s::jsonb, match_status = %s, "
            "match_json = %s::jsonb, reason_codes_json = %s::jsonb, version = version + 1, updated_at = NOW() WHERE id = %s",
            (po_ref or None, json.dumps(ext, ensure_ascii=False), match_status, json.dumps(match_detail, ensure_ascii=False), json.dumps(merged_reasons), invoice_id),
        )
        conn.execute(
            "INSERT INTO audit_events (invoice_id, actor, action, reason, new_value_json, schema_version) "
            "VALUES (%s, %s, 'rematched', %s, %s::jsonb, '2.0.0')",
            (invoice_id, str(user["sub"]), f"Re-matched with PO {po_ref or 'none'}", json.dumps({"match_status": match_status, "reason_codes": merged_reasons})),
        )
        conn.commit()
    return {"invoice_id": invoice_id, "version": body.expected_version + 1, "match_status": match_status, "reason_codes": merged_reasons}
