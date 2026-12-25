"""Kaggle CPU job: run ruff, mypy, and pytest suites against source bundle."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()
WORK_ROOT = Path("/tmp/vp_test_src")


def _unpack_source() -> Path:
    if WORK_ROOT.exists():
        shutil.rmtree(WORK_ROOT)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    if manifests:
        unpacked = manifests[0].parent / "vietpayable_src"
        if unpacked.is_dir():
            shutil.copytree(unpacked, WORK_ROOT)
            os.environ["VIETPAYABLE_ROOT"] = str(WORK_ROOT)
            return WORK_ROOT
    found = sorted(Path("/kaggle/input").rglob("vietpayable_src.zip"))
    if not found:
        raise FileNotFoundError("Missing vietpayable_src/ or vietpayable_src.zip in /kaggle/input")
    WORK_ROOT.mkdir(parents=True)
    with zipfile.ZipFile(found[0], "r") as zf:
        zf.extractall(WORK_ROOT)
    os.environ["VIETPAYABLE_ROOT"] = str(WORK_ROOT)
    return WORK_ROOT


def _run(name: str, cmd: list[str], cwd: Path) -> dict[str, Any]:
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=600)
    return {
        "name": name,
        "command": " ".join(cmd),
        "rc": p.returncode,
        "status": "PASS" if p.returncode == 0 else "FAIL",
        "stdout": p.stdout[-4000:],
        "stderr": p.stderr[-2000:],
    }


def main() -> None:
    pkgs = [
        "pydantic", "pydantic-settings", "PyYAML", "defusedxml", "openpyxl",
        "fastapi", "httpx", "psycopg[binary]", "python-multipart",
        "pypdf", "pypdfium2", "pdfplumber", "pytest", "ruff", "mypy", "types-PyYAML",
    ]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pkgs], check=True)
    root = _unpack_source()
    results = [
        _run("ruff", [sys.executable, "-m", "ruff", "check", "src", "apps", "tests"], root),
        _run("mypy", [sys.executable, "-m", "mypy", "--explicit-package-bases", "src", "apps/api"], root),
        _run(
            "pytest",
            [sys.executable, "-m", "pytest", "-v", f"--junitxml={OUT_DIR / 'pytest.xml'}"],
            root,
        ),
    ]
    overall = "PASS" if all(r["status"] == "PASS" for r in results) else "FAIL"
    report = {"gate": "G5-UNIT-AND-QA", "status": overall, "checks": results}
    out = OUT_DIR / "business_test_report.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    freeze = subprocess.run([sys.executable, "-m", "pip", "freeze"], capture_output=True, text=True, check=False)
    if freeze.returncode == 0:
        (OUT_DIR / "requirements.lock").write_text(freeze.stdout, encoding="utf-8")
    h = hashlib.sha256(out.read_bytes()).hexdigest()
    (OUT_DIR / "manifest.sha256").write_text(f"{h}  {out.name}\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    if overall != "PASS":
        sys.exit(1)


if __name__ == "__main__":
    main()
