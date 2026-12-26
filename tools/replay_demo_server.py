"""Lightweight local replay server displaying saved Kaggle E2E artifacts (clearly NOT live inference)."""

from __future__ import annotations

import argparse
import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def _build_replay_html(report: dict[str, Any], bench: dict[str, Any], demo_files: list[str]) -> str:
    imgs_html = "".join(
        f"<figure style='margin:0;border:1px solid #d1dae6;background:#fff;border-radius:4px;overflow:hidden'>"
        f"<img src='/demo/{html.escape(name)}' style='width:100%;display:block' alt='{html.escape(name)}'>"
        f"<figcaption style='padding:8px 12px;font-size:12px;color:#4b5c71;border-top:1px solid #edf2f7'>{html.escape(name)}</figcaption></figure>"
        for name in demo_files
        if name.endswith(".png")
    )
    overall = bench.get("vlm_only", {}).get("overall", {})
    summary_json = html.escape(json.dumps({"unified_e2e": report, "benchmark_overall": overall}, indent=2, ensure_ascii=False))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>VietPayable AI — Replay Demo (Saved Kaggle Artifacts)</title>
<style>
body{{margin:0;font-family:Inter,Segoe UI,system-ui,sans-serif;background:#f2f5f9;color:#0f2137}}
.banner{{background:#b45309;color:#fff;padding:10px 24px;font-weight:600;font-size:13px}}
.wrap{{max-width:1280px;margin:0 auto;padding:24px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:16px;margin-top:16px}}
pre{{background:#0f2137;color:#e2e8f0;padding:14px;border-radius:4px;overflow:auto;font-size:12px;max-height:360px}}
</style></head><body>
<div class="banner">REPLAY MODE — Displaying saved, SHA-256-verified Kaggle artifacts (NOT live GPU inference)</div>
<div class="wrap">
<h1>VietPayable AI — Portfolio Artifact Replay</h1>
<p>To run live inference, PostgreSQL 16, React UI, ERPNext v15, and Playwright E2E, execute <code>python kaggle/runner.py push unified-e2e ...</code>.</p>
<div class="grid">{imgs_html}</div>
<h2>Verified Report Snapshot</h2>
<pre>{summary_json}</pre>
</div></body></html>"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Local replay viewer for saved VietPayable AI Kaggle artifacts")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()

    demo_dir = ROOT / "artifacts" / "demo"
    rep_path = ROOT / "artifacts" / "test_reports" / "unified_e2e_report.json"
    bench_path = ROOT / "artifacts" / "test_reports" / "full_eval_test_merged.json"
    report = json.loads(rep_path.read_text(encoding="utf-8")) if rep_path.is_file() else {"status": "missing"}
    bench = json.loads(bench_path.read_text(encoding="utf-8")) if bench_path.is_file() else {}
    demo_files = sorted(p.name for p in demo_dir.glob("*") if p.is_file()) if demo_dir.is_dir() else []
    index_bytes = _build_replay_html(report, bench, demo_files).encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path in ("/", "/index.html"):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(index_bytes)
                return
            if self.path.startswith("/demo/"):
                name = Path(self.path[len("/demo/"):]).name
                fp = (demo_dir / name).resolve()
                if fp.is_file() and fp.is_relative_to(demo_dir.resolve()):
                    ctype = "image/png" if name.endswith(".png") else ("video/webm" if name.endswith(".webm") else "application/octet-stream")
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.end_headers()
                    self.wfile.write(fp.read_bytes())
                    return
            self.send_response(404)
            self.end_headers()

        def log_message(self, format: str, *msg_args: object) -> None:
            return

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Replay demo (REPLAY MODE — NOT live inference) at http://{args.host}:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
