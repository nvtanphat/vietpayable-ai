"""Kaggle CLI controller for VietPayable AI (no hardcoded secrets or owners)."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "configs" / "kaggle.yaml"
LEDGER_PATH = ROOT / "GPU_BUDGET_LEDGER.json"


@dataclass(frozen=True)
class KaggleAuth:
    username: str
    env: dict[str, str]


def load_config() -> dict[str, Any]:
    return yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))


def resolve_auth() -> KaggleAuth:
    """Resolve single pinned Kaggle account from env without printing secrets."""
    env = os.environ.copy()
    accounts_file = env.get("KAGGLE_ACCOUNTS_FILE", "")
    alias = env.get("KAGGLE_ACCOUNT_ALIAS", "")
    if accounts_file and alias:
        raw = json.loads(Path(accounts_file).read_text(encoding="utf-8"))
        acct = raw.get(alias)
        if not isinstance(acct, dict) or not acct.get("username") or not acct.get("key"):
            raise RuntimeError(f"Alias '{alias}' missing valid credentials in accounts file")
        env.pop("KAGGLE_CONFIG_DIR", None)
        env.pop("KAGGLE_API_TOKEN", None)
        env["KAGGLE_USERNAME"] = acct["username"]
        env["KAGGLE_KEY"] = acct["key"]
        return KaggleAuth(username=acct["username"], env=env)
    cfg_dir = Path(env["KAGGLE_CONFIG_DIR"]) if env.get("KAGGLE_CONFIG_DIR") else Path.home() / ".kaggle"
    if env.get("KAGGLE_USERNAME") and env.get("KAGGLE_KEY"):
        return KaggleAuth(username=env["KAGGLE_USERNAME"], env=env)
    kj = cfg_dir / "kaggle.json"
    if kj.is_file():
        data = json.loads(kj.read_text(encoding="utf-8"))
        return KaggleAuth(username=data["username"], env=env)
    raise RuntimeError("Missing Kaggle auth config (set KAGGLE_ACCOUNTS_FILE+ALIAS or KAGGLE_CONFIG_DIR)")


def run_cli(args: list[str], auth: KaggleAuth) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["kaggle", *args], env=auth.env, capture_output=True, text=True)


def check_quota(auth: KaggleAuth) -> dict[str, Any]:
    proc = run_cli(["quota", "--format", "json"], auth)
    if proc.returncode != 0:
        raise RuntimeError(f"kaggle quota failed: {(proc.stderr or proc.stdout).strip()}")
    start = proc.stdout.find("[")
    items = json.loads(proc.stdout[start:]) if start >= 0 else []
    gpu = next((i for i in items if str(i.get("resource", "")).upper() == "GPU"), {})
    tpu = next((i for i in items if str(i.get("resource", "")).upper() == "TPU"), {})
    return {"gpu": gpu, "tpu": tpu}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def bundle_source(out_dir: Path) -> dict[str, Any]:
    """Zip tracked source/configs with per-file SHA-256 manifest (Kaggle auto-extracts zips)."""
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    archive = out_dir / "vietpayable_src.zip"
    include_roots = ("src", "apps", "configs", "infra", "tests", "pyproject.toml", "AGENTS.md")
    skip_parts = {"__pycache__", "node_modules", ".venv", ".pytest_cache", ".mypy_cache", "dist", "build"}
    file_hashes: dict[str, str] = {}
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in include_roots:
            target = ROOT / item
            if target.is_file():
                rel = target.relative_to(ROOT).as_posix()
                zf.write(target, rel)
                file_hashes[rel] = sha256_file(target)
            elif target.is_dir():
                for fp in sorted(target.rglob("*")):
                    if fp.is_file() and not (set(fp.parts) & skip_parts):
                        rel = fp.relative_to(ROOT).as_posix()
                        zf.write(fp, rel)
                        file_hashes[rel] = sha256_file(fp)
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True
    ).stdout.strip()
    meta: dict[str, Any] = {
        "archive": str(archive),
        "sha256": sha256_file(archive),
        "commit": commit or "unknown",
        "file_count": len(file_hashes),
        "files_sha256": file_hashes,
    }
    (out_dir / "source_manifest.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return {"archive": str(archive), "sha256": meta["sha256"], "commit": meta["commit"], "file_count": len(file_hashes)}


def upload_dataset(folder: Path, slug: str, title: str, message: str, auth: KaggleAuth) -> str:
    """Create or version a private Kaggle dataset."""
    meta = {
        "title": title,
        "id": f"{auth.username}/{slug}",
        "licenses": [{"name": "other"}],
    }
    (folder / "dataset-metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    check = run_cli(["datasets", "status", f"{auth.username}/{slug}"], auth)
    if check.returncode == 0:
        cmd = ["datasets", "version", "-p", str(folder), "-m", message, "-r", "zip", "-t"]
    else:
        cmd = ["datasets", "create", "-p", str(folder), "-r", "zip", "-t"]
    proc = run_cli(cmd, auth)
    if proc.returncode != 0:
        raise RuntimeError(f"dataset upload failed: {(proc.stderr or proc.stdout).strip()}")
    return f"{auth.username}/{slug}"


def push_job(job_name: str, extra_datasets: list[str], auth: KaggleAuth, kernel_sources: list[str] | None = None) -> dict[str, Any]:
    cfg = load_config()
    job, defaults = cfg["jobs"][job_name], cfg["defaults"]
    used_h = float(json.loads(LEDGER_PATH.read_text(encoding="utf-8"))["total_gpu_hours_used"])
    cap_h = float(cfg["budget"]["aggregate_gpu_hours_cap"])
    if job.get("enable_gpu") and used_h >= cap_h:
        if bool(cfg["budget"].get("enforce_hard_cap", False)):
            raise RuntimeError("Aggregate GPU-hours cap reached; refusing GPU submission")
        print(f"WARN: GPU ledger {used_h:.2f}h >= soft reference {cap_h:.2f}h (tracking only, not hard-blocking)", file=sys.stderr)
    build_dir = ROOT / defaults["build_dir"] / job_name
    if build_dir.exists():
        shutil.rmtree(build_dir)
    build_dir.mkdir(parents=True)
    shutil.copy2(ROOT / job["script"], build_dir / "run.py")
    kernel_id = f"{auth.username}/{job['slug']}"
    ks = [f"{auth.username}/{k}" if "/" not in k else k for k in (kernel_sources or [])]
    metadata = {
        "id": kernel_id, "title": job["title"], "code_file": "run.py", "language": "python", "kernel_type": "script",
        "is_private": bool(defaults["is_private"]), "enable_gpu": bool(job["enable_gpu"]), "enable_tpu": False,
        "enable_internet": bool(defaults["enable_internet"]),
        "dataset_sources": [f"{auth.username}/{d}" if "/" not in d else d for d in extra_datasets],
        "competition_sources": [], "kernel_sources": ks,
    }
    (build_dir / "kernel-metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    args = ["kernels", "push", "-p", str(build_dir), "-t", str(job["timeout_seconds"])]
    if job.get("accelerator"):
        args.extend(["--accelerator", str(job["accelerator"])])
    proc = run_cli(args, auth)
    combined = (proc.stderr or proc.stdout).strip()
    if proc.returncode != 0 or "Kernel push error" in proc.stdout or "Kernel push error" in proc.stderr:
        raise RuntimeError(f"kernels push failed: {combined}")
    return {"job": job_name, "kernel_id": kernel_id, "pushed_at": datetime.now(UTC).isoformat(), "output": proc.stdout.strip()}


def record_gpu_usage(job_name: str, kernel_id: str, gpu_hours: float, status: str) -> None:
    ledger = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
    ledger["jobs"].append({
        "job": job_name,
        "kernel_id": kernel_id,
        "gpu_hours": round(gpu_hours, 4),
        "status": status,
        "recorded_at": datetime.now(UTC).isoformat(),
    })
    ledger["total_gpu_hours_used"] = round(sum(float(j["gpu_hours"]) for j in ledger["jobs"]), 4)
    LEDGER_PATH.write_text(json.dumps(ledger, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="VietPayable Kaggle CLI runner")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("quota")
    p_bundle = sub.add_parser("bundle-source")
    p_bundle.add_argument("--out", default="artifacts/kaggle_source")
    p_ds = sub.add_parser("upload-dataset")
    p_ds.add_argument("--dir", required=True)
    p_ds.add_argument("--slug", required=True)
    p_ds.add_argument("--title", required=True)
    p_ds.add_argument("--message", default="Update artifact bundle")
    p_push = sub.add_parser("push")
    p_push.add_argument("job")
    p_push.add_argument("--dataset", action="append", default=[])
    p_push.add_argument("--kernel-source", action="append", default=[])
    p_st = sub.add_parser("status")
    p_st.add_argument("job")
    p_logs = sub.add_parser("logs")
    p_logs.add_argument("job")
    p_out = sub.add_parser("output")
    p_out.add_argument("job")
    p_rec = sub.add_parser("record-gpu")
    p_rec.add_argument("job")
    p_rec.add_argument("--hours", type=float, required=True)
    p_rec.add_argument("--status", required=True)
    args = parser.parse_args()
    cfg = load_config()
    auth = resolve_auth()
    if args.cmd == "quota":
        print(json.dumps(check_quota(auth), indent=2))
    elif args.cmd == "bundle-source":
        print(json.dumps(bundle_source(ROOT / args.out), indent=2))
    elif args.cmd == "upload-dataset":
        print(upload_dataset(Path(args.dir), args.slug, args.title, args.message, auth))
    elif args.cmd == "push":
        print(json.dumps(push_job(args.job, args.dataset, auth, args.kernel_source), indent=2))
    elif args.cmd == "status":
        kid = f"{auth.username}/{cfg['jobs'][args.job]['slug']}"
        p = run_cli(["kernels", "status", kid], auth)
        print(p.stdout.strip() or p.stderr.strip())
        return p.returncode
    elif args.cmd == "logs":
        kid = f"{auth.username}/{cfg['jobs'][args.job]['slug']}"
        p = run_cli(["kernels", "logs", kid], auth)
        print(p.stdout or p.stderr)
        return p.returncode
    elif args.cmd == "output":
        kid = f"{auth.username}/{cfg['jobs'][args.job]['slug']}"
        out_dir = ROOT / cfg["defaults"]["outputs_dir"] / args.job
        out_dir.mkdir(parents=True, exist_ok=True)
        p = run_cli(["kernels", "output", kid, "-p", str(out_dir), "-o"], auth)
        print(p.stdout.strip() or p.stderr.strip())
        return p.returncode
    elif args.cmd == "record-gpu":
        kid = f"{auth.username}/{cfg['jobs'][args.job]['slug']}"
        record_gpu_usage(args.job, kid, args.hours, args.status)
    return 0


if __name__ == "__main__":
    sys.exit(main())
