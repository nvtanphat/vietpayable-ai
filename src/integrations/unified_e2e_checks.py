"""Playwright E2E checks for Vietnamese Enterprise Editorial UI and real photo-to-ERPNext flow."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import httpx

_STATUS_DONE = ("Cần rà soát", "Sẵn sàng duyệt", "Lỗi xử lý", "needs_review", "ready_for_approval", "failed")


def _wait_row_done(page: Any, match_text: str, max_iters: int = 120, sleep_s: float = 2.0) -> str:
    t0 = time.perf_counter()
    for _ in range(max_iters):
        time.sleep(sleep_s)
        refresh_btn = page.locator("button:has-text('Làm mới')")
        if refresh_btn.count() > 0 and not refresh_btn.first.is_disabled():
            refresh_btn.first.click()
            page.wait_for_selector("button:has-text('Làm mới'):not([disabled])", timeout=15000)
        row = page.locator("tbody tr", has_text=match_text)
        if row.count() > 0:
            txt = row.first.inner_text()
            if any(st in txt for st in _STATUS_DONE):
                elapsed = round(time.perf_counter() - t0, 1)
                return f"done_in_{elapsed}s: {txt.replace(chr(10), ' | ')[:180]}"
    return "timeout"


def _verify_api_security_and_workflows(
    base_url: str,
    pw: str,
    photo_id: int,
    xml_id: int,
    bad_id: int,
) -> dict[str, Any]:
    with httpx.Client(base_url=base_url, timeout=30) as hc:
        app_tok = hc.post("/api/auth/login", json={"username": "e2e_approver", "password": pw}).json()["access_token"]
        rev_tok = hc.post("/api/auth/login", json={"username": "e2e_reviewer", "password": pw}).json()["access_token"]
        ah = {"Authorization": f"Bearer {app_tok}"}
        rh = {"Authorization": f"Bearer {rev_tok}"}

        inv_photo = hc.get(f"/api/invoices/{photo_id}", headers=ah).json()["invoice"]
        pver = int(inv_photo["version"])
        r401 = hc.get("/api/invoices").status_code
        r403 = hc.post(f"/api/invoices/{photo_id}/approve", headers=rh, json={"expected_version": pver}).status_code
        r409_edit = hc.patch(f"/api/invoices/{photo_id}/fields", headers=ah, json={"expected_version": pver, "reason": "Locked check", "updates": {"invoice_number": "9999999"}})
        r409_retry = hc.post(f"/api/invoices/{photo_id}/retry", headers=ah).status_code
        exp_json = hc.get(f"/api/invoices/{photo_id}/export?fmt=json", headers=ah)
        exp_xlsx = hc.get(f"/api/invoices/{photo_id}/export?fmt=xlsx", headers=ah)
        search_hits = hc.get("/api/invoices?q=0002005&route=photo", headers=ah).json()

        bad_inv = hc.get(f"/api/invoices/{bad_id}", headers=ah).json()["invoice"]
        rej = hc.post(f"/api/invoices/{bad_id}/reject", headers=ah, json={"expected_version": int(bad_inv["version"]), "reason": "Sai số tổng cộng kiểm tra E2E"})

        xml_inv = hc.get(f"/api/invoices/{xml_id}", headers=ah).json()["invoice"]
        orig_num = ((xml_inv.get("original_extracted_json") or {}).get("invoice_number") or {}).get("normalized")
        corr = hc.patch(f"/api/invoices/{xml_id}/fields", headers=ah, json={"expected_version": int(xml_inv["version"]), "reason": "Kiểm tra giữ giá trị gốc", "updates": {"po_reference": "PO-CORRECTED"}})
        xml_after = hc.get(f"/api/invoices/{xml_id}", headers=ah).json()["invoice"]
        orig_kept = ((xml_after.get("original_extracted_json") or {}).get("invoice_number") or {}).get("normalized") == orig_num and xml_after.get("po_reference") == "PO-CORRECTED"

    return {
        "unauth_401": r401 == 401,
        "reviewer_approve_403": r403 == 403,
        "post_draft_edit_409": r409_edit.status_code == 409,
        "post_draft_retry_409": r409_retry == 409,
        "export_json_ok": exp_json.status_code == 200 and len(exp_json.content) > 100,
        "export_xlsx_ok": exp_xlsx.status_code == 200 and len(exp_xlsx.content) > 500,
        "search_filter_ok": any(int(r["id"]) == photo_id for r in search_hits),
        "reject_workflow_ok": rej.status_code == 200 and rej.json().get("status") == "rejected",
        "original_vs_corrected_ok": corr.status_code == 200 and orig_kept,
        "photo_erp_draft_id": inv_photo.get("erp_draft_id"),
        "photo_match_status": inv_photo.get("match_status"),
        "photo_evidence_sources": sorted({str(v.get("source_kind")) for v in (inv_photo.get("evidence_json") or {}).values()}),
        "photo_reliability_kind": inv_photo.get("reliability_kind"),
    }


def run_unified_playwright_flow(
    base_url: str,
    user: str,
    pw: str,
    files: dict[str, Path],
    demo_dir: Path,
) -> dict[str, Any]:
    """Verify full Enterprise Editorial AP UI from upload through real photo->ERPNext draft."""
    from playwright.sync_api import sync_playwright

    demo_dir.mkdir(parents=True, exist_ok=True)
    checks: dict[str, Any] = {}
    with sync_playwright() as p:
        br = p.chromium.launch(headless=True, args=["--no-sandbox"])
        ctx = br.new_context(viewport={"width": 1440, "height": 900}, record_video_dir=str(demo_dir))
        page = ctx.new_page()
        page.goto(base_url, wait_until="networkidle")
        page.fill("#u", user)
        page.fill("#p", pw)
        page.click('button[type="submit"]')
        page.wait_for_selector("text=Danh sách hóa đơn", timeout=15000)

        for key, marker, iters in (
            ("xml", files["xml"].name, 30),
            ("mp_pdf", files["mp_pdf"].name, 40),
            ("bad_xml", files["bad_xml"].name, 30),
            ("photo_png", files["photo_png"].name, 150),
        ):
            page.set_input_files('input[type="file"]', str(files[key]))
            checks[f"row_{key}"] = _wait_row_done(page, marker, max_iters=iters, sleep_s=2.0 if key == "photo_png" else 1.0)

        # Duplicate upload must be rejected cleanly with HTTP 409 banner.
        page.set_input_files('input[type="file"]', str(files["photo_png"]))
        time.sleep(1.5)
        checks["dup_upload_blocked"] = "Duplicate document" in page.content()
        page.click("button:has-text('Làm mới')")
        time.sleep(0.8)
        page.screenshot(path=str(demo_dir / "01_invoice_workspace.png"))

        # Check real PO tab from sidebar.
        page.locator("aside button:has-text('Đơn mua hàng')").click()
        page.wait_for_selector("text=Dữ liệu PO gốc lưu trong PostgreSQL", timeout=10000)
        page.screenshot(path=str(demo_dir / "02_purchase_orders.png"))
        page.locator("aside button:has-text('Hóa đơn')").click()
        page.wait_for_selector("text=Danh sách hóa đơn", timeout=15000)

        # Multi-page PDF review w/ page navigation & SVG evidence boxes.
        page.locator("tbody tr", has_text=files["mp_pdf"].name).first.locator("button:has-text('Kiểm tra')").click()
        page.wait_for_selector("text=1 / 2", timeout=15000)
        page.wait_for_selector("img[alt]", timeout=15000)
        try:
            page.wait_for_selector("svg rect", timeout=8000)
        except Exception:
            checks["svg_wait_timeout_pdf"] = True
        page.focus("#fld-invoice_number")
        time.sleep(0.6)
        checks["pdf_svg_boxes"] = page.locator("svg rect").count()
        page.screenshot(path=str(demo_dir / "03_multipage_evidence_p1.png"))
        page.get_by_role("button", name="Trang sau", exact=True).click()
        page.wait_for_selector("text=2 / 2", timeout=15000)
        time.sleep(1.0)
        page.screenshot(path=str(demo_dir / "04_multipage_p2.png"))
        page.locator(".breadcrumb button:has-text('Hóa đơn')").click()
        page.wait_for_selector("text=Danh sách hóa đơn", timeout=15000)

        # Formatted XML preview.
        page.locator("tbody tr", has_text=files["xml"].name).first.locator("button:has-text('Kiểm tra')").click()
        page.wait_for_selector("pre.xml-pre", timeout=15000)
        page.screenshot(path=str(demo_dir / "05_xml_formatted_review.png"))
        page.locator(".breadcrumb button:has-text('Hóa đơn')").click()
        page.wait_for_selector("text=Danh sách hóa đơn", timeout=15000)

        # TRUE PHOTO -> VLM -> TESSERACT OCR EVIDENCE -> PO MATCH -> APPROVE -> REAL ERPNEXT DRAFT!
        page.locator("tbody tr", has_text=files["photo_png"].name).first.locator("button:has-text('Kiểm tra')").click()
        page.wait_for_selector("text=Kiểm tra hóa đơn", timeout=15000)
        page.wait_for_selector("img[alt]", timeout=15000)
        page.focus("#fld-seller_tax_id")
        time.sleep(0.8)
        checks["photo_svg_ocr_boxes"] = page.locator("svg rect").count()
        page.screenshot(path=str(demo_dir / "06_photo_vlm_ocr_match.png"))
        page.get_by_role("tab", name="Đối soát PO").click()
        time.sleep(0.6)
        page.screenshot(path=str(demo_dir / "07_photo_po_matching_tab.png"))
        page.get_by_role("tab", name="Thông tin hóa đơn").click()
        page.click("button:has-text('Duyệt hóa đơn')")
        page.wait_for_selector("text=Đã duyệt hóa đơn.", timeout=15000)
        page.click("button:has-text('Tạo nháp ERPNext')")
        page.wait_for_selector("text=Đã tạo nháp ERPNext:", timeout=45000)
        time.sleep(0.8)
        page.screenshot(path=str(demo_dir / "08_photo_to_erpnext_draft.png"))
        checks["photo_erp_draft_ui_created"] = "Đã tạo nháp ERPNext:" in page.content()
        checks["video_path"] = str(page.video.path()) if page.video else None
        ctx.close()
        br.close()

    with httpx.Client(base_url=base_url, timeout=20) as hc:
        tok = hc.post("/api/auth/login", json={"username": user, "password": pw}).json()["access_token"]
        rows = hc.get("/api/invoices", headers={"Authorization": f"Bearer {tok}"}).json()
    photo_row = next(r for r in rows if r["route"] == "photo")
    xml_row = next(r for r in rows if r["filename"] == "erp_match.xml")
    bad_row = next(r for r in rows if r["filename"] == "bad_total.xml")
    checks["photo_document_id"] = photo_row["document_id"]
    checks["api_security"] = _verify_api_security_and_workflows(base_url, pw, int(photo_row["id"]), int(xml_row["id"]), int(bad_row["id"]))
    sec = checks["api_security"]
    checks["all_security_ok"] = all(
        sec[k] for k in ("unauth_401", "reviewer_approve_403", "post_draft_edit_409", "post_draft_retry_409", "export_json_ok", "export_xlsx_ok", "search_filter_ok", "reject_workflow_ok", "original_vs_corrected_ok")
    )
    checks["status"] = "PASS" if (checks["photo_erp_draft_ui_created"] and checks["dup_upload_blocked"] and checks["all_security_ok"]) else "FAIL"
    print(json.dumps(checks, indent=2, ensure_ascii=False), flush=True)
    return checks
