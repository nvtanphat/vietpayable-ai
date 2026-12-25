"""Real ERPNext v15 E2E verification suite (XML -> 3-way match -> draft -> DB -> 503)."""

from __future__ import annotations

import hashlib
import socket
import subprocess
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
from fastapi import HTTPException

from apps.api.routes_actions import create_erp_draft
from domain.config import RuntimeSettings
from domain.financial import verify_invoice_arithmetic
from domain.xml_parser import parse_invoice_xml
from integrations.erpnext import ErpNextClient
from reconciliation.three_way_match import (
    GoodsReceiptLine,
    InvoiceMatchInput,
    InvoiceMatchLine,
    PurchaseOrderLine,
    match_invoice,
)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _build_xml(seed: dict[str, Any]) -> bytes:
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><HDon xmlns="urn:vietpayable:synthetic-einvoice:2.1.1"><DLHDon>'
        f'<TTChung><PBan>2.1.1</PBan><KHMSHDon>1</KHMSHDon><KHHDon>C26TAA</KHHDon><SHDon>0000901</SHDon>'
        f'<NLap>2026-06-15</NLap><DVTTe>VND</DVTTe><SoPO>{seed["po"]}</SoPO></TTChung>'
        f'<NDHDon><NBan><Ten>{seed["supplier"]}</Ten><MST>9999000078</MST></NBan>'
        f'<NMua><Ten>{seed["company"]}</Ten><MST>9998000001</MST></NMua>'
        f'<DSHHDVu><HHDVu><STT>1</STT><MHHDVu>{seed["item_code"]}</MHHDVu><THHDVu>Vong bi 6205</THHDVu>'
        f'<DVTinh>Nos</DVTinh><SLuong>90</SLuong><DGia>150000</DGia><TLCKhau>0</TLCKhau><STCKhau>0</STCKhau>'
        f'<ThTien>13500000</ThTien><TSuat>0.08</TSuat></HHDVu></DSHHDVu>'
        f'<TToan><TgTCThue>13500000</TgTCThue><TgTThue>1080000</TgTThue><TgTTTBSo>14580000</TgTTTBSo></TToan>'
        f'</NDHDon></DLHDon></HDon>'
    ).encode("utf-8")


def run_erpnext_e2e_checks(
    seed: dict[str, Any],
    base_url: str,
    bench_dir: Path,
    site: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run full live ERPNext v15 draft creation, idempotency, DB, and fail-closed checks."""
    settings = RuntimeSettings(
        erpnext_base_url=base_url,
        erpnext_api_key=seed["api_key"],
        erpnext_api_secret=seed["api_secret"],
        erpnext_company=seed["company"],
    )
    client = ErpNextClient(settings)
    po_live = client.fetch_po_and_receipt_state(seed["po"])
    with httpx.Client(timeout=20, headers=client.headers) as hc:
        pr_live = hc.get(f"{client.base_url}/api/resource/Purchase Receipt/{seed['pr']}").json()["data"]

    xml_bytes = _build_xml(seed)
    doc = parse_invoice_xml(xml_bytes, document_id="VP-E2E-ERP-0001")
    fin = verify_invoice_arithmetic(doc)
    po_item, pr_item = po_live["items"][0], pr_live["items"][0]
    match = match_invoice(
        InvoiceMatchInput(
            doc.document_id,
            hashlib.sha256(xml_bytes).hexdigest(),
            "9999000078",
            [seed["po"]],
            [InvoiceMatchLine("1", seed["item_code"], "Vong bi 6205", "Nos", Decimal("90"), Decimal("150000"), Decimal("13500000"))],
            Decimal("14580000"),
            Decimal("14580000"),
        ),
        [PurchaseOrderLine(seed["po"], po_item["name"], "9999000078", po_item["item_code"], po_item["uom"], Decimal(str(po_item["qty"])), Decimal(str(po_item["rate"])))],
        [GoodsReceiptLine(seed["pr"], seed["po"], po_item["name"], pr_item["item_code"], pr_item["uom"], Decimal(str(pr_item["qty"])))],
        set(),
        set(),
    )
    payload = {
        "supplier": seed["supplier"],
        "bill_date": "2026-06-15",
        "posting_date": "2026-06-15",
        "set_posting_time": 1,
        "currency": "VND",
        "items": [{
            "item_code": seed["item_code"],
            "qty": 90,
            "rate": 150000,
            "purchase_order": seed["po"],
            "po_detail": seed["po_detail"],
            "purchase_receipt": seed["pr"],
            "pr_detail": seed["pr_detail"],
        }],
    }
    first = client.create_draft_purchase_invoice(payload, external_ref=doc.document_id)
    second = client.create_draft_purchase_invoice(payload, external_ref=doc.document_id)
    with httpx.Client(timeout=20, headers=client.headers) as hc:
        draft_get = hc.get(f"{client.base_url}/api/resource/Purchase Invoice/{first.draft_id}").json()["data"]
    db_cmd = f"cd {bench_dir} && bench --site {site} mariadb -N -e \"SELECT COUNT(*), docstatus FROM \\`tabPurchase Invoice\\` WHERE bill_no='{doc.document_id}' GROUP BY docstatus;\""
    db_row = subprocess.run(["su", "-", "frappe", "-c", db_cmd], capture_output=True, text=True, timeout=30).stdout.strip()

    unreachable_ok = False
    try:
        ErpNextClient(RuntimeSettings(erpnext_base_url=f"http://127.0.0.1:{_free_port()}", erpnext_api_key="x", erpnext_api_secret="y", erpnext_timeout_seconds=2)).lookup_by_external_ref(doc.document_id)
    except Exception:
        unreachable_ok = True
    http_503_ok = False
    try:
        create_erp_draft(1, user={"sub": "admin", "role": "approver"}, settings=RuntimeSettings(erpnext_base_url="", erpnext_api_key="", erpnext_api_secret=""))
    except HTTPException as exc:
        http_503_ok = exc.status_code == 503

    passed = all([fin.valid, match.auto_ready, first.docstatus == 0, int(draft_get["docstatus"]) == 0, second.already_existed, first.draft_id == second.draft_id, db_row == "1\t0", unreachable_ok, http_503_ok])
    summary = {
        "status": "PASS" if passed else "FAIL",
        "po_live_name": po_live.get("name"),
        "pr_live_name": pr_live.get("name"),
        "xml_arithmetic_valid": fin.valid,
        "three_way_auto_ready": match.auto_ready,
        "three_way_reason_codes": match.reason_codes,
        "draft_id": first.draft_id,
        "draft_docstatus_create": first.docstatus,
        "draft_docstatus_get": int(draft_get["docstatus"]),
        "idempotent_second_already_existed": second.already_existed,
        "idempotent_same_draft_id": first.draft_id == second.draft_id,
        "mariadb_verify_count_docstatus": db_row,
        "fail_closed_unreachable_erp": unreachable_ok,
        "fastapi_http_503_fail_closed": http_503_ok,
    }
    evidence = {
        "po_summary": {k: po_live.get(k) for k in ("name", "supplier", "currency", "docstatus", "grand_total")},
        "pr_summary": {k: pr_live.get(k) for k in ("name", "supplier", "currency", "docstatus", "grand_total")},
        "draft_summary": {k: draft_get.get(k) for k in ("name", "supplier", "bill_no", "bill_date", "currency", "docstatus", "total", "grand_total", "items")},
    }
    return summary, evidence
