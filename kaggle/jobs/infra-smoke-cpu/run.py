"""G0 CPU infrastructure feasibility probe executed on Kaggle."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()


def run_cmd(cmd: list[str], timeout: int = 120) -> dict[str, Any]:
    """Run subprocess safely and return trimmed stdout/stderr metadata."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return {
            "ok": p.returncode == 0,
            "rc": p.returncode,
            "stdout": p.stdout.strip()[-1200:],
            "stderr": p.stderr.strip()[-1200:],
        }
    except Exception as exc:
        return {"ok": False, "rc": -1, "stdout": "", "stderr": f"{type(exc).__name__}: {exc}"}


def probe_system() -> dict[str, Any]:
    mem_gb = None
    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        for line in meminfo.read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                mem_gb = round(int(line.split()[1]) / (1024 * 1024), 2)
                break
    return {
        "python": sys.version,
        "platform": platform.platform(),
        "cpu_count": os.cpu_count(),
        "ram_gb": mem_gb,
        "disk_working_free_gb": round(shutil.disk_usage(OUT_DIR).free / (1024**3), 2),
        "disk_tmp_free_gb": round(shutil.disk_usage(tempfile.gettempdir()).free / (1024**3), 2),
        "uid": os.getuid() if hasattr(os, "getuid") else None,
    }


def probe_binaries() -> dict[str, Any]:
    names = ["node", "npm", "npx", "psql", "initdb", "pg_ctl", "redis-server", "mariadbd", "mysqld", "bench", "docker", "chromium", "google-chrome"]
    found = {n: shutil.which(n) for n in names}
    versions: dict[str, Any] = {}
    for n in ("node", "npm", "psql", "docker"):
        if found[n]:
            versions[n] = run_cmd([n, "--version"], timeout=15)
    return {"paths": found, "versions": versions}


def probe_postgres() -> dict[str, Any]:
    """Check existing or apt-installable PostgreSQL and execute SQL round-trip."""
    result: dict[str, Any] = {"installed_before": bool(shutil.which("psql") or Path("/usr/lib/postgresql").is_dir())}
    if not result["installed_before"] and shutil.which("apt-get"):
        run_cmd(["apt-get", "update", "-qq"], timeout=180)
        result["apt_install"] = run_cmd(
            ["apt-get", "install", "-y", "-qq", "postgresql", "postgresql-client"], timeout=240
        )
    pg_bins = sorted(Path("/usr/lib/postgresql").glob("*/bin/initdb"))
    if not pg_bins:
        return {**result, "status": "BLOCKED", "reason": "initdb not found"}
    pg_bin = pg_bins[-1].parent
    pg_data = Path(tempfile.mkdtemp(prefix="pg_smoke_"))
    pg_sock = Path(tempfile.mkdtemp(prefix="pg_sock_"))
    port = _free_port()
    user_prefix = ["su", "-", "postgres", "-c"] if hasattr(os, "getuid") and os.getuid() == 0 else None
    if user_prefix:
        run_cmd(["chown", "-R", "postgres:postgres", str(pg_data), str(pg_sock)])
        init_res = run_cmd([*user_prefix, f"{pg_bin}/initdb -D {pg_data} --auth=trust -U postgres"], timeout=60)
        start_res = run_cmd([*user_prefix, f"{pg_bin}/pg_ctl -D {pg_data} -o \"-k {pg_sock} -p {port} -h 127.0.0.1\" -l {pg_data}/pg.log start"], timeout=60)
        sql_res = run_cmd([*user_prefix, f"{pg_bin}/psql -h 127.0.0.1 -p {port} -U postgres -c \"SELECT version(), 1+1 AS check_val;\""], timeout=30)
        run_cmd([*user_prefix, f"{pg_bin}/pg_ctl -D {pg_data} stop -m fast"], timeout=30)
    else:
        init_res = run_cmd([str(pg_bin / "initdb"), "-D", str(pg_data), "--auth=trust", "-U", "postgres"], timeout=60)
        start_res = run_cmd([str(pg_bin / "pg_ctl"), "-D", str(pg_data), "-o", f"-k {pg_sock} -p {port} -h 127.0.0.1", "-l", str(pg_data / "pg.log"), "start"], timeout=60)
        sql_res = run_cmd([str(pg_bin / "psql"), "-h", "127.0.0.1", "-p", str(port), "-U", "postgres", "-c", "SELECT version(), 1+1 AS check_val;"], timeout=30)
        run_cmd([str(pg_bin / "pg_ctl"), "-D", str(pg_data), "stop", "-m", "fast"], timeout=30)
    shutil.rmtree(pg_data, ignore_errors=True)
    shutil.rmtree(pg_sock, ignore_errors=True)
    ok = init_res["ok"] and start_res["ok"] and sql_res["ok"]
    return {**result, "pg_bin": str(pg_bin), "init": init_res["ok"], "start": start_res["ok"], "sql": sql_res, "status": "PASS" if ok else "FAIL"}


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def probe_fastapi_loopback() -> dict[str, Any]:
    """Verify FastAPI + Uvicorn + loopback HTTP health check."""
    import urllib.request

    try:
        import fastapi  # noqa: F401
        import uvicorn
    except ImportError:
        run_cmd([sys.executable, "-m", "pip", "install", "-q", "fastapi", "uvicorn"], timeout=180)
        import fastapi  # noqa: F401
        import uvicorn
    from fastapi import FastAPI

    app = FastAPI()

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(30):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as resp:
                    return {"status": "PASS", "code": resp.status, "body": resp.read().decode("utf-8")}
            except Exception:
                time.sleep(0.2)
        return {"status": "FAIL", "reason": "loopback health timeout"}
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def probe_playwright() -> dict[str, Any]:
    """Install Playwright + Chromium system deps and capture loopback screenshot."""
    res = run_cmd([sys.executable, "-c", "import playwright; print(playwright.__file__)"], timeout=30)
    if not res["ok"]:
        install = run_cmd([sys.executable, "-m", "pip", "install", "-q", "playwright"], timeout=180)
        if not install["ok"]:
            return {"status": "BLOCKED", "pip_install": install}
    deps_res = run_cmd([sys.executable, "-m", "playwright", "install-deps", "chromium"], timeout=240)
    browser_install = run_cmd([sys.executable, "-m", "playwright", "install", "chromium"], timeout=240)
    check = run_cmd([
        sys.executable, "-c",
        "from playwright.sync_api import sync_playwright\n"
        "with sync_playwright() as p:\n"
        "  b=p.chromium.launch(headless=True, args=['--no-sandbox'])\n"
        "  pg=b.new_page(); pg.set_content('<h1>VietPayable</h1>')\n"
        "  pg.screenshot(path='/kaggle/working/pw_smoke.png')\n"
        "  print(pg.text_content('h1')); b.close()",
    ], timeout=60)
    return {"deps_ok": deps_res["ok"], "install_ok": browser_install["ok"], "run": check, "status": "PASS" if check["ok"] else "BLOCKED"}


