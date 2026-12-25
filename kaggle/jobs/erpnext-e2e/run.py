"""G7a Kaggle CPU feasibility & E2E job: native ERPNext v15 (no Docker, no GPU, no mocks)."""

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

OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()
WORK_SRC = Path("/tmp/vp_erp_src")
BENCH_DIR = Path("/tmp/frappe-bench")
SITE = "vietpayable.localhost"


def _run(cmd: list[str] | str, timeout: int = 600, cwd: Path | None = None, shell: bool = False) -> dict[str, Any]:
    try:
        p = subprocess.run(cmd, cwd=cwd, shell=shell, capture_output=True, text=True, timeout=timeout)
        return {"ok": p.returncode == 0, "rc": p.returncode, "stdout": p.stdout[-1500:], "stderr": p.stderr[-1500:]}
    except Exception as exc:
        return {"ok": False, "rc": -1, "stdout": "", "stderr": f"{type(exc).__name__}: {exc}"}


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _write_report(report: dict[str, Any]) -> None:
    out = OUT_DIR / "erpnext_e2e_report.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "manifest.sha256").write_text(f"{hashlib.sha256(out.read_bytes()).hexdigest()}  {out.name}\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


def _install_system_deps(db_pw: str) -> dict[str, Any]:
    steps: dict[str, Any] = {}
    steps["apt_update"] = _run(["apt-get", "update", "-qq"], timeout=240)
    steps["apt_install"] = _run(
        ["apt-get", "install", "-y", "-qq", "mariadb-server", "mariadb-client", "libmysqlclient-dev",
         "redis-server", "git", "curl", "xvfb", "fontconfig", "postgresql", "postgresql-client"],
        timeout=420,
    )
    if not steps["apt_install"]["ok"]:
        return {"ok": False, "steps": steps}
    conf = Path("/etc/mysql/mariadb.conf.d/99-frappe.cnf")
    conf.write_text(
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
    steps["db_root_pw"] = _run(
        ["mariadb", "-e", f"ALTER USER 'root'@'localhost' IDENTIFIED VIA mysql_native_password USING PASSWORD('{db_pw}'); "
         f"CREATE USER IF NOT EXISTS 'root'@'127.0.0.1' IDENTIFIED BY '{db_pw}'; "
         f"GRANT ALL PRIVILEGES ON *.* TO 'root'@'127.0.0.1' WITH GRANT OPTION; FLUSH PRIVILEGES;"],
        timeout=30,
    )
    subprocess.Popen(["redis-server", "--port", "11000", "--bind", "127.0.0.1", "--save", "", "--appendonly", "no"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.Popen(["redis-server", "--port", "13000", "--bind", "127.0.0.1", "--save", "", "--appendonly", "no"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    steps["redis_ping"] = _run(["redis-cli", "-p", "11000", "ping"], timeout=10)
    steps["yarn_install"] = _run(["npm", "install", "-g", "yarn"], timeout=120)
    steps["uv_install"] = _run([sys.executable, "-m", "pip", "install", "-q", "uv", "frappe-bench"], timeout=240)
    steps["py312"] = _run(["uv", "python", "install", "3.12"], timeout=240)
    ok = steps["db_root_pw"]["ok"] and steps["redis_ping"]["ok"] and steps["uv_install"]["ok"] and steps["py312"]["ok"]
    return {"ok": ok, "steps": steps}


def _bootstrap_erpnext(db_pw: str, admin_pw: str) -> dict[str, Any]:
    steps: dict[str, Any] = {}
    py312 = _run(["uv", "python", "find", "3.12"], timeout=30)["stdout"].strip()
    if not py312:
        return {"ok": False, "reason": "Python 3.12 not found after uv install"}
    _run(["useradd", "-m", "-s", "/bin/bash", "frappe"], timeout=15)
    # Place bench inside /tmp for disk headroom (2.4 TB free) and grant frappe ownership.
    if BENCH_DIR.exists():
        shutil.rmtree(BENCH_DIR)
    BENCH_DIR.parent.mkdir(parents=True, exist_ok=True)
    steps["bench_init"] = _run(
        ["su", "-", "frappe", "-c",
         f"bench init {BENCH_DIR} --frappe-branch version-15 --python {py312} --skip-redis-config-generation --no-backups --skip-assets"],
        timeout=900,
    )
    if not steps["bench_init"]["ok"]:
        return {"ok": False, "py312": py312, "steps": steps}
    common = BENCH_DIR / "sites" / "common_site_config.json"
    cfg = json.loads(common.read_text(encoding="utf-8")) if common.is_file() else {}
    cfg.update({"redis_cache": "redis://127.0.0.1:13000", "redis_queue": "redis://127.0.0.1:11000", "redis_socketio": "redis://127.0.0.1:13000"})
    common.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    _run(["chown", "frappe:frappe", str(common)])
    steps["get_erpnext"] = _run(
        ["su", "-", "frappe", "-c", f"cd {BENCH_DIR} && bench get-app erpnext --branch version-15 --resolve-deps"],
        timeout=900,
    )
    if not steps["get_erpnext"]["ok"]:
        return {"ok": False, "steps": steps}
    steps["new_site"] = _run(
        ["su", "-", "frappe", "-c",
         f"cd {BENCH_DIR} && bench new-site {SITE} --db-host 127.0.0.1 --db-root-password '{db_pw}' "
         f"--admin-password '{admin_pw}' --install-app erpnext --no-mariadb-socket"],
        timeout=1200,
    )
    if not steps["new_site"]["ok"]:
        return {"ok": False, "steps": steps}
    _run(["bash", "-c", f"echo '127.0.0.1 {SITE}' >> /etc/hosts"])
    steps["default_site"] = _run(["su", "-", "frappe", "-c", f"cd {BENCH_DIR} && bench --site {SITE} set-config serve_default_site true"], timeout=30)
    steps["enable_api"] = _run(["su", "-", "frappe", "-c", f"cd {BENCH_DIR} && bench --site {SITE} set-config developer_mode 0"], timeout=30)
    return {"ok": True, "py312": py312, "steps": {k: {"ok": v["ok"], "rc": v["rc"]} for k, v in steps.items()}}


def _seed_and_get_keys() -> dict[str, Any]:
    seed_code = """
import json, frappe
from frappe.core.doctype.user.user import generate_keys
from frappe.desk.page.setup_wizard.setup_wizard import setup_complete

frappe.init(site="vietpayable.localhost")
frappe.connect()
frappe.set_user("Administrator")

if not frappe.db.exists("Company", "VietPayable Demo Mfg"):
    setup_complete({
        "language": "English", "country": "Vietnam", "timezone": "Asia/Ho_Chi_Minh",
        "currency": "VND", "full_name": "Admin", "email": "admin@example.com",
        "company_name": "VietPayable Demo Mfg", "company_abbr": "VPD",
        "chart_of_accounts": "Standard", "fy_start_date": "2026-01-01", "fy_end_date": "2026-12-31",
    })
    frappe.db.commit()

if not frappe.db.exists("Supplier", "Cong ty TNHH Co khi Tran Minh 078"):
    frappe.get_doc({"doctype": "Supplier", "supplier_name": "Cong ty TNHH Co khi Tran Minh 078", "supplier_group": "All Supplier Groups", "tax_id": "9999000078"}).insert()
if not frappe.db.exists("Item", "BRG-6205"):
    frappe.get_doc({"doctype": "Item", "item_code": "BRG-6205", "item_name": "Vong bi 6205", "item_group": "All Item Groups", "stock_uom": "Nos", "is_stock_item": 1, "is_purchase_item": 1}).insert()
wh = frappe.db.get_value("Warehouse", {"company": "VietPayable Demo Mfg", "is_group": 0}, "name")
po = frappe.get_doc({
    "doctype": "Purchase Order", "company": "VietPayable Demo Mfg",
    "supplier": "Cong ty TNHH Co khi Tran Minh 078", "currency": "VND",
    "schedule_date": "2026-06-30",
    "items": [{"item_code": "BRG-6205", "qty": 100, "rate": 150000, "warehouse": wh, "schedule_date": "2026-06-30"}],
}).insert()
po.submit()
pr = frappe.get_doc({
    "doctype": "Purchase Receipt", "company": "VietPayable Demo Mfg",
    "supplier": "Cong ty TNHH Co khi Tran Minh 078", "currency": "VND",
    "items": [{"item_code": "BRG-6205", "qty": 90, "rate": 150000, "warehouse": wh, "purchase_order": po.name, "purchase_order_item": po.items[0].name}],
}).insert()
pr.submit()
keys = generate_keys("Administrator")
api_key = frappe.db.get_value("User", "Administrator", "api_key")
frappe.db.commit()
print("SEED_RESULT=" + json.dumps({"company": "VietPayable Demo Mfg", "warehouse": wh, "po": po.name, "pr": pr.name, "api_key": api_key, "api_secret": keys["api_secret"]}))
"""
    script_path = Path("/tmp/seed_erpnext.py")
    script_path.write_text(seed_code, encoding="utf-8")
    _run(["chmod", "644", str(script_path)])
    res = _run(["su", "-", "frappe", "-c", f"cd {BENCH_DIR}/sites && {BENCH_DIR}/env/bin/python {script_path}"], timeout=300)
    script_path.unlink(missing_ok=True)
    for line in res["stdout"].splitlines():
        if line.startswith("SEED_RESULT="):
            return {"ok": True, **json.loads(line[len("SEED_RESULT="):])}
    return {"ok": False, "detail": res}


def _run_vietpayable_e2e(seed: dict[str, Any], erp_port: int, db_pw: str) -> dict[str, Any]:
    if WORK_SRC.exists():
        shutil.rmtree(WORK_SRC)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    shutil.copytree(manifests[0].parent / "vietpayable_src", WORK_SRC)
    _run([sys.executable, "-m", "pip", "install", "-q", "httpx", "pydantic", "pydantic-settings", "PyYAML", "defusedxml", "openpyxl"], timeout=180)
    os.environ["VIETPAYABLE_ROOT"] = str(WORK_SRC)
    os.environ["ERPNEXT_BASE_URL"] = f"http://{SITE}:{erp_port}"
    os.environ["ERPNEXT_API_KEY"] = seed["api_key"]
    os.environ["ERPNEXT_API_SECRET"] = seed["api_secret"]
    os.environ["ERPNEXT_COMPANY"] = seed["company"]
    sys.path.insert(0, str(WORK_SRC / "src"))

    from domain.config import RuntimeSettings
    from domain.financial import verify_invoice_arithmetic
    from domain.xml_parser import parse_invoice_xml
    from integrations.erpnext import ErpIntegrationError, ErpNextClient

    settings = RuntimeSettings()
    client = ErpNextClient(settings)
    po_live = client.fetch_po_and_receipt_state(seed["po"])
    xml_payload = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<HDon xmlns="urn:vietpayable:synthetic-einvoice:2.1.1"><DLHDon>'
        f'<TTChung><PBan>2.1.1</PBan><KHMSHDon>1</KHMSHDon><KHHDon>C26TAA</KHHDon><SHDon>0000901</SHDon><NLap>2026-06-15</NLap><DVTTe>VND</DVTTe><SoPO>{seed["po"]}</SoPO></TTChung>'
        '<NDHDon><NBan><Ten>Cong ty TNHH Co khi Tran Minh 078</Ten><MST>9999000078</MST></NBan>'
        '<NMua><Ten>VietPayable Demo Mfg</Ten><MST>9998000001</MST></NMua>'
        '<DSHHDVu><HHDVu><STT>1</STT><MHHDVu>BRG-6205</MHHDVu><THHDVu>Vong bi 6205</THHDVu><DVTinh>cai</DVTinh><SLuong>90</SLuong><DGia>150000</DGia><TLCKhau>0</TLCKhau><STCKhau>0</STCKhau><ThTien>13500000</ThTien><TSuat>0.08</TSuat></HHDVu></DSHHDVu>'
        '<TToan><TgTCThue>13500000</TgTCThue><TgTThue>1080000</TgTThue><TgTTTBSo>14580000</TgTTTBSo></TToan>'
        '</NDHDon></DLHDon></HDon>'
    ).encode("utf-8")
    doc = parse_invoice_xml(xml_payload, document_id="VP-E2E-ERP-0001")
    fin = verify_invoice_arithmetic(doc)
    ext_ref = doc.document_id
    payload = {
        "supplier": "Cong ty TNHH Co khi Tran Minh 078",
        "bill_date": "2026-06-15",
        "currency": "VND",
        "items": [{"item_code": "BRG-6205", "qty": 90, "rate": 150000, "purchase_order": seed["po"]}],
    }
    first = client.create_draft_purchase_invoice(payload, external_ref=ext_ref)
    second = client.create_draft_purchase_invoice(payload, external_ref=ext_ref)
    db_name = _run(["su", "-", "frappe", "-c", f"cd {BENCH_DIR} && bench --site {SITE} mariadb -N -e \"SELECT COUNT(*), docstatus FROM \\`tabPurchase Invoice\\` WHERE bill_no='{ext_ref}' GROUP BY docstatus;\""], timeout=30)

    # Verify fail-closed recovery on unreachable ERPNext endpoint.
    bad_client = ErpNextClient(RuntimeSettings(erpnext_base_url=f"http://127.0.0.1:{_free_port()}", erpnext_api_key="x", erpnext_api_secret="y", erpnext_timeout_seconds=2))
    fail_closed_ok = False
    try:
        bad_client.lookup_by_external_ref(ext_ref)
    except Exception:
        fail_closed_ok = True

    return {
        "status": "PASS" if (fin.valid and first.docstatus == 0 and second.already_existed and first.draft_id == second.draft_id and fail_closed_ok) else "FAIL",
        "po_live_name": po_live.get("name"),
        "xml_arithmetic_valid": fin.valid,
        "draft_id": first.draft_id,
        "draft_docstatus": first.docstatus,
        "idempotent_second_already_existed": second.already_existed,
        "idempotent_same_draft_id": first.draft_id == second.draft_id,
        "mariadb_verify_count_docstatus": db_name["stdout"].strip(),
        "fail_closed_unreachable_erp": fail_closed_ok,
    }


def main() -> None:
    t0 = time.perf_counter()
    db_pw = secrets.token_hex(12)
    admin_pw = secrets.token_hex(12)
    report: dict[str, Any] = {"gate": "G7a-ERPNEXT-NATIVE-CPU", "node": _run(["node", "--version"])["stdout"].strip()}
    sys_res = _install_system_deps(db_pw)
    report["system_deps"] = sys_res
    if not sys_res["ok"]:
        report["status"] = "BLOCKED"
        _write_report(report)
        return
    boot = _bootstrap_erpnext(db_pw, admin_pw)
    report["erpnext_bootstrap"] = boot
    if not boot["ok"]:
        report["status"] = "BLOCKED"
        _write_report(report)
        return
    seed = _seed_and_get_keys()
    if not seed.get("ok"):
        report["seed"] = seed
        report["status"] = "BLOCKED"
        _write_report(report)
        return
    report["seed_public"] = {k: seed[k] for k in ("company", "warehouse", "po", "pr")}
    erp_port = 8001
    srv = subprocess.Popen(
        ["su", "-", "frappe", "-c", f"cd {BENCH_DIR} && bench --site {SITE} serve --port {erp_port}"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        for _ in range(45):
            try:
                with urllib.request.urlopen(f"http://{SITE}:{erp_port}/api/method/ping", timeout=2) as r:
                    if r.status == 200:
                        break
            except Exception:
                time.sleep(1)
        e2e = _run_vietpayable_e2e(seed, erp_port, db_pw)
        report["e2e"] = e2e
        report["status"] = e2e["status"]
    finally:
        srv.terminate()
    report["elapsed_seconds"] = round(time.perf_counter() - t0, 2)
    _write_report(report)


if __name__ == "__main__":
    main()
