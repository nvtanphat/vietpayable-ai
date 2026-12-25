"""G7a Kaggle CPU job: native ERPNext v15 E2E (no Docker, no GPU, no mocks)."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()
WORK_SRC = Path("/tmp/vp_erp_src")
BENCH_DIR = Path("/tmp/frappe-bench")
UV_PY_DIR = Path("/opt/uv-python")
SITE = "vietpayable.localhost"


def _log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _run(cmd: list[str] | str, timeout: int = 600, cwd: Path | None = None, env: dict[str, str] | None = None) -> dict[str, Any]:
    try:
        p = subprocess.run(cmd, cwd=cwd, env={**os.environ, **(env or {})}, capture_output=True, text=True, timeout=timeout)
        return {"ok": p.returncode == 0, "rc": p.returncode, "stdout": p.stdout[-1500:], "stderr": p.stderr[-1500:]}
    except Exception as exc:
        return {"ok": False, "rc": -1, "stdout": "", "stderr": f"{type(exc).__name__}: {exc}"}


def _write_artifacts(report: dict[str, Any], evidence: dict[str, Any] | None = None) -> None:
    rp = OUT_DIR / "erpnext_e2e_report.json"
    rp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    files = [rp]
    if evidence is not None:
        ep = OUT_DIR / "erpnext_api_evidence.json"
        ep.write_text(json.dumps(evidence, indent=2, ensure_ascii=False), encoding="utf-8")
        files.append(ep)
    if (shot := OUT_DIR / "erpnext_draft_screenshot.png").is_file():
        files.append(shot)
    (OUT_DIR / "manifest.sha256").write_text("\n".join(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}" for f in files) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False), flush=True)


def _install_system_deps(db_pw: str) -> dict[str, Any]:
    steps: dict[str, Any] = {}
    _log("Installing MariaDB, Redis, yarn, uv, frappe-bench, Python 3.12...")
    steps["apt_update"] = _run(["apt-get", "update", "-qq"], timeout=240)
    steps["apt_install"] = _run(
        ["apt-get", "install", "-y", "-qq", "mariadb-server", "mariadb-client", "libmysqlclient-dev",
         "redis-server", "git", "curl", "xvfb", "fontconfig"], timeout=420,
    )
    if not steps["apt_install"]["ok"]:
        return {"ok": False, "steps": steps}
    Path("/etc/mysql/mariadb.conf.d/99-frappe.cnf").write_text(
        "[mysqld]\ncharacter-set-server=utf8mb4\ncollation-server=utf8mb4_unicode_ci\n"
        "innodb-file-per-table=1\nbind-address=127.0.0.1\n\n[mysql]\ndefault-character-set=utf8mb4\n",
        encoding="utf-8",
    )
    Path("/run/mysqld").mkdir(parents=True, exist_ok=True)
    _run(["chown", "-R", "mysql:mysql", "/run/mysqld", "/var/lib/mysql"])
    subprocess.Popen(["mariadbd", "--user=mysql", "--datadir=/var/lib/mysql", "--port=3306"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(30):
        if _run(["mariadb-admin", "ping", "--silent"], timeout=5)["ok"]:
            break
        time.sleep(1)
    sql = (
        f"ALTER USER 'root'@'localhost' IDENTIFIED VIA mysql_native_password USING PASSWORD('{db_pw}'); "
        f"CREATE USER IF NOT EXISTS 'root'@'127.0.0.1' IDENTIFIED BY '{db_pw}'; "
        f"GRANT ALL PRIVILEGES ON *.* TO 'root'@'127.0.0.1' WITH GRANT OPTION; FLUSH PRIVILEGES;"
    )
    steps["db_root_pw"] = _run(["mariadb", "-e", sql], timeout=30)
    for port in ("11000", "13000"):
        subprocess.Popen(["redis-server", "--port", port, "--bind", "127.0.0.1", "--save", "", "--appendonly", "no"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    steps["redis_ping"] = _run(["redis-cli", "-p", "11000", "ping"], timeout=10)
    steps["yarn_install"] = _run(["npm", "install", "-g", "yarn"], timeout=120)
    node_bin_dir = str(Path(shutil.which("node") or "/usr/bin/node").parent)
    for exe in ("node", "npm", "yarn", "npx"):
        found = shutil.which(exe) or str(Path(node_bin_dir) / exe)
        if Path(found).exists() and not Path(f"/usr/local/bin/{exe}").exists():
            os.symlink(found, f"/usr/local/bin/{exe}")
    if node_bin_dir not in ("/usr/bin", "/usr/local/bin", "/bin"):
        _run(["chmod", "-R", "a+rX", str(Path(node_bin_dir).parent)], timeout=60)
    steps["uv_install"] = _run([sys.executable, "-m", "pip", "install", "-q", "uv", "frappe-bench"], timeout=240)
    UV_PY_DIR.mkdir(parents=True, exist_ok=True)
    steps["py312"] = _run(["uv", "python", "install", "3.12"], timeout=240, env={"UV_PYTHON_INSTALL_DIR": str(UV_PY_DIR)})
    _run(["chmod", "-R", "a+rX", str(UV_PY_DIR)])
    _run(["useradd", "-m", "-s", "/bin/bash", "frappe"], timeout=15)
    steps["frappe_tools"] = _run(["su", "-", "frappe", "-c", f"export PATH={node_bin_dir}:/usr/local/bin:$PATH && node -v && yarn -v"], timeout=30)
    ok = all(steps[k]["ok"] for k in ("db_root_pw", "redis_ping", "uv_install", "py312", "frappe_tools"))
    return {"ok": ok, "node_bin_dir": node_bin_dir, "steps": {k: {"ok": v["ok"], "rc": v["rc"], "stderr": v["stderr"][-300:] if not v["ok"] else ""} for k, v in steps.items()}}


def _bootstrap_erpnext(db_pw: str, admin_pw: str, node_bin_dir: str) -> dict[str, Any]:
    steps: dict[str, Any] = {}
    py312 = _run(["uv", "python", "find", "3.12"], timeout=30, env={"UV_PYTHON_INSTALL_DIR": str(UV_PY_DIR)})["stdout"].strip()
    if not py312:
        return {"ok": False, "reason": "Python 3.12 not found in /opt/uv-python"}
    if BENCH_DIR.exists():
        shutil.rmtree(BENCH_DIR)
    uv_env = f"PATH={node_bin_dir}:/usr/local/bin:$PATH UV_PYTHON_INSTALL_DIR={UV_PY_DIR} UV_CACHE_DIR=/tmp/uv-cache"
    _log(f"Running bench init with {py312}...")
    steps["bench_init"] = _run(
        ["su", "-", "frappe", "-c", f"{uv_env} bench init {BENCH_DIR} --frappe-branch version-15 --python {py312} --skip-redis-config-generation --no-backups --skip-assets"],
        timeout=900,
    )
    if not steps["bench_init"]["ok"]:
        return {"ok": False, "py312": py312, "steps": steps}
    common = BENCH_DIR / "sites" / "common_site_config.json"
    cfg = json.loads(common.read_text(encoding="utf-8")) if common.is_file() else {}
    cfg.update({"redis_cache": "redis://127.0.0.1:13000", "redis_queue": "redis://127.0.0.1:11000", "redis_socketio": "redis://127.0.0.1:13000"})
    common.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    _run(["chown", "frappe:frappe", str(common)])
    help_out = _run(["bench", "get-app", "--help"], timeout=30)["stdout"]
    skip_flag = " --skip-assets" if "--skip-assets" in help_out else ""
    _log(f"Fetching ERPNext v15{skip_flag}...")
    steps["get_erpnext"] = _run(
        ["su", "-", "frappe", "-c", f"cd {BENCH_DIR} && {uv_env} bench get-app erpnext --branch version-15 --resolve-deps{skip_flag}"],
        timeout=1200,
    )
    if not steps["get_erpnext"]["ok"]:
        return {"ok": False, "steps": steps}
    _log("Creating ERPNext site...")
    steps["new_site"] = _run(
        ["su", "-", "frappe", "-c", f"cd {BENCH_DIR} && bench new-site {SITE} --db-host 127.0.0.1 --db-root-password '{db_pw}' --admin-password '{admin_pw}' --install-app erpnext --no-mariadb-socket"],
        timeout=1200,
    )
    if not steps["new_site"]["ok"]:
        return {"ok": False, "steps": steps}
    _run(["bash", "-c", f"echo '127.0.0.1 {SITE}' >> /etc/hosts"])
    steps["default_site"] = _run(["su", "-", "frappe", "-c", f"cd {BENCH_DIR} && bench --site {SITE} set-config serve_default_site true"], timeout=30)
    steps["disable_dev"] = _run(["su", "-", "frappe", "-c", f"cd {BENCH_DIR} && bench --site {SITE} set-config developer_mode 0"], timeout=30)
    return {"ok": True, "py312": py312, "skip_assets_used": bool(skip_flag), "steps": {k: {"ok": v["ok"], "rc": v["rc"]} for k, v in steps.items()}}


def _unpack_source() -> None:
    if WORK_SRC.exists():
        shutil.rmtree(WORK_SRC)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    shutil.copytree(manifests[0].parent / "vietpayable_src", WORK_SRC)
    _run([sys.executable, "-m", "pip", "install", "-q", "fastapi", "httpx", "pydantic", "pydantic-settings", "PyYAML", "defusedxml", "openpyxl", "psycopg[binary]", "pypdfium2"], timeout=240)
    os.environ["VIETPAYABLE_ROOT"] = str(WORK_SRC)
    sys.path.insert(0, str(WORK_SRC))
    sys.path.insert(0, str(WORK_SRC / "src"))


def _seed_erpnext() -> dict[str, Any]:
    from integrations.erpnext_seed import FRAPPE_SEED_SCRIPT

    script_path = Path("/tmp/seed_erpnext.py")
    script_path.write_text(FRAPPE_SEED_SCRIPT, encoding="utf-8")
    _run(["chmod", "644", str(script_path)])
    _log("Seeding Company, Supplier, Item, Warehouse, PO, PR, and API key...")
    res = _run(["su", "-", "frappe", "-c", f"cd {BENCH_DIR}/sites && {BENCH_DIR}/env/bin/python {script_path}"], timeout=300)
    script_path.unlink(missing_ok=True)
    for line in res["stdout"].splitlines():
        if line.startswith("SEED_RESULT="):
            return {"ok": True, **json.loads(line[len("SEED_RESULT="):])}
    return {"ok": False, "detail": res}


def main() -> None:
    t0 = time.perf_counter()
    db_pw, admin_pw = secrets.token_hex(12), secrets.token_hex(12)
    report: dict[str, Any] = {"gate": "G7a-ERPNEXT-NATIVE-CPU", "node": _run(["node", "--version"])["stdout"].strip()}
    report["system_deps"] = _install_system_deps(db_pw)
    if not report["system_deps"]["ok"]:
        report["status"] = "BLOCKED"
        return _write_artifacts(report)
    report["erpnext_bootstrap"] = _bootstrap_erpnext(db_pw, admin_pw, report["system_deps"].get("node_bin_dir", "/usr/bin"))
    if not report["erpnext_bootstrap"]["ok"]:
        report["status"] = "BLOCKED"
        return _write_artifacts(report)
    _unpack_source()
    seed = _seed_erpnext()
    if not seed.get("ok"):
        report["seed"], report["status"] = seed, "BLOCKED"
        return _write_artifacts(report)
    report["seed_public"] = {k: seed[k] for k in ("company", "supplier", "item_code", "warehouse", "po", "pr")}
    erp_port = 8001
    srv = subprocess.Popen(["su", "-", "frappe", "-c", f"cd {BENCH_DIR} && bench --site {SITE} serve --port {erp_port}"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    evidence: dict[str, Any] | None = None
    try:
        for _ in range(60):
            try:
                if urllib.request.urlopen(f"http://{SITE}:{erp_port}/api/method/ping", timeout=2).status == 200:
                    break
            except Exception:
                time.sleep(1)
        from integrations.erpnext_verification import verify_erpnext_draft_flow

        e2e, evidence = verify_erpnext_draft_flow(seed, f"http://{SITE}:{erp_port}", BENCH_DIR, SITE)
        report["e2e"], report["status"] = e2e, e2e["status"]
    finally:
        srv.terminate()
    report["elapsed_seconds"] = round(time.perf_counter() - t0, 2)
    _write_artifacts(report, evidence)


if __name__ == "__main__":
    main()
