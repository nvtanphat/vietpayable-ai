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
        f"<figure class='shot'><img src='/demo/{html.escape(name)}' alt='{html.escape(name)}'>"
        f"<figcaption>{html.escape(name)}</figcaption></figure>"
        for name in demo_files
        if name.endswith(".png")
    )
    overall = bench.get("vlm_only", {}).get("overall", {})
    summary_json = html.escape(json.dumps({"unified_e2e": report, "benchmark_overall": overall}, indent=2, ensure_ascii=False))
    return f"""<!doctype html><html lang="vi"><head><meta charset="utf-8">
<title>VietPayable — Replay Demo (Artifact đã lưu)</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Be+Vietnam+Pro:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
body{{margin:0;font-family:"Be Vietnam Pro","Segoe UI",system-ui,sans-serif;background:#F5F4EF;color:#1A2421;font-size:13.5px}}
.banner{{background:#173C34;color:#E4ECE9;padding:7px 24px;font-weight:500;font-size:12px;text-align:center}}
header{{background:#FFFFFF;color:#1A2421;padding:18px 24px;border-bottom:1px solid #D9D6CC}}
header h1{{margin:0;font-size:20px;font-weight:700}}
header p{{margin:4px 0 0;color:#5D6864;font-size:12.5px}}
.wrap{{max-width:1360px;margin:0 auto;padding:20px 24px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(440px,1fr));gap:14px;margin-top:14px}}
.shot{{margin:0;border:1px solid #D9D6CC;background:#fff;border-radius:6px;overflow:hidden}}
.shot img{{width:100%;display:block}}
.shot figcaption{{padding:7px 12px;font-size:12px;color:#5D6864;border-top:1px solid #ECEAE2;background:#F9F8F4}}
pre{{background:#173C34;color:#E4ECE9;padding:14px;border-radius:6px;overflow:auto;font-size:12px;max-height:360px}}
</style></head><body>
<div class="banner">CHẾ ĐỘ REPLAY — Hiển thị artifact Kaggle đã kiểm chứng SHA-256 (KHÔNG phải live GPU inference)</div>
<header><h1>VietPayable — Bản xem lại artifact demo</h1>
<p>Để chạy live inference + PostgreSQL 16 + ERPNext v15 + Playwright E2E, chạy qua Kaggle CLI: <code>python kaggle/runner.py push unified-e2e ...</code></p></header>
<div class="wrap">
<div class="grid">{imgs_html}</div>
<h2 style="font-size:15px;margin:20px 0 8px">Tóm tắt báo cáo đã kiểm chứng</h2>
<pre>{summary_json}</pre>
</div></body></html>"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Local replay viewer for saved VietPayable Kaggle artifacts")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()

    demo_dir = ROOT / "artifacts" / "demo"
    rep_path = ROOT / "artifacts" / "test_reports" / "unified_e2e_report.json"
    bench_path = ROOT / "artifacts" / "test_reports" / "eval_finetuned_test_merged.json"
    if not bench_path.is_file():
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
