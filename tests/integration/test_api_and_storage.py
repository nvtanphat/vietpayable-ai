"""Unit tests for document storage traversal defense, auth helpers, and export integrity."""

from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import load_workbook

from fastapi import HTTPException

from apps.api.auth import (
    create_access_token,
    decode_access_token,
    hash_password,
    require_approver,
    verify_password,
)
from domain.config import RuntimeSettings
from integrations.exporter import export_invoices_excel
from integrations.storage import DocumentStorage


def test_storage_roundtrip_and_blocks_traversal(tmp_path: Path) -> None:
    store = DocumentStorage(tmp_path)
    sha, rel = store.put_bytes(b"invoice-bytes", "../evil/inv.xml")
    assert len(sha) == 64
    assert store.get_bytes(rel) == b"invoice-bytes"
    with pytest.raises(ValueError):
        store.get_bytes("../../etc/passwd")
    sibling = tmp_path.parent / f"{tmp_path.name}_sibling" / "secret.txt"
    with pytest.raises(ValueError):
        store.get_bytes(f"../{sibling.parent.name}/{sibling.name}")


def test_password_hash_and_signed_token() -> None:
    hashed = hash_password("StrongPass!123")
    assert verify_password("StrongPass!123", hashed) is True
    assert verify_password("wrong", hashed) is False
    settings = RuntimeSettings(auth_secret="0123456789abcdef0123456789abcdef")
    token = create_access_token("reviewer1", "reviewer", settings)
    payload = decode_access_token(token, settings)
    assert payload["sub"] == "reviewer1"
    assert payload["role"] == "reviewer"
    with pytest.raises(HTTPException) as exc_sig:
        decode_access_token(token[:-2] + ("aa" if token[-2:] != "aa" else "bb"), settings)
    assert exc_sig.value.status_code == 401
    with pytest.raises(HTTPException) as exc_role:
        require_approver(payload)
    assert exc_role.value.status_code == 403
    assert require_approver({"sub": "approver1", "role": "approver"})["role"] == "approver"


def test_erpnext_client_wraps_transport_errors() -> None:
    import socket

    from integrations.erpnext import ErpIntegrationError, ErpNextClient

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        dead_port = s.getsockname()[1]
    client = ErpNextClient(RuntimeSettings(
        erpnext_base_url=f"http://127.0.0.1:{dead_port}",
        erpnext_api_key="test-key",
        erpnext_api_secret="test-secret",
        erpnext_timeout_seconds=1.0,
    ))
    with pytest.raises(ErpIntegrationError, match="transport error"):
        client.lookup_by_external_ref("INV-TEST-001")


def test_excel_export_preserves_leading_zeros() -> None:
    xlsx_bytes = export_invoices_excel([
        {
            "document_id": "INV-001",
            "invoice_series": "C26TAA",
            "invoice_number": "0000042",
            "invoice_date": "2026-06-15",
            "seller_tax_id": "0102030405",
            "seller_name": "Cong ty Mau",
            "po_reference": "PO-00012",
            "currency": "VND",
            "subtotal_amount": "1500000",
            "total_tax_amount": "120000",
            "total_amount": "1620000",
            "status": "approved",
            "erp_draft_id": "",
            "reason_codes": [],
            "line_items": [],
        }
    ])
    wb = load_workbook(BytesIO(xlsx_bytes))
    ws = wb["Invoices"]
    assert ws.cell(row=2, column=3).value == "0000042"
    assert ws.cell(row=2, column=5).value == "0102030405"
    assert ws.cell(row=2, column=3).number_format == "@"
