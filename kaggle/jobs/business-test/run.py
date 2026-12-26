"""Kaggle CPU job: run ruff, mypy, pytest, security scan, and emit transitive requirements.lock."""

from __future__ import annotations

import hashlib
import importlib.metadata as imeta
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from collections import deque
from pathlib import Path
from typing import Any

OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()
WORK_ROOT = Path("/tmp/vp_test_src")
_DIRECT_PKGS = [
    "pydantic", "pydantic-settings", "PyYAML", "defusedxml", "openpyxl",
    "fastapi", "uvicorn", "httpx", "psycopg", "psycopg-binary", "python-multipart",
    "Pillow", "pypdf", "pypdfium2", "pdfplumber", "numpy", "opencv-python-headless",
    "transformers", "peft", "accelerate", "scikit-learn", "pytest", "ruff", "mypy", "types-PyYAML",
]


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
        "name": name, "command": " ".join(cmd), "rc": p.returncode,
        "status": "PASS" if p.returncode == 0 else "FAIL",
        "stdout": p.stdout[-4000:], "stderr": p.stderr[-2000:],
    }


def _secret_and_import_scan(root: Path) -> dict[str, Any]:
    bad: list[tuple[str, str]] = []
    pats = [
        re.compile(r"AKIA[0-9A-Z]{16}"),
        re.compile(r"sk-[A-Za-z0-9]{20,}"),
        re.compile(r"^\s*(?:import|from)\s+(?:fitz|reportlab)\b", re.M),
    ]
    for d in ("src", "apps", "configs", "tests"):
        base = root / d
        if not base.is_dir():
            continue
        for p in base.rglob("*"):
            if p.is_file() and p.suffix in {".py", ".ts", ".tsx", ".yaml", ".json"}:
                txt = p.read_text(encoding="utf-8", errors="replace")
                for pat in pats:
                    if pat.search(txt):
                        bad.append((p.relative_to(root).as_posix(), pat.pattern))
    return {"name": "security_import_scan", "command": "regex_scan", "rc": 0 if not bad else 1, "status": "PASS" if not bad else "FAIL", "stdout": json.dumps(bad), "stderr": ""}


def _write_transitive_lock(out_path: Path) -> int:
    seen: dict[str, str] = {}
    q: deque[str] = deque(_DIRECT_PKGS)
    while q:
        pkg = q.popleft()
        norm = re.sub(r"[-_.]+", "-", pkg).lower()
        if norm in seen:
            continue
        try:
            dist = imeta.distribution(pkg)
        except imeta.PackageNotFoundError:
            continue
        seen[norm] = f"{dist.metadata['Name']}=={dist.version}"
        for req in dist.requires or []:
            if "extra ==" in req:
                continue
            dep = re.split(r"[<>=!;\[ ]", req, maxsplit=1)[0].strip()
            if dep:
                q.append(dep)
    header = [
        "# Transitive dependency closure generated from Kaggle Python runtime (excluding unrelated image packages).",
        "# GPU serving also uses CUDA torch & bitsandbytes (see docs/runbook.md; torchao==0.10.0 uninstalled for peft>=0.21).",
    ]
    lines = header + [seen[k] for k in sorted(seen)]
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(seen)


def main() -> None:
    install_pkgs = ["pydantic", "pydantic-settings", "PyYAML", "defusedxml", "openpyxl", "fastapi", "httpx", "psycopg[binary]", "python-multipart", "pypdf", "pypdfium2", "pdfplumber", "pytest", "ruff", "mypy", "types-PyYAML"]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *install_pkgs], check=True)
    root = _unpack_source()
    results = [
        _run("ruff", [sys.executable, "-m", "ruff", "check", "src", "apps", "tests"], root),
        _run("mypy", [sys.executable, "-m", "mypy", "--explicit-package-bases", "src", "apps/api"], root),
        _run("pytest", [sys.executable, "-m", "pytest", "-v", f"--junitxml={OUT_DIR / 'pytest.xml'}"], root),
        _secret_and_import_scan(root),
    ]
    lock_n = _write_transitive_lock(OUT_DIR / "requirements.lock")
    overall = "PASS" if all(r["status"] == "PASS" for r in results) else "FAIL"
    report = {"gate": "G5-UNIT-AND-QA", "status": overall, "transitive_lock_packages": lock_n, "checks": results}
    out = OUT_DIR / "business_test_report.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    h = hashlib.sha256(out.read_bytes()).hexdigest()
    lh = hashlib.sha256((OUT_DIR / "requirements.lock").read_bytes()).hexdigest()
    (OUT_DIR / "manifest.sha256").write_text(f"{h}  {out.name}\n{lh}  requirements.lock\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    if overall != "PASS":
        sys.exit(1)


if __name__ == "__main__":
    main()
