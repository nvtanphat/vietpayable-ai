"""Playwright and REST security/idempotency checks for unified full-stack T4 E2E."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import httpx


def _verify_api_security_and_idempotency(
    base_url: str,
    approver_pw: str,
    reviewer_pw: str,
    xml_invoice_id: int,
) -> dict[str, Any]:
    with httpx.Client(base_url=base_url, timeout=30) as hc:
        app_tok = hc.post("/api/auth/login", json={"username": "e2e_approver", "password": approver_pw}).json()["access_token"]
        rev_tok = hc.post("/api/auth/login", json={"username": "e2e_reviewer", "password": reviewer_pw}).json()["access_token"]
        ah = {"Authorization": f"Bearer {app_tok}"}
        rh = {"Authorization": f"Bearer {rev_tok}"}

        inv_pre = hc.get(f"/api/invoices/{xml_invoice_id}", headers=ah).json()["invoice"]
        cur_ver = int(inv_pre["version"])
        r401 = hc.get("/api/invoices").status_code
        r403 = hc.post(f"/api/invoices/{xml_invoice_id}/approve", headers=rh, json={"expected_version": cur_ver}).status_code
        r409_edit_resp = hc.patch(
            f"/api/invoices/{xml_invoice_id}/fields",
            headers=ah,
            json={"expected_version": cur_ver, "reason": "Try post-draft edit", "updates": {"invoice_number": "9999999"}},
        )
        r409_edit = r409_edit_resp.status_code
        r409_retry = hc.post(f"/api/invoices/{xml_invoice_id}/retry", headers=ah).status_code
        exp_json = hc.get(f"/api/invoices/{xml_invoice_id}/export?fmt=json", headers=ah)
        exp_xlsx = hc.get(f"/api/invoices/{xml_invoice_id}/export?fmt=xlsx", headers=ah)
        inv = hc.get(f"/api/invoices/{xml_invoice_id}", headers=ah).json()["invoice"]
    return {
        "unauth_401": r401 == 401,
        "reviewer_approve_403": r403 == 403,
        "post_draft_edit_409": r409_edit == 409 and "draft" in r409_edit_resp.text.lower(),
        "post_draft_retry_409": r409_retry == 409,
        "export_json_ok": exp_json.status_code == 200 and "0000902" in exp_json.text,
        "export_xlsx_ok": exp_xlsx.status_code == 200 and len(exp_xlsx.content) > 500,
        "erp_draft_id": inv.get("erp_draft_id"),
        "status": inv.get("status"),
    }


def run_unified_playwright_flow(
    base_url: str,
    user: str,
    pw: str,
    mp_pdf: Path,
    photo_png: Path,
    erp_xml: Path,
    demo_dir: Path,
) -> dict[str, Any]:
    """Upload multipage PDF, phone photo (real VLM), and ERP XML through React UI."""
    from playwright.sync_api import sync_playwright

    demo_dir.mkdir(parents=True, exist_ok=True)
    checks: dict[str, Any] = {}
    with sync_playwright() as p:
        br = p.chromium.launch(headless=True, args=["--no-sandbox"])
        ctx = br.new_context(viewport={"width": 1366, "height": 840}, record_video_dir=str(demo_dir))
        page = ctx.new_page()
        page.goto(base_url, wait_until="networkidle")
        page.fill("#u", user)
        page.fill("#p", pw)
        page.click('button[type="submit"]')
        page.wait_for_selector("text=Invoice Inbox", timeout=15000)

        page.set_input_files('input[type="file"]', str(mp_pdf))
        page.wait_for_selector("text=INV-", timeout=15000)
        for _ in range(30):
            time.sleep(1)
            page.click("button:has-text('Refresh')")
            pdf_row = page.locator("tbody tr", has_text="digital_pdf")
            if pdf_row.count() > 0:
                txt = pdf_row.first.inner_text()
                if "ready_for_approval" in txt or "needs_review" in txt or "failed" in txt:
                    checks["multipage_pdf_row_status"] = txt.replace("\n", " | ")[:160]
                    break

        page.set_input_files('input[type="file"]', str(photo_png))
        vlm_done = False
        for _ in range(150):
            time.sleep(2)
            page.click("button:has-text('Refresh')")
            photo_row = page.locator("tbody tr", has_text="photo")
            if photo_row.count() > 0:
                ptxt = photo_row.first.inner_text()
                if "HUMAN_REVIEW_VLM_ROUTE" in ptxt or "needs_review" in ptxt or "ready_for_approval" in ptxt:
                    vlm_done = True
                    checks["photo_row_status"] = ptxt.replace("\n", " | ")[:160]
                    break
                if "failed" in ptxt:
                    checks["photo_row_status"] = ptxt.replace("\n", " | ")[:160]
                    break
        checks["vlm_photo_processed_no_mock"] = vlm_done

        page.set_input_files('input[type="file"]', str(erp_xml))
        for _ in range(20):
            time.sleep(1)
            page.click("button:has-text('Refresh')")
            if "0000902" in page.content():
                break
        page.screenshot(path=str(demo_dir / "01_unified_inbox.png"))

        page.locator("tbody tr", has_text="photo").first.locator("button:has-text('Review')").click()
        page.wait_for_selector("text=Review Workspace:", timeout=15000)
        time.sleep(1.5)
        page.screenshot(path=str(demo_dir / "02_vlm_photo_review.png"))
        page.click("button:has-text('Back to Inbox')")
        page.wait_for_selector("text=Invoice Inbox", timeout=15000)

        page.locator("tbody tr", has_text="digital_pdf").first.locator("button:has-text('Review')").click()
        page.wait_for_selector("text=Page 1 / 2", timeout=15000)
        page.wait_for_selector("img[alt]", timeout=15000)
        try:
            page.wait_for_selector("svg rect", timeout=8000)
        except Exception:
            checks["svg_wait_timeout"] = True
        time.sleep(0.8)
        checks["svg_evidence_boxes"] = page.locator("svg rect").count()
        page.screenshot(path=str(demo_dir / "03_multipage_evidence_p1.png"))
        page.get_by_role("button", name="Next", exact=True).click()
        page.wait_for_selector("text=Page 2 / 2", timeout=15000)
        time.sleep(1.5)
        page.screenshot(path=str(demo_dir / "04_multipage_p2.png"))
        page.click("button:has-text('Back to Inbox')")
        page.wait_for_selector("text=Invoice Inbox", timeout=15000)

        page.locator("tbody tr", has_text="0000902").first.locator("button:has-text('Review')").click()
        page.wait_for_selector("text=Review Workspace:", timeout=15000)
        page.click("button:has-text('Approve invoice')")
        page.wait_for_selector("text=Invoice approved.", timeout=15000)
        page.click("button:has-text('Create ERPNext Draft')")
        page.wait_for_selector("text=ERPNext Draft created:", timeout=30000)
        time.sleep(1)
        page.screenshot(path=str(demo_dir / "05_real_erpnext_draft_created.png"))
        checks["erp_draft_ui_created"] = "ERPNext Draft created:" in page.content()
        checks["video_path"] = str(page.video.path()) if page.video else None
        ctx.close()
        br.close()

    with httpx.Client(base_url=base_url, timeout=20) as hc:
        tok = hc.post("/api/auth/login", json={"username": user, "password": pw}).json()["access_token"]
        rows = hc.get("/api/invoices", headers={"Authorization": f"Bearer {tok}"}).json()
    xml_inv = next(r for r in rows if r.get("invoice_number") == "0000902")
    xml_id = int(xml_inv["id"])
    checks["xml_document_id"] = xml_inv.get("document_id")
    checks["api_security"] = _verify_api_security_and_idempotency(base_url, pw, pw, xml_id)
    checks["all_security_ok"] = all(
        checks["api_security"][k]
        for k in ("unauth_401", "reviewer_approve_403", "post_draft_edit_409", "post_draft_retry_409", "export_json_ok", "export_xlsx_ok")
    )
    checks["status"] = "PASS" if (vlm_done and checks["erp_draft_ui_created"] and checks["all_security_ok"]) else "FAIL"
    print(json.dumps(checks, indent=2), flush=True)
    return checks
