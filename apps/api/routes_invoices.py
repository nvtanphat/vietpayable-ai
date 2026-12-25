"""Invoice inbox, upload, file preview, retry, and audited field-edit routes."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile

from apps.api.auth import get_settings, require_user
from apps.api.schemas import FieldCorrectionRequest
from domain.config import RuntimeSettings, load_yaml
from integrations.storage import DocumentStorage
from workers.db import get_conn
from workers.jobs import enqueue_job

router = APIRouter(prefix="/api/invoices", tags=["invoices"])
_EDITABLE_COLUMNS = {
    "invoice_series",
    "invoice_number",
    "invoice_date",
    "seller_tax_id",
    "seller_name",
    "buyer_tax_id",
    "po_reference",
    "subtotal_amount",
    "total_tax_amount",
    "total_amount",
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
    for k in ("created_at", "updated_at", "approved_at"):
        if out.get(k) is not None:
            out[k] = out[k].isoformat()
    return out


@router.get("")
def list_invoices(
    user: dict[str, Any] = Depends(require_user),
    settings: RuntimeSettings = Depends(get_settings),
) -> list[dict[str, Any]]:
    _ = user
    with get_conn(settings) as conn:
        rows = conn.execute(
            "SELECT id, document_id, filename, route, status, version, invoice_number, "
            "seller_tax_id, total_amount, auto_ready, reason_codes_json AS reason_codes, "
            "erp_draft_id, created_at FROM invoices ORDER BY id DESC LIMIT 200"
        ).fetchall()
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
    storage = DocumentStorage(settings.storage_root)
    sha, rel_key = storage.put_bytes(data, filename)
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
            "VALUES (%s, %s, 'uploaded', %s::jsonb, '1.0.0')",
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
        page_count = len(pdf_doc)
        pdf_doc.close()
    inv["page_count"] = page_count
    return {
        "invoice": inv,
        "audit_events": [_row_to_dict(e) for e in events],
    }


@router.get("/{invoice_id}/file")
def get_invoice_file(
    invoice_id: int,
    user: dict[str, Any] = Depends(require_user),
    settings: RuntimeSettings = Depends(get_settings),
) -> Response:
    _ = user
    with get_conn(settings) as conn:
        row = conn.execute("SELECT storage_key, filename FROM invoices WHERE id = %s", (invoice_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Invoice not found")
    data = DocumentStorage(settings.storage_root).get_bytes(str(row["storage_key"]))
    ext = Path(str(row["filename"])).suffix.lower()
    media = {".pdf": "application/pdf", ".xml": "application/xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(ext, "application/octet-stream")
    return Response(content=data, media_type=media)


@router.get("/{invoice_id}/page-image")
def get_invoice_page_image(
    invoice_id: int,
    page: int = 1,
    user: dict[str, Any] = Depends(require_user),
    settings: RuntimeSettings = Depends(get_settings),
) -> Response:
    """Render a PDF/image invoice page to PNG via pypdfium2 (no PyMuPDF) for crisp UI preview."""
    from io import BytesIO

    _ = user
    with get_conn(settings) as conn:
        row = conn.execute("SELECT storage_key, filename FROM invoices WHERE id = %s", (invoice_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Invoice not found")
    data = DocumentStorage(settings.storage_root).get_bytes(str(row["storage_key"]))
    ext = Path(str(row["filename"])).suffix.lower()
    if ext in (".png", ".jpg", ".jpeg", ".webp"):
        media = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}[ext]
        return Response(content=data, media_type=media)
    if ext == ".pdf":
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(data)
        idx = max(0, min(len(doc) - 1, page - 1))
        pil = doc[idx].render(scale=1.6).to_pil()
        doc.close()
        buf = BytesIO()
        pil.save(buf, format="PNG")
        return Response(content=buf.getvalue(), media_type="image/png")
    raise HTTPException(status_code=415, detail="No raster preview for XML documents")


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
            "VALUES (%s, %s, 'retried', %s::jsonb, '1.0.0')",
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
        sets = ", ".join(f"{k} = %s" for k in body.updates)
        params: list[Any] = [body.updates[k] for k in body.updates]
        params.extend([invoice_id])
        conn.execute(f"UPDATE invoices SET {sets}, status = 'needs_review', version = version + 1, updated_at = NOW() WHERE id = %s", params)
        conn.execute(
            "INSERT INTO audit_events (invoice_id, actor, action, reason, old_value_json, new_value_json, schema_version) "
            "VALUES (%s, %s, 'user_corrected', %s, %s::jsonb, %s::jsonb, '1.0.0')",
            (invoice_id, str(user["sub"]), body.reason, json.dumps(old_vals), json.dumps(body.updates)),
        )
        conn.commit()
    return {"invoice_id": invoice_id, "version": body.expected_version + 1, "status": "needs_review"}
