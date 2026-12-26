# VietPayable AI

Accounts Payable automation for Vietnamese manufacturing and distribution SMEs. VietPayable AI ingests VAT invoices (XML, digital PDF, scan, and phone photo), extracts structured fields with **independent evidence grounding** (XML XPath, `pdfplumber` text polygons, or Tesseract `vie+eng` OCR polygons), runs deterministic three-way matching (Invoice, Purchase Order, Goods Receipt), routes uncertain records to human review, and creates unsubmitted draft Purchase Invoices (`docstatus=0`) in ERPNext.

**Current release state:** `synthetic_hardened_pending_real_world_validation` (see [`release_lock.json`](release_lock.json)). All benchmarks and E2E checks use synthetic Vietnamese VAT invoices (`data-build` v5, `2,651` pages) and live native ERPNext v15 on Kaggle. **Not commercial-ready** until real VAT data (G9) and legal review (§3.7) complete.

## Key Verified Results (`n=200` Leakage-Free Frozen Synthetic Test)

| Pipeline / Check | Result | Details |
|---|---|---|
| **Pretrained `Qwen3-VL-4B`** (`test 200`) | Crit EM `78.67%` · Doc EM `53.00%` · 7-col LF1 **`16.42%`** · EvMatch `86.17%` | [`FINAL_BENCHMARK_REPORT.md`](FINAL_BENCHMARK_REPORT.md) |
| **Fine-tuned `Qwen3-VL-4B`** (`VLM-only`, `test 200`) | Crit EM **`99.92%`** · Doc EM **`99.50%`** · 7-col LF1 **`98.21%`** · EvMatch **`94.08%`** | [`FINAL_BENCHMARK_REPORT.md`](FINAL_BENCHMARK_REPORT.md) |
| **Hybrid (`PDF IR` + Fine-tuned VLM)** (`test 200`) | Crit EM **`100.00%`** · Doc EM **`100.00%`** · 7-col LF1 **`99.45%`** · Auto-ready **`122/200`** (`0` FA) | [`FINAL_BENCHMARK_REPORT.md`](FINAL_BENCHMARK_REPORT.md) |
| **XML Deterministic** (separate, `test 200`) | **`100.00%`** all 13 canonical hdr + 10 line cols · **`1,200/1,200` XPath** | [`FINAL_BENCHMARK_REPORT.md`](FINAL_BENCHMARK_REPORT.md) |
| **Runtime (T4, `fp16_native_sdpa`)** | Digital PDF IR **`~0.49s`** (`~900×` faster than VLM MP) · VLM P50/P95 **`49.5s / 422.3s`** · VRAM `9.42–9.89 GB` | [`FINAL_BENCHMARK_REPORT.md`](FINAL_BENCHMARK_REPORT.md) |
| **Unified T4 E2E (`unified-e2e` v3)** | **Photo `DEV-02005` → VLM → Tesseract OCR (`8` boxes) → PO Match (`PO-00876`) → Approve → ERPNext v15 Draft `ACC-PINV-2026-00001` (`docstatus=0`, MariaDB `1\t0`)** | [`docs/status.md`](docs/status.md) |
| **QA & Security** | `ruff` PASS · `mypy` `73` files PASS · `pytest` `57 passed, 2 skipped [PG live]` · `401/403/409` + JSON/XLSX + concurrency PASS | [`PRODUCTION_READINESS_REPORT.md`](PRODUCTION_READINESS_REPORT.md) |

## Architecture & Pipeline

```mermaid
flowchart LR
    U["Upload (XML / PDF / Scan / Photo)"] --> A["FastAPI + Safe Storage"]
    A --> Q["PostgreSQL 16 Durable Queue"]
    Q --> R{"Route"}
    R -->|XML| X["XXE-Safe XML Parser + XPath Evidence"]
    R -->|Digital PDF| P["pdfplumber IR + Quantity Disambiguation"]
    R -->|Scan / Photo| V["Qwen3-VL-4B (FP16 SDPA) + Tesseract vie+eng Evidence"]
    X --> G["Financial Validation & Fail-Closed Reliability Gate"]
    P --> G
    V --> G
    G --> M["DB-Backed 3-Way Match (PO / GR)"]
    M --> H["React/TS AP Workspace (Fixed 100vh Neutral UI)"]
    H -->|Approved + ERPNext Configured| E["ERPNext Draft Purchase Invoice (docstatus=0)"]
    H -->|Unconfigured| F["HTTP 503 Fail-Closed"]
```

## Web Product (`apps/web/`)

Fixed `100vh` neutral white/slate/navy accounting workspace (`Be Vietnam Pro`, independent pane scrolling, zero hardcoded mock data):
- **Sidebar actions:** persistent multi-file `Tải hóa đơn lên` button + `Tổng quan`, `Hóa đơn`, `Đơn mua hàng` (+ `Phiếu nhập kho` tab), `Nhà cung cấp`, `Nhật ký`.
- **Invoice Review:** multi-page document viewer with zoom & single-field focus highlight, pretty-printed XML preview, always-inline editable line items (VAT dropdown, delete, `+ Thêm dòng`, live arithmetic check, `Tính lại tổng`), PO rematch dropdown, preserved original AI values, immutable audit history, approve/reject, ERPNext draft creation, and JSON/XLSX export.

## Quick Start

### 1. Local Lightweight Artifact Replay (no GPU / PostgreSQL required)

```bash
python tools/replay_demo_server.py --host 127.0.0.1 --port 8090
```

Displays saved SHA-256-verified Kaggle screenshots and reports under an explicit **REPLAY MODE — NOT live GPU inference** banner.

### 2. Full Execution on Kaggle CLI

Configure `.env.example` secrets outside Git (`KAGGLE_CONFIG_DIR` or `KAGGLE_ACCOUNTS_FILE` + `KAGGLE_ACCOUNT_ALIAS`):

```bash
python kaggle/runner.py quota
python kaggle/runner.py bundle-source
python kaggle/runner.py upload-dataset --dir artifacts/kaggle_source --slug vietpayable-source --title "VietPayable Source"
python kaggle/runner.py push business-test --dataset vietpayable-source
python kaggle/runner.py push unified-e2e --dataset vietpayable-source --dataset vietpayable-g3-recovered --kernel-source vietpayable-data-build
```

## Documentation

- [`FINAL_BENCHMARK_REPORT.md`](FINAL_BENCHMARK_REPORT.md) — full same-cohort evaluation, error root causes, risk-coverage, and runtime profiling.
- [`PRODUCTION_READINESS_REPORT.md`](PRODUCTION_READINESS_REPORT.md) — honest readiness classification, Phase 0 fixes, security/QA, and external blockers.
- [`docs/architecture.md`](docs/architecture.md) — module boundaries, routes, DB schema, and UI architecture.
- [`docs/status.md`](docs/status.md) — gate matrix (`G0–G9` + Phases `0–9`), GPU ledger reconciliation, and manifests.
- [`docs/runbook.md`](docs/runbook.md) — credentials, Kaggle execution, migrations, and recovery playbooks.
- [`AGENTS.md`](AGENTS.md) — engineering standards and safety rules.
