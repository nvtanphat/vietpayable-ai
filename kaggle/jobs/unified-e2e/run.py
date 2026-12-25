"""Phase G unified Kaggle T4 E2E: PG16 + FastAPI + Qwen3-VL + React + ERPNext v15 + Playwright."""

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


def _start_postgres(port: int) -> tuple[Path, Path, Path, str]:
    pg_bin = sorted(Path("/usr/lib/postgresql").glob("*/bin"))[-1]
    pg_data, pg_sock = Path(tempfile.mkdtemp(prefix="vp_upg_")), Path(tempfile.mkdtemp(prefix="vp_usock_"))
    pw = secrets.token_hex(12)
    _run(["chown", "-R", "postgres:postgres", str(pg_data), str(pg_sock)])
    assert _run(["su", "-", "postgres", "-c", f"{pg_bin}/initdb -D {pg_data} --auth=trust -U postgres"]).returncode == 0
    assert _run(["su", "-", "postgres", "-c", f"{pg_bin}/pg_ctl -D {pg_data} -o \"-k {pg_sock} -p {port} -h 127.0.0.1\" -l {pg_data}/pg.log start"]).returncode == 0
    assert _run(["su", "-", "postgres", "-c", f"{pg_bin}/psql -v ON_ERROR_STOP=1 -h 127.0.0.1 -p {port} -U postgres -c \"CREATE DATABASE vietpayable;\""]).returncode == 0
    assert _run(["su", "-", "postgres", "-c", f"{pg_bin}/psql -v ON_ERROR_STOP=1 -h 127.0.0.1 -p {port} -U postgres -c \"ALTER USER postgres WITH PASSWORD '{pw}';\""]).returncode == 0
    return pg_bin, pg_data, pg_sock, f"postgresql://postgres:{pw}@127.0.0.1:{port}/vietpayable"


def _build_matching_erp_xml(seed: dict[str, Any], out_path: Path) -> Path:
    xml_txt = (
        f'<?xml version="1.0" encoding="UTF-8"?><HDon xmlns="urn:vietpayable:synthetic-einvoice:2.1.1"><DLHDon>'
        f'<TTChung><PBan>2.1.1</PBan><KHMSHDon>1</KHMSHDon><KHHDon>C26TAA</KHHDon><SHDon>0000902</SHDon>'
        f'<NLap>2026-06-15</NLap><DVTTe>VND</DVTTe><SoPO>{seed["po"]}</SoPO></TTChung>'
        f'<NDHDon><NBan><Ten>{seed["supplier"]}</Ten><MST>9999000078</MST></NBan>'
        f'<NMua><Ten>{seed["company"]}</Ten><MST>9998000001</MST></NMua>'
        f'<DSHHDVu><HHDVu><STT>1</STT><MHHDVu>{seed["item_code"]}</MHHDVu><THHDVu>Vong bi 6205</THHDVu>'
        f'<DVTinh>Nos</DVTinh><SLuong>90</SLuong><DGia>150000</DGia><TLCKhau>0</TLCKhau><STCKhau>0</STCKhau>'
        f'<ThTien>13500000</ThTien><TSuat>0.08</TSuat></HHDVu></DSHHDVu>'
        f'<TToan><TgTCThue>13500000</TgTCThue><TgTThue>1080000</TgTThue><TgTTTBSo>14580000</TgTTTBSo></TToan>'
        f'</NDHDon></DLHDon></HDon>'
    )
    out_path.write_text(xml_txt, encoding="utf-8")
    return out_path


