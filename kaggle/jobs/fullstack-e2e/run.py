"""G7a/G8 Kaggle job: real PostgreSQL + FastAPI + worker + React UI + Playwright video demo."""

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
import zipfile
from pathlib import Path
from typing import Any

OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()
WORK_SRC = Path("/tmp/vp_e2e_src")
WORK_DATA = Path("/tmp/vp_e2e_data")
DEMO_DIR = OUT_DIR / "demo"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _run(cmd: list[str], cwd: Path | None = None, env: dict[str, str] | None = None, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)


def _setup_system() -> Path:
    pkgs = ["fastapi", "uvicorn", "psycopg[binary]", "python-multipart", "httpx", "pydantic", "pydantic-settings", "PyYAML", "defusedxml", "openpyxl", "pypdf", "pypdfium2", "pdfplumber", "reportlab", "playwright", "pytest"]
    _run([sys.executable, "-m", "pip", "install", "-q", *pkgs], timeout=300)
    if not Path("/usr/lib/postgresql").is_dir():
        _run(["apt-get", "update", "-qq"], timeout=180)
        _run(["apt-get", "install", "-y", "-qq", "postgresql", "postgresql-client"], timeout=240)
    _run([sys.executable, "-m", "playwright", "install-deps", "chromium"], timeout=240)
    _run([sys.executable, "-m", "playwright", "install", "chromium"], timeout=240)
    return sorted(Path("/usr/lib/postgresql").glob("*/bin"))[-1]


