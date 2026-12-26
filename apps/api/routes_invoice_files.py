"""Authenticated invoice file download and PDF/image page raster preview routes."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response

from apps.api.auth import get_settings, require_user
from domain.config import RuntimeSettings
from integrations.storage import DocumentStorage
from workers.db import get_conn

router = APIRouter(prefix="/api/invoices", tags=["invoice-files"])

PREVIEW_RENDER_SCALE = 1.6

_MEDIA_MAP = {
    ".pdf": "application/pdf",
    ".xml": "application/xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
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
    return Response(content=data, media_type=_MEDIA_MAP.get(ext, "application/octet-stream"))


@router.get("/{invoice_id}/page-image")
def get_invoice_page_image(
    invoice_id: int,
    page: int = 1,
    user: dict[str, Any] = Depends(require_user),
    settings: RuntimeSettings = Depends(get_settings),
) -> Response:
    """Render a PDF/image invoice page to PNG via pypdfium2 (no PyMuPDF) for UI preview."""
    _ = user
    with get_conn(settings) as conn:
        row = conn.execute("SELECT storage_key, filename FROM invoices WHERE id = %s", (invoice_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Invoice not found")
    data = DocumentStorage(settings.storage_root).get_bytes(str(row["storage_key"]))
    ext = Path(str(row["filename"])).suffix.lower()
    if ext in (".png", ".jpg", ".jpeg", ".webp"):
        return Response(content=data, media_type=_MEDIA_MAP[ext])
    if ext == ".pdf":
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(data)
        try:
            idx = max(0, min(len(doc) - 1, page - 1))
            pil = doc[idx].render(scale=PREVIEW_RENDER_SCALE).to_pil()
        finally:
            doc.close()
        buf = BytesIO()
        pil.save(buf, format="PNG")
        return Response(content=buf.getvalue(), media_type="image/png")
    raise HTTPException(status_code=415, detail="No raster preview for XML documents")