def _pick_dev_files(data_root: Path) -> tuple[Path, Path]:
    mp_pdf = photo_png = None
    for ln in (data_root / "manifest.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(ln)
        if r.get("split") != "dev":
            continue
        dd = data_root / "dev" / r["document_id"]
        if r.get("stratum") == "multipage_invoices" and len(r.get("pages", [])) == 2 and mp_pdf is None and (dd / "invoice.pdf").is_file():
            mp_pdf = dd / "invoice.pdf"
        if r.get("channel") == "photo" and photo_png is None:
            photo_png = dd / r["pages"][0]
        if mp_pdf and photo_png:
            break
    assert mp_pdf and photo_png, "Missing dev multipage PDF or photo PNG"
    return mp_pdf, photo_png


def main() -> None:
    t0 = time.perf_counter()
    pkgs = ["peft", "bitsandbytes", "fastapi", "uvicorn", "psycopg[binary]", "python-multipart", "httpx", "pydantic", "pydantic-settings", "PyYAML", "defusedxml", "openpyxl", "pypdf", "pypdfium2", "pdfplumber", "playwright", "pytest", "opencv-python-headless"]
    _run([sys.executable, "-m", "pip", "install", "-q", *pkgs], timeout=360)
    _run([sys.executable, "-m", "pip", "uninstall", "-y", "-q", "torchao"], timeout=60)
    if not Path("/usr/lib/postgresql").is_dir():
        _run(["apt-get", "update", "-qq"], timeout=240)
        _run(["apt-get", "install", "-y", "-qq", "postgresql", "postgresql-client"], timeout=240)
    _run([sys.executable, "-m", "playwright", "install-deps", "chromium"], timeout=240)
    _run([sys.executable, "-m", "playwright", "install", "chromium"], timeout=240)

    work_src, work_data = Path("/tmp/vp_ue2e_src"), Path("/tmp/vp_ue2e_data")
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    if work_src.exists():
        shutil.rmtree(work_src)
    shutil.copytree(manifests[0].parent / "vietpayable_src", work_src)
    sys.path.insert(0, str(work_src / "src"))
    sys.path.insert(0, str(work_src))
    os.environ["VIETPAYABLE_ROOT"] = str(work_src)
    from document_ai.eval.benchmark_helpers import locate_source_and_dataset
    from integrations.erpnext_bootstrap import BENCH_DIR, SITE, bootstrap_erpnext_site, install_erpnext_system_deps, seed_erpnext_site
    from integrations.unified_e2e_checks import run_unified_playwright_flow

    _, data_root = locate_source_and_dataset(work_src, work_data)
    adapters = sorted(Path("/kaggle/input").rglob("adapter_config.json"))
    adapter_dir = str(adapters[0].parent) if adapters else ""
    assert adapter_dir, "Missing real G3 adapter dataset"

    web_dir = work_src / "apps" / "web"
    assert _run(["npm", "install", "--no-audit", "--no-fund"], cwd=web_dir, timeout=300).returncode == 0
    assert _run(["npm", "run", "build"], cwd=web_dir, timeout=180).returncode == 0

    db_pw, admin_pw = secrets.token_hex(12), secrets.token_hex(12)
    deps = install_erpnext_system_deps(db_pw)
    assert deps["ok"], f"ERPNext deps failed: {deps}"
    boot = bootstrap_erpnext_site(db_pw, admin_pw, deps.get("node_bin_dir", "/usr/bin"))
    assert boot["ok"], f"ERPNext bootstrap failed: {boot}"
    seed = seed_erpnext_site()
    assert seed.get("ok"), f"ERPNext seed failed: {seed}"

    erp_port, pg_port, api_port = 8001, _free_port(), _free_port()
    erp_srv = subprocess.Popen(["su", "-", "frappe", "-c", f"cd {BENCH_DIR} && bench --site {SITE} serve --port {erp_port}"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    for _ in range(60):
        try:
            if urllib.request.urlopen(f"http://{SITE}:{erp_port}/api/method/ping", timeout=2).status == 200:
                break
        except Exception:
            time.sleep(1)

    pg_bin, pg_data, pg_sock, dsn = _start_postgres(pg_port)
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
        conn.commit()
    pg_test = _run([sys.executable, "-m", "pytest", "-v", "tests/integration/test_pg_concurrency.py"], cwd=work_src, env=env, timeout=120)

    api_p = subprocess.Popen([sys.executable, "-m", "uvicorn", "apps.api.app:app", "--host", "127.0.0.1", "--port", str(api_port)], cwd=work_src, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    wrk_p = subprocess.Popen([sys.executable, "-c", "from domain.config import RuntimeSettings; from workers.runner import run_worker_forever; run_worker_forever(RuntimeSettings())"], cwd=work_src, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    pw_checks: dict[str, Any] = {"status": "FAIL"}
    idemp_ok = False
    try:
        base_url = f"http://127.0.0.1:{api_port}"
        for _ in range(40):
            try:
                urllib.request.urlopen(f"{base_url}/api/health", timeout=2)
                break
            except Exception:
                time.sleep(0.5)
        mp_pdf, photo_png = _pick_dev_files(data_root)
        erp_xml = _build_matching_erp_xml(seed, Path("/tmp/erp_invoice_0000902.xml"))
        pw_checks = run_unified_playwright_flow(base_url, "e2e_approver", pw_plain, mp_pdf, photo_png, erp_xml, DEMO_DIR)
        from integrations.erpnext import ErpNextClient

        ext_ref = str(pw_checks.get("xml_document_id") or "")
        ui_draft_id = str((pw_checks.get("api_security") or {}).get("erp_draft_id") or "")
        if ext_ref and ui_draft_id:
            dup = ErpNextClient(settings).create_draft_purchase_invoice(
                {"supplier": seed["supplier"], "bill_date": "2026-06-15", "currency": "VND", "items": [{"item_code": seed["item_code"], "qty": "90", "rate": "150000"}]},
                external_ref=ext_ref,
            )
            idemp_ok = bool(dup.already_existed and dup.draft_id == ui_draft_id)
    finally:
        api_p.terminate(); wrk_p.terminate(); erp_srv.terminate()
        for label, proc in (("API", api_p), ("WORKER", wrk_p), ("ERPNEXT", erp_srv)):
            try:
                _, err_out = proc.communicate(timeout=5)
                if err_out and pw_checks.get("status") != "PASS":
                    print(f"=== {label} STDERR TAIL ===\n{err_out[-2000:]}", flush=True)
            except Exception:
                proc.kill()
        _run(["su", "-", "postgres", "-c", f"{pg_bin}/pg_ctl -D {pg_data} stop -m fast"])

    db_cmd = f"cd {BENCH_DIR} && bench --site {SITE} mariadb -N -e \"SELECT COUNT(*), docstatus FROM \\`tabPurchase Invoice\\` GROUP BY docstatus;\""
    db_row = _run(["su", "-", "frappe", "-c", db_cmd], timeout=30).stdout.strip()
    report = {
        "gate": "PHASE-G-UNIFIED-E2E",
        "pg_concurrency_rc": pg_test.returncode,
        "playwright": pw_checks,
        "erp_idempotency_same_draft": idemp_ok,
        "mariadb_purchase_invoices_count_docstatus": db_row,
        "adapter_dir": adapter_dir,
        "status": "PASS" if (pg_test.returncode == 0 and pw_checks["status"] == "PASS" and idemp_ok and db_row == "1\t0") else "FAIL",
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "elapsed_gpu_hours": round((time.perf_counter() - t0) / 3600.0, 4),
    }
    rp = OUT_DIR / "unified_e2e_report.json"
    rp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    manifest_lines = [f"{hashlib.sha256(rp.read_bytes()).hexdigest()}  {rp.name}"]
    for fp in sorted(DEMO_DIR.glob("*")):
        if fp.is_file():
            manifest_lines.append(f"{hashlib.sha256(fp.read_bytes()).hexdigest()}  demo/{fp.name}")
    (OUT_DIR / "manifest.sha256").write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False), flush=True)
    if report["status"] != "PASS":
        sys.exit(1)


if __name__ == "__main__":
    main()
