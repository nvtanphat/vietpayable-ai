"""Reusable native ERPNext v15 CPU bootstrap helpers for Kaggle E2E kernels."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

BENCH_DIR = Path("/tmp/frappe-bench")
UV_PY_DIR = Path("/opt/uv-python")
SITE = "vietpayable.localhost"


def _log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def run_cmd(
    cmd: list[str] | str,
    timeout: int = 600,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run a subprocess cleanly and capture bounded stdout/stderr."""
    try:
        p = subprocess.run(cmd, cwd=cwd, env={**os.environ, **(env or {})}, capture_output=True, text=True, timeout=timeout)
        return {"ok": p.returncode == 0, "rc": p.returncode, "stdout": p.stdout[-1500:], "stderr": p.stderr[-1500:]}
    except Exception as exc:
        return {"ok": False, "rc": -1, "stdout": "", "stderr": f"{type(exc).__name__}: {exc}"}


def install_erpnext_system_deps(db_pw: str) -> dict[str, Any]:
    """Install MariaDB, Redis, yarn, uv, frappe-bench, Python 3.12 and start DB/Redis."""
    steps: dict[str, Any] = {}
    _log("Installing MariaDB, Redis, yarn, uv, frappe-bench, Python 3.12...")
    steps["apt_update"] = run_cmd(["apt-get", "update", "-qq"], timeout=240)
    steps["apt_install"] = run_cmd(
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
    run_cmd(["chown", "-R", "mysql:mysql", "/run/mysqld", "/var/lib/mysql"])
    subprocess.Popen(["mariadbd", "--user=mysql", "--datadir=/var/lib/mysql", "--port=3306"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(30):
        if run_cmd(["mariadb-admin", "ping", "--silent"], timeout=5)["ok"]:
            break
        time.sleep(1)
    sql = (
        f"ALTER USER 'root'@'localhost' IDENTIFIED VIA mysql_native_password USING PASSWORD('{db_pw}'); "
        f"CREATE USER IF NOT EXISTS 'root'@'127.0.0.1' IDENTIFIED BY '{db_pw}'; "
        f"GRANT ALL PRIVILEGES ON *.* TO 'root'@'127.0.0.1' WITH GRANT OPTION; FLUSH PRIVILEGES;"
    )
    steps["db_root_pw"] = run_cmd(["mariadb", "-e", sql], timeout=30)
    for port in ("11000", "13000"):
        subprocess.Popen(["redis-server", "--port", port, "--bind", "127.0.0.1", "--save", "", "--appendonly", "no"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    steps["redis_ping"] = run_cmd(["redis-cli", "-p", "11000", "ping"], timeout=10)
    steps["yarn_install"] = run_cmd(["npm", "install", "-g", "yarn"], timeout=120)
    node_bin_dir = str(Path(shutil.which("node") or "/usr/bin/node").parent)
    for exe in ("node", "npm", "yarn", "npx"):
        found = shutil.which(exe) or str(Path(node_bin_dir) / exe)
        if Path(found).exists() and not Path(f"/usr/local/bin/{exe}").exists():
            os.symlink(found, f"/usr/local/bin/{exe}")
    if node_bin_dir not in ("/usr/bin", "/usr/local/bin", "/bin"):
        run_cmd(["chmod", "-R", "a+rX", str(Path(node_bin_dir).parent)], timeout=60)
    steps["uv_install"] = run_cmd([sys.executable, "-m", "pip", "install", "-q", "uv", "frappe-bench"], timeout=240)
    UV_PY_DIR.mkdir(parents=True, exist_ok=True)
    steps["py312"] = run_cmd(["uv", "python", "install", "3.12"], timeout=240, env={"UV_PYTHON_INSTALL_DIR": str(UV_PY_DIR)})
    run_cmd(["chmod", "-R", "a+rX", str(UV_PY_DIR)])
    run_cmd(["useradd", "-m", "-s", "/bin/bash", "frappe"], timeout=15)
    steps["frappe_tools"] = run_cmd(["su", "-", "frappe", "-c", f"export PATH={node_bin_dir}:/usr/local/bin:$PATH && node -v && yarn -v"], timeout=30)
    ok = all(steps[k]["ok"] for k in ("db_root_pw", "redis_ping", "uv_install", "py312", "frappe_tools"))
    return {"ok": ok, "node_bin_dir": node_bin_dir, "steps": {k: {"ok": v["ok"], "rc": v["rc"]} for k, v in steps.items()}}


def bootstrap_erpnext_site(db_pw: str, admin_pw: str, node_bin_dir: str) -> dict[str, Any]:
    """Initialize Frappe v15 bench, install ERPNext v15, and create site."""
    py312 = run_cmd(["uv", "python", "find", "3.12"], timeout=30, env={"UV_PYTHON_INSTALL_DIR": str(UV_PY_DIR)})["stdout"].strip()
    if not py312:
        return {"ok": False, "reason": "Python 3.12 not found in /opt/uv-python"}
    if BENCH_DIR.exists():
        shutil.rmtree(BENCH_DIR)
    uv_env = f"PATH={node_bin_dir}:/usr/local/bin:$PATH UV_PYTHON_INSTALL_DIR={UV_PY_DIR} UV_CACHE_DIR=/tmp/uv-cache"
    _log(f"Running bench init with {py312}...")
    r1 = run_cmd(["su", "-", "frappe", "-c", f"{uv_env} bench init {BENCH_DIR} --frappe-branch version-15 --python {py312} --skip-redis-config-generation --no-backups --skip-assets"], timeout=900)
    if not r1["ok"]:
        return {"ok": False, "step": "bench_init", "detail": r1}
    common = BENCH_DIR / "sites" / "common_site_config.json"
    cfg = json.loads(common.read_text(encoding="utf-8")) if common.is_file() else {}
    cfg.update({"redis_cache": "redis://127.0.0.1:13000", "redis_queue": "redis://127.0.0.1:11000", "redis_socketio": "redis://127.0.0.1:13000"})
    common.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    run_cmd(["chown", "frappe:frappe", str(common)])
    help_out = run_cmd(["bench", "get-app", "--help"], timeout=30)["stdout"]
    skip_flag = " --skip-assets" if "--skip-assets" in help_out else ""
    _log(f"Fetching ERPNext v15{skip_flag}...")
    r2 = run_cmd(["su", "-", "frappe", "-c", f"cd {BENCH_DIR} && {uv_env} bench get-app erpnext --branch version-15 --resolve-deps{skip_flag}"], timeout=1200)
    if not r2["ok"]:
        return {"ok": False, "step": "get_erpnext", "detail": r2}
    _log("Creating ERPNext site...")
    r3 = run_cmd(["su", "-", "frappe", "-c", f"cd {BENCH_DIR} && bench new-site {SITE} --db-host 127.0.0.1 --db-root-password '{db_pw}' --admin-password '{admin_pw}' --install-app erpnext --no-mariadb-socket"], timeout=1200)
    if not r3["ok"]:
        return {"ok": False, "step": "new_site", "detail": r3}
    run_cmd(["bash", "-c", f"echo '127.0.0.1 {SITE}' >> /etc/hosts"])
    run_cmd(["su", "-", "frappe", "-c", f"cd {BENCH_DIR} && bench --site {SITE} set-config serve_default_site true"], timeout=30)
    run_cmd(["su", "-", "frappe", "-c", f"cd {BENCH_DIR} && bench --site {SITE} set-config developer_mode 0"], timeout=30)
    return {"ok": True, "py312": py312, "skip_assets_used": bool(skip_flag)}


def seed_erpnext_from_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """Seed Company, custom UOMs, Supplier, Items, Warehouse, PO, PR matching a real invoice spec."""
    from integrations.erpnext_seed import build_dynamic_frappe_seed_script

    script_path = Path("/tmp/seed_erpnext_dyn.py")
    script_path.write_text(build_dynamic_frappe_seed_script(spec), encoding="utf-8")
    run_cmd(["chmod", "644", str(script_path)])
    res = run_cmd(["su", "-", "frappe", "-c", f"cd {BENCH_DIR}/sites && {BENCH_DIR}/env/bin/python {script_path}"], timeout=300)
    script_path.unlink(missing_ok=True)
    for line in res["stdout"].splitlines():
        if line.startswith("SEED_RESULT="):
            return {"ok": True, **json.loads(line[len("SEED_RESULT="):])}
    return {"ok": False, "detail": res}


def seed_erpnext_site() -> dict[str, Any]:
    """Seed Company, Supplier, Item, Warehouse, PO, PR, and Administrator API key."""
    from integrations.erpnext_seed import FRAPPE_SEED_SCRIPT

    script_path = Path("/tmp/seed_erpnext.py")
    script_path.write_text(FRAPPE_SEED_SCRIPT, encoding="utf-8")
    run_cmd(["chmod", "644", str(script_path)])
    res = run_cmd(["su", "-", "frappe", "-c", f"cd {BENCH_DIR}/sites && {BENCH_DIR}/env/bin/python {script_path}"], timeout=300)
    script_path.unlink(missing_ok=True)
    for line in res["stdout"].splitlines():
        if line.startswith("SEED_RESULT="):
            return {"ok": True, **json.loads(line[len("SEED_RESULT="):])}
    return {"ok": False, "detail": res}
