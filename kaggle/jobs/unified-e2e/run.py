"""Unified T4 E2E: PG16 + FastAPI + Worker + Tesseract + Qwen3-VL + React + ERPNext v15 + Playwright."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

os.environ.setdefault("HF_HOME", "/tmp/hf_home")
Path(os.environ["HF_HOME"]).mkdir(parents=True, exist_ok=True)
OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()
DEMO_DIR = OUT_DIR / "demo"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _run(cmd: list[str], cwd: Path | None = None, env: dict[str, str] | None = None, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)


def _start_postgres(port: int) -> tuple[Path, Path, str]:
    pg_bin = sorted(Path("/usr/lib/postgresql").glob("*/bin"))[-1]
    pg_data, pg_sock = Path(tempfile.mkdtemp(prefix="vp_upg_")), Path(tempfile.mkdtemp(prefix="vp_usock_"))
    pw = secrets.token_hex(12)
    _run(["chown", "-R", "postgres:postgres", str(pg_data), str(pg_sock)])
    assert _run(["su", "-", "postgres", "-c", f"{pg_bin}/initdb -D {pg_data} --auth=trust -U postgres"]).returncode == 0
    assert _run(["su", "-", "postgres", "-c", f"{pg_bin}/pg_ctl -D {pg_data} -o \"-k {pg_sock} -p {port} -h 127.0.0.1\" -l {pg_data}/pg.log start"]).returncode == 0
    assert _run(["su", "-", "postgres", "-c", f"{pg_bin}/psql -v ON_ERROR_STOP=1 -h 127.0.0.1 -p {port} -U postgres -c \"CREATE DATABASE vietpayable;\""]).returncode == 0
    assert _run(["su", "-", "postgres", "-c", f"{pg_bin}/psql -v ON_ERROR_STOP=1 -h 127.0.0.1 -p {port} -U postgres -c \"ALTER USER postgres WITH PASSWORD '{pw}';\""]).returncode == 0
    return pg_bin, pg_data, f"postgresql://postgres:{pw}@127.0.0.1:{port}/vietpayable"


def _pick_dev_cases(data_root: Path) -> tuple[Path, dict[str, Any], Path]:
    mp_pdf = photo_dir = photo_canon = None
    for ln in (data_root / "manifest.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(ln)
        if r.get("split") != "dev":
            continue
        dd = data_root / "dev" / r["document_id"]
        if r.get("stratum") == "multipage_invoices" and len(r.get("pages", [])) == 2 and mp_pdf is None and (dd / "invoice.pdf").is_file():
            mp_pdf = dd / "invoice.pdf"
        if r.get("document_id") == "DEV-02005" or (r.get("channel") == "photo" and photo_dir is None):
            canon = json.loads((dd / "canonical.json").read_text(encoding="utf-8"))
            if len(canon.get("line_items", [])) <= 3 and canon.get("po_reference"):
                photo_dir, photo_canon = dd, canon
        if mp_pdf and photo_dir and photo_canon and photo_canon.get("document_id") == "DEV-02005":
            break
    assert mp_pdf and photo_dir and photo_canon, "Missing dev multipage PDF or clean dev photo"
    return mp_pdf, photo_canon, photo_dir / "page_01.png"


def _write_demo_xmls(canon: dict[str, Any], out_dir: Path) -> tuple[Path, Path]:
    from decimal import Decimal
    good = out_dir / "erp_match.xml"
    bad = out_dir / "bad_total.xml"
    it = canon["line_items"][0]
    xml_ok = (
        f'<?xml version="1.0" encoding="UTF-8"?><HDon xmlns="urn:vietpayable:synthetic-einvoice:2.1.1"><DLHDon>'
        f'<TTChung><PBan>2.1.1</PBan><KHMSHDon>1</KHMSHDon><KHHDon>C26TAA</KHHDon><SHDon>0000902</SHDon>'
        f'<NLap>2026-06-15</NLap><DVTTe>VND</DVTTe><SoPO>{canon["po_reference"]}</SoPO></TTChung>'
        f'<NDHDon><NBan><Ten>{canon["seller"]["name"]}</Ten><MST>{canon["seller"]["tax_id"]}</MST></NBan>'
        f'<NMua><Ten>{canon["buyer"]["name"]}</Ten><MST>{canon["buyer"]["tax_id"]}</MST></NMua>'
        f'<DSHHDVu><HHDVu><STT>1</STT><MHHDVu>{it["sku"]}</MHHDVu><THHDVu>{it["description"]}</THHDVu>'
        f'<DVTinh>{it["uom"]}</DVTinh><SLuong>{it["quantity"]}</SLuong><DGia>{it["unit_price"]}</DGia>'
        f'<TLCKhau>0</TLCKhau><STCKhau>0</STCKhau><ThTien>{it["line_amount"]}</ThTien><TSuat>{it["vat_rate"]}</TSuat></HHDVu></DSHHDVu>'
        f'<TToan><TgTCThue>{it["line_amount"]}</TgTCThue><TgTThue>{it["vat_amount"]}</TgTThue>'
        f'<TgTTTBSo>{Decimal(it["line_amount"]) + Decimal(it["vat_amount"])}</TgTTTBSo></TToan>'
        f'</NDHDon></DLHDon></HDon>'
    )
    xml_bad = xml_ok.replace("<SHDon>0000902</SHDon>", "<SHDon>0000999</SHDon>").replace(
        f'<TgTTTBSo>{Decimal(it["line_amount"]) + Decimal(it["vat_amount"])}</TgTTTBSo>', "<TgTTTBSo>99999999</TgTTTBSo>",
    )
    good.write_text(xml_ok, encoding="utf-8")
    bad.write_text(xml_bad, encoding="utf-8")
    return good, bad


def main() -> None:
    t0 = time.perf_counter()
    pkgs = ["peft", "bitsandbytes", "fastapi", "uvicorn", "psycopg[binary]", "python-multipart", "httpx", "pydantic", "pydantic-settings", "PyYAML", "defusedxml", "openpyxl", "pypdf", "pypdfium2", "pdfplumber", "playwright", "pytest", "opencv-python-headless"]
    _run([sys.executable, "-m", "pip", "install", "-q", *pkgs], timeout=360)
    _run([sys.executable, "-m", "pip", "uninstall", "-y", "-q", "torchao"], timeout=60)
    _run(["apt-get", "update", "-qq"], timeout=240)
    _run(["apt-get", "install", "-y", "-qq", "postgresql", "postgresql-client", "tesseract-ocr", "tesseract-ocr-vie", "tesseract-ocr-eng"], timeout=240)
    _run([sys.executable, "-m", "playwright", "install-deps", "chromium"], timeout=240)
    _run([sys.executable, "-m", "playwright", "install", "chromium"], timeout=240)

    work_src, work_data = Path("/tmp/vp_ue2e_src"), Path("/tmp/vp_ue2e_data")
    if work_src.exists():
        shutil.rmtree(work_src)
    shutil.copytree(sorted(Path("/kaggle/input").rglob("source_manifest.json"))[0].parent / "vietpayable_src", work_src)
    sys.path.insert(0, str(work_src / "src"))
    sys.path.insert(0, str(work_src))
    os.environ["VIETPAYABLE_ROOT"] = str(work_src)

    from document_ai.eval.benchmark_helpers import locate_source_and_dataset
    from domain.values import normalize_uom
    from integrations.erpnext_bootstrap import (
        BENCH_DIR,
        SITE,
        bootstrap_erpnext_site,
        install_erpnext_system_deps,
        seed_erpnext_from_spec,
    )
    from integrations.unified_e2e_checks import run_unified_playwright_flow

    _, data_root = locate_source_and_dataset(work_src, work_data)
    adapter_dir = str(sorted(Path("/kaggle/input").rglob("adapter_config.json"))[0].parent)
    web_dir = work_src / "apps" / "web"
    assert _run(["npm", "install", "--no-audit", "--no-fund"], cwd=web_dir, timeout=300).returncode == 0
    assert _run(["npm", "run", "build"], cwd=web_dir, timeout=180).returncode == 0

    mp_pdf, p_canon, photo_png = _pick_dev_cases(data_root)
    xml_ok, xml_bad = _write_demo_xmls(p_canon, Path("/tmp"))
    # Seed ERPNext v15 & PG PO/GR strictly as pre-existing ERP master state for the SAME phone photo!
    erp_spec = {
        "company": "VietPayable Demo Mfg",
        "supplier": p_canon["seller"]["name"],
        "supplier_tax_id": p_canon["seller"]["tax_id"],
        "po_date": "2026-06-10", "pr_date": "2026-06-12",
        "items": [{"sku": ln["sku"], "name": ln["description"], "uom": normalize_uom(ln["uom"]), "qty": ln["quantity"], "rate": ln["unit_price"]} for ln in p_canon["line_items"]],
    }
    db_pw, admin_pw = secrets.token_hex(12), secrets.token_hex(12)
    assert install_erpnext_system_deps(db_pw)["ok"]
    assert bootstrap_erpnext_site(db_pw, admin_pw, "/usr/bin")["ok"]
    seed = seed_erpnext_from_spec(erp_spec)
    assert seed.get("ok"), f"Dynamic ERPNext seed failed: {seed}"

    erp_port, pg_port, api_port = 8001, _free_port(), _free_port()
    erp_srv = subprocess.Popen(["su", "-", "frappe", "-c", f"cd {BENCH_DIR} && bench --site {SITE} serve --port {erp_port}"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    for _ in range(60):
        try:
            if urllib.request.urlopen(f"http://{SITE}:{erp_port}/api/method/ping", timeout=2).status == 200:
                break
        except Exception:
            time.sleep(1)

    pg_bin, pg_data, dsn = _start_postgres(pg_port)
    env = {
        **os.environ, "VIETPAYABLE_ROOT": str(work_src), "PYTHONPATH": f"{work_src / 'src'}:{work_src}",
        "DATABASE_URL": dsn, "STORAGE_ROOT": str(Path(tempfile.mkdtemp(prefix="vp_ustore_"))),
        "AUTH_SECRET": secrets.token_hex(24), "WEB_ORIGIN": f"http://127.0.0.1:{api_port}",
        "ERPNEXT_BASE_URL": f"http://{SITE}:{erp_port}", "ERPNEXT_API_KEY": seed["api_key"],
        "ERPNEXT_API_SECRET": seed["api_secret"], "ERPNEXT_COMPANY": seed["company"],
        "ACTIVE_MODEL_KEY": "qwen3_vl_4b", "VLM_ADAPTER_DIR": adapter_dir,
        "MODEL_MAX_PIXELS": "1048576", "MODEL_MAX_NEW_TOKENS": "2048",
    }
    os.environ.update(env)
    from apps.api.auth import hash_password
    from domain.config import RuntimeSettings
    from workers.db import apply_migrations, get_conn

    settings = RuntimeSettings()
    apply_migrations(settings)
    pw_plain = secrets.token_urlsafe(12)
    with get_conn(settings) as conn:
        conn.execute("INSERT INTO users (username, password_hash, role) VALUES (%s, %s, 'approver')", ("e2e_approver", hash_password(pw_plain)))
        conn.execute("INSERT INTO users (username, password_hash, role) VALUES (%s, %s, 'reviewer')", ("e2e_reviewer", hash_password(pw_plain)))
        for idx, ln in enumerate(p_canon["line_items"], start=1):
            conn.execute("INSERT INTO purchase_orders (po_number, po_line_id, supplier_tax_id, supplier_name, sku, uom, ordered_qty, unit_price) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING", (p_canon["po_reference"], f"PL-{idx}", p_canon["seller"]["tax_id"], p_canon["seller"]["name"], ln["sku"], normalize_uom(ln["uom"]), ln["quantity"], ln["unit_price"]))
            conn.execute("INSERT INTO goods_receipts (gr_number, po_number, po_line_id, sku, uom, received_qty) VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING", (seed["pr"], p_canon["po_reference"], f"PL-{idx}", ln["sku"], normalize_uom(ln["uom"]), ln["quantity"]))
        conn.commit()
    pg_test = _run([sys.executable, "-m", "pytest", "-v", "tests/integration/test_pg_concurrency.py"], cwd=work_src, env=env, timeout=120)

    api_p = subprocess.Popen([sys.executable, "-m", "uvicorn", "apps.api.app:app", "--host", "127.0.0.1", "--port", str(api_port)], cwd=work_src, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    wrk_p = subprocess.Popen([sys.executable, "-c", "from domain.config import RuntimeSettings; from workers.runner import run_worker_forever; run_worker_forever(RuntimeSettings())"], cwd=work_src, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    pw_checks: dict[str, Any] = {"status": "FAIL"}
    idemp_ok = False
    readback: dict[str, Any] = {}
    try:
        base_url = f"http://127.0.0.1:{api_port}"
        for _ in range(40):
            try:
                urllib.request.urlopen(f"{base_url}/api/health", timeout=2)
                break
            except Exception:
                time.sleep(0.5)
        pw_checks = run_unified_playwright_flow(base_url, "e2e_approver", pw_plain, {"xml": xml_ok, "mp_pdf": mp_pdf, "bad_xml": xml_bad, "photo_png": photo_png}, DEMO_DIR)
        from integrations.erpnext import ErpNextClient

        ext_ref = str(pw_checks.get("photo_document_id") or "")
        ui_draft_id = str((pw_checks.get("api_security") or {}).get("photo_erp_draft_id") or "")
        if ext_ref and ui_draft_id:
            erp = ErpNextClient(settings)
            dup = erp.create_draft_purchase_invoice({"supplier": seed["supplier"], "bill_date": p_canon["invoice_date"], "currency": "VND", "items": [{"item_code": it["sku"], "qty": it["qty"], "rate": it["rate"]} for it in seed["items"]]}, external_ref=ext_ref)
            idemp_ok = bool(dup.already_existed and dup.draft_id == ui_draft_id)
            rb = erp.fetch_purchase_invoice(ui_draft_id)
            expected_gt = float(p_canon["total_amount"])
            readback = {
                "name": rb.get("name"),
                "docstatus": rb.get("docstatus"),
                "supplier": rb.get("supplier"),
                "net_total": rb.get("net_total"),
                "total_taxes_and_charges": rb.get("total_taxes_and_charges"),
                "grand_total": rb.get("grand_total"),
                "expected_grand_total": expected_gt,
                "grand_total_matches": abs(float(rb.get("grand_total") or 0) - expected_gt) <= 1.0,
                "taxes_count": len(rb.get("taxes") or []),
                "item_codes": [x.get("item_code") for x in rb.get("items") or []],
                "item_qtys": [x.get("qty") for x in rb.get("items") or []],
            }
    finally:
        api_p.terminate()
        wrk_p.terminate()
        erp_srv.terminate()
        _run(["su", "-", "postgres", "-c", f"{pg_bin}/pg_ctl -D {pg_data} stop -m fast"])

    db_row = _run(["su", "-", "frappe", "-c", f"cd {BENCH_DIR} && bench --site {SITE} mariadb -N -e \"SELECT COUNT(*), docstatus FROM \\`tabPurchase Invoice\\` GROUP BY docstatus;\""], timeout=30).stdout.strip()
    vat_ok = bool(readback.get("grand_total_matches"))
    report = {
        "gate": "PHASE-4-9-UNIFIED-PHOTO-TO-ERP-E2E",
        "source_photo_doc": p_canon["document_id"],
        "pg_concurrency_rc": pg_test.returncode,
        "playwright": pw_checks,
        "erp_idempotency_same_draft": idemp_ok,
        "erp_readback": readback,
        "mariadb_purchase_invoices_count_docstatus": db_row,
        "adapter_dir": adapter_dir,
        "status": "PASS" if (pg_test.returncode == 0 and pw_checks["status"] == "PASS" and idemp_ok and vat_ok and db_row == "1\t0" and readback.get("docstatus") == 0) else "FAIL",
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "elapsed_gpu_hours": round((time.perf_counter() - t0) / 3600.0, 4),
    }
    rp = OUT_DIR / "unified_e2e_report.json"
    rp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    lines = [f"{hashlib.sha256(rp.read_bytes()).hexdigest()}  {rp.name}"] + [f"{hashlib.sha256(fp.read_bytes()).hexdigest()}  demo/{fp.name}" for fp in sorted(DEMO_DIR.glob("*")) if fp.is_file()]
    (OUT_DIR / "manifest.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False), flush=True)
    if report["status"] != "PASS":
        sys.exit(1)


if __name__ == "__main__":
    main()