def probe_source_handoff() -> dict[str, Any]:
    """Verify source bundle dataset mount and SHA-256 integrity across Kaggle jobs."""
    inputs = sorted(Path("/kaggle/input").rglob("source_manifest.json")) if Path("/kaggle/input").is_dir() else []
    if not inputs:
        return {"status": "NOT_MOUNTED"}
    manifest_path = inputs[0]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    unpacked_dir = manifest_path.parent / "vietpayable_src"
    files_map = manifest.get("files_sha256", {})
    if unpacked_dir.is_dir() and files_map:
        mismatches = [
            rel for rel, exp in files_map.items()
            if not (unpacked_dir / rel).is_file() or hashlib.sha256((unpacked_dir / rel).read_bytes()).hexdigest() != exp
        ]
        return {
            "status": "PASS" if not mismatches else "FAIL",
            "mode": "unpacked_dir",
            "files_checked": len(files_map),
            "mismatches": mismatches[:10],
            "commit": manifest.get("commit"),
        }
    archive_path = manifest_path.parent / "vietpayable_src.zip"
    if not archive_path.is_file():
        return {"status": "FAIL", "reason": "neither vietpayable_src/ nor vietpayable_src.zip found"}
    actual = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    ok = actual == manifest.get("sha256")
    return {"status": "PASS" if ok else "FAIL", "mode": "zip", "sha256_match": ok, "commit": manifest.get("commit")}


def probe_erpnext_and_docker() -> dict[str, Any]:
    """Report honest feasibility for native ERPNext/Frappe/MariaDB/Redis and Docker."""
    docker_info = run_cmd(["docker", "info"], timeout=20) if shutil.which("docker") else {"ok": False, "stderr": "docker binary missing"}
    mariadb = bool(shutil.which("mariadbd") or shutil.which("mysqld"))
    redis = bool(shutil.which("redis-server"))
    bench = bool(shutil.which("bench"))
    return {
        "docker_daemon": {"status": "PASS" if docker_info["ok"] else "BLOCKED", "detail": docker_info},
        "erpnext_native": {
            "mariadb_present": mariadb,
            "redis_present": redis,
            "frappe_bench_present": bench,
            "status": "PASS" if (mariadb and redis and bench) else "BLOCKED",
            "note": "Real ERPNext sandbox requires MariaDB, Redis, Frappe/bench or approved external sandbox URL/credentials.",
        },
        "interactive_live_ingress": {
            "status": "BLOCKED",
            "note": "Kaggle CLI runs batch kernels without permanent authenticated ingress; recorded Playwright demo is mandatory.",
        },
    }


def write_manifest(paths: list[Path]) -> None:
    lines = []
    for p in paths:
        if p.is_file():
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            lines.append(f"{h}  {p.name}")
    (OUT_DIR / "manifest.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    report = {
        "gate": "G0-CPU",
        "system": probe_system(),
        "binaries": probe_binaries(),
        "source_handoff": probe_source_handoff(),
        "postgres": probe_postgres(),
        "fastapi_loopback": probe_fastapi_loopback(),
        "playwright": probe_playwright(),
        "services": probe_erpnext_and_docker(),
    }
    out = OUT_DIR / "infra_cpu_report.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    write_manifest([out, OUT_DIR / "pw_smoke.png"])
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