def _unpack_inputs() -> tuple[Path, Path]:
    for d in (WORK_SRC, WORK_DATA):
        if d.exists():
            shutil.rmtree(d)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    shutil.copytree(manifests[0].parent / "vietpayable_src", WORK_SRC)
    WORK_DATA.mkdir(parents=True)
    zips = sorted(Path("/kaggle/input").rglob("synthetic_vat_dataset.zip"))
    if zips:
        with zipfile.ZipFile(zips[0], "r") as zf:
            names = set(zf.namelist())
            zf.extract("manifest.jsonl", WORK_DATA)
            dev = [json.loads(ln) for ln in (WORK_DATA / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]
            for r in [x for x in dev if x.get("split") == "dev" and x.get("channel") == "digital"][:2]:
                for fn in ("invoice.xml", "invoice.pdf"):
                    nm = f"dev/{r['document_id']}/{fn}"
                    if nm in names:
                        zf.extract(nm, WORK_DATA)
        return WORK_SRC, WORK_DATA
    dm = sorted(Path("/kaggle/input").rglob("manifest.jsonl"))[0]
    shutil.copy2(dm, WORK_DATA / "manifest.jsonl")
    dev = [json.loads(ln) for ln in (WORK_DATA / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]
    for r in [x for x in dev if x.get("split") == "dev" and x.get("channel") == "digital"][:2]:
        dst = WORK_DATA / "dev" / r["document_id"]
        dst.mkdir(parents=True, exist_ok=True)
        for fn in ("invoice.xml", "invoice.pdf"):
            shutil.copy2(dm.parent / "dev" / r["document_id"] / fn, dst / fn)
    return WORK_SRC, WORK_DATA


def _start_postgres(pg_bin: Path, port: int) -> tuple[Path, Path, str]:
    pg_data = Path(tempfile.mkdtemp(prefix="vp_pg_"))
    pg_sock = Path(tempfile.mkdtemp(prefix="vp_sock_"))
    pw = secrets.token_hex(12)
    _run(["chown", "-R", "postgres:postgres", str(pg_data), str(pg_sock)])
    r1 = _run(["su", "-", "postgres", "-c", f"{pg_bin}/initdb -D {pg_data} --auth=trust -U postgres"])
    assert r1.returncode == 0, f"initdb failed: {r1.stderr[-500:]}"
    r2 = _run(["su", "-", "postgres", "-c", f"{pg_bin}/pg_ctl -D {pg_data} -o \"-k {pg_sock} -p {port} -h 127.0.0.1\" -l {pg_data}/pg.log start"])
    assert r2.returncode == 0, f"pg_ctl start failed: {r2.stderr[-500:]}"
    # Run CREATE DATABASE separately (PostgreSQL forbids it inside a multi-statement transaction block).
    r3 = _run(["su", "-", "postgres", "-c", f"{pg_bin}/psql -v ON_ERROR_STOP=1 -h 127.0.0.1 -p {port} -U postgres -c \"CREATE DATABASE vietpayable;\""])
    assert r3.returncode == 0, f"CREATE DATABASE failed: {r3.stderr[-500:]}"
    r4 = _run(["su", "-", "postgres", "-c", f"{pg_bin}/psql -v ON_ERROR_STOP=1 -h 127.0.0.1 -p {port} -U postgres -c \"ALTER USER postgres WITH PASSWORD '{pw}';\""])
    assert r4.returncode == 0, f"ALTER USER failed: {r4.stderr[-500:]}"
    return pg_data, pg_sock, f"postgresql://postgres:{pw}@127.0.0.1:{port}/vietpayable"


def _pick_sample_files(data_root: Path) -> tuple[Path, Path]:
    xml_file = pdf_file = None
    for line in (data_root / "manifest.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row.get("split") == "dev" and row.get("channel") == "digital":
            dd = data_root / "dev" / row["document_id"]
            if xml_file is None:
                xml_file = dd / "invoice.xml"
            elif pdf_file is None:
                pdf_file = dd / "invoice.pdf"
                break
    assert xml_file and pdf_file, "Missing sample XML/PDF in dataset"
    return xml_file, pdf_file


def _run_playwright_flow(base_url: str, username: str, password: str, xml_file: Path, pdf_file: Path) -> dict[str, Any]:
    from playwright.sync_api import sync_playwright

    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    checks: dict[str, Any] = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 1366, "height": 840}, record_video_dir=str(DEMO_DIR))
        page = ctx.new_page()
        page.goto(base_url, wait_until="networkidle")
        page.fill("#u", username)
        page.fill("#p", password)
        page.click('button[type="submit"]')
        page.wait_for_selector("text=Invoice Inbox", timeout=15000)
        page.screenshot(path=str(DEMO_DIR / "01_inbox_empty.png"))
        page.set_input_files('input[type="file"]', str(xml_file))
        page.wait_for_selector("text=INV-", timeout=15000)
        time.sleep(3); page.click("button:has-text('Refresh')"); time.sleep(1)
        page.set_input_files('input[type="file"]', str(pdf_file))
        time.sleep(4); page.click("button:has-text('Refresh')"); time.sleep(1)
        page.screenshot(path=str(DEMO_DIR / "02_inbox_populated.png"))
        checks["inbox_rows_text"] = page.locator("tbody tr").count()
        page.locator("button:has-text('Review')").first.click()
        page.wait_for_selector("text=Review Workspace:", timeout=15000)
        time.sleep(1.5)
        page.screenshot(path=str(DEMO_DIR / "03_review_workspace.png"))
        page.fill("#fld-reason", "Verified invoice number during Playwright E2E")
        page.click("button:has-text('Save corrections')")
        page.wait_for_selector("text=Saved user corrections", timeout=15000)
        page.click("button:has-text('Approve invoice')")
        page.wait_for_selector("text=Invoice approved.", timeout=15000)
        page.screenshot(path=str(DEMO_DIR / "04_approved_audit.png"))
        page.click("button:has-text('Create ERPNext Draft')")
        page.wait_for_selector("text=ERPNext unavailable", timeout=15000)
        checks["erp_honest_503_shown"] = True
        page.screenshot(path=str(DEMO_DIR / "05_erp_unavailable_honest.png"))
        video_path = page.video.path() if page.video else None
        ctx.close(); browser.close()
    checks["video_path"] = str(video_path) if video_path else None
    checks["status"] = "PASS" if checks["inbox_rows_text"] >= 2 and checks["erp_honest_503_shown"] else "FAIL"
    return checks


def main() -> None:
    pg_bin = _setup_system()
    src_root, data_root = _unpack_inputs()
    web_dir = src_root / "apps" / "web"
    build_res = _run(["npm", "install", "--no-audit", "--no-fund"], cwd=web_dir, timeout=300)
    assert build_res.returncode == 0, f"npm install failed: {build_res.stderr[-800:]}"
    vite_res = _run(["npm", "run", "build"], cwd=web_dir, timeout=180)
    assert vite_res.returncode == 0, f"vite build failed: {vite_res.stderr[-800:]}"

    pg_port = _free_port()
    api_port = _free_port()
    pg_data, pg_sock, dsn = _start_postgres(pg_bin, pg_port)
    env = os.environ.copy()
    env.update({
        "VIETPAYABLE_ROOT": str(src_root),
        "PYTHONPATH": f"{src_root / 'src'}:{src_root}",
        "DATABASE_URL": dsn,
        "STORAGE_ROOT": str(Path(tempfile.mkdtemp(prefix="vp_store_"))),
        "AUTH_SECRET": secrets.token_hex(24),
        "API_HOST": "127.0.0.1",
        "API_PORT": str(api_port),
        "WEB_ORIGIN": f"http://127.0.0.1:{api_port}",
    })
    sys.path.insert(0, str(src_root / "src"))
    sys.path.insert(0, str(src_root))
    os.environ.update(env)
    from apps.api.auth import hash_password
    from domain.config import RuntimeSettings
    from workers.db import apply_migrations, get_conn

    settings = RuntimeSettings()
    migrations = apply_migrations(settings)
    pw_plain = secrets.token_urlsafe(12)
    with get_conn(settings) as conn:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (%s, %s, 'approver')",
            ("e2e_approver", hash_password(pw_plain)),
        )
        conn.commit()

    # Run real PostgreSQL concurrency/outbox/dead-letter integration suite first.
    pg_test_res = _run([sys.executable, "-m", "pytest", "-v", "tests/integration/test_pg_concurrency.py"], cwd=src_root, env=env, timeout=120)

    api_proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "apps.api.app:app", "--host", "127.0.0.1", "--port", str(api_port)],
        cwd=src_root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    worker_proc = subprocess.Popen(
        [sys.executable, "-c", "from domain.config import RuntimeSettings; from workers.runner import run_worker_forever; run_worker_forever(RuntimeSettings())"],
        cwd=src_root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        base_url = f"http://127.0.0.1:{api_port}"
        for _ in range(40):
            try:
                with urllib.request.urlopen(f"{base_url}/api/health", timeout=2) as r:
                    health = json.loads(r.read().decode("utf-8"))
                    break
            except Exception:
                time.sleep(0.25)
        else:
            raise RuntimeError("API health check timed out")
        xml_file, pdf_file = _pick_sample_files(data_root)
        pw_checks = _run_playwright_flow(base_url, "e2e_approver", pw_plain, xml_file, pdf_file)
    finally:
        api_proc.terminate()
        worker_proc.terminate()
        api_proc.wait(timeout=5)
        worker_proc.wait(timeout=5)
        _run(["su", "-", "postgres", "-c", f"{pg_bin}/pg_ctl -D {pg_data} stop -m fast"])
        shutil.rmtree(pg_data, ignore_errors=True)
        shutil.rmtree(pg_sock, ignore_errors=True)

    report = {
        "gate": "G7a-G8-FULLSTACK-E2E",
        "migrations_applied": migrations,
        "pg_integration_pytest": {
            "status": "PASS" if pg_test_res.returncode == 0 else "FAIL",
            "stdout": pg_test_res.stdout[-2000:],
            "stderr": pg_test_res.stderr[-1000:],
        },
        "health": health,
        "playwright": pw_checks,
        "erpnext_live_integration": "BLOCKED (no live ERPNext sandbox configured; verified honest HTTP 503 fail-closed)",
        "docker_runtime": "BLOCKED (docker daemon unavailable in Kaggle kernel)",
        "status": "PASS" if (pw_checks["status"] == "PASS" and pg_test_res.returncode == 0) else "FAIL",
    }
    out = OUT_DIR / "e2e_report.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    (OUT_DIR / "manifest.sha256").write_text(f"{digest}  {out.name}\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    if report["status"] != "PASS":
        sys.exit(1)


if __name__ == "__main__":
    main()
