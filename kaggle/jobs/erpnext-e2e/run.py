"""G7a Kaggle CPU job: native ERPNext v15 E2E (reuses shared erpnext_bootstrap helper)."""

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


def _unpack_source() -> None:
    if WORK_SRC.exists():
        shutil.rmtree(WORK_SRC)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    shutil.copytree(manifests[0].parent / "vietpayable_src", WORK_SRC)
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "-q", "fastapi", "httpx", "pydantic",
         "pydantic-settings", "PyYAML", "defusedxml", "openpyxl", "psycopg[binary]", "pypdfium2"],
        check=True,
    )
    os.environ["VIETPAYABLE_ROOT"] = str(WORK_SRC)
    sys.path.insert(0, str(WORK_SRC))
    sys.path.insert(0, str(WORK_SRC / "src"))


def _write_artifacts(report: dict[str, Any], evidence: dict[str, Any] | None = None) -> None:
    rp = OUT_DIR / "erpnext_e2e_report.json"
    rp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    files = [rp]
    if evidence is not None:
        ep = OUT_DIR / "erpnext_api_evidence.json"
        ep.write_text(json.dumps(evidence, indent=2, ensure_ascii=False), encoding="utf-8")
        files.append(ep)
    (OUT_DIR / "manifest.sha256").write_text(
        "\n".join(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}" for f in files) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, indent=2, ensure_ascii=False), flush=True)


def main() -> None:
    t0 = time.perf_counter()
    _unpack_source()
    from integrations.erpnext_bootstrap import (
        BENCH_DIR,
        SITE,
        bootstrap_erpnext_site,
        install_erpnext_system_deps,
        seed_erpnext_site,
    )
    from integrations.erpnext_verification import verify_erpnext_draft_flow

    db_pw, admin_pw = secrets.token_hex(12), secrets.token_hex(12)
    report: dict[str, Any] = {"gate": "G7a-ERPNEXT-NATIVE-CPU"}
    report["system_deps"] = install_erpnext_system_deps(db_pw)
    if not report["system_deps"]["ok"]:
        report["status"] = "BLOCKED"
        return _write_artifacts(report)
    report["erpnext_bootstrap"] = bootstrap_erpnext_site(db_pw, admin_pw, report["system_deps"].get("node_bin_dir", "/usr/bin"))
    if not report["erpnext_bootstrap"]["ok"]:
        report["status"] = "BLOCKED"
        return _write_artifacts(report)
    seed = seed_erpnext_site()
    if not seed.get("ok"):
        report["seed"], report["status"] = seed, "BLOCKED"
        return _write_artifacts(report)
    report["seed_public"] = {k: seed[k] for k in ("company", "supplier", "item_code", "warehouse", "po", "pr")}
    erp_port = 8001
    srv = subprocess.Popen(
        ["su", "-", "frappe", "-c", f"cd {BENCH_DIR} && bench --site {SITE} serve --port {erp_port}"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    evidence: dict[str, Any] | None = None
    try:
        for _ in range(60):
            try:
                if urllib.request.urlopen(f"http://{SITE}:{erp_port}/api/method/ping", timeout=2).status == 200:
                    break
            except Exception:
                time.sleep(1)
        e2e, evidence = verify_erpnext_draft_flow(seed, f"http://{SITE}:{erp_port}", BENCH_DIR, SITE)
        report["e2e"], report["status"] = e2e, e2e["status"]
    finally:
        srv.terminate()
    report["elapsed_seconds"] = round(time.perf_counter() - t0, 2)
    _write_artifacts(report, evidence)


if __name__ == "__main__":
    main()
