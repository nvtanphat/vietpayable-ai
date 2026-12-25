# VietPayable AI

Intelligent Accounts Payable automation for Vietnamese manufacturing and distribution SMEs. VietPayable AI ingests supplier VAT invoices (XML, digital PDF, scan, and phone photo), extracts structured fields with evidence grounding, runs deterministic three-way matching (Invoice, Purchase Order, Goods Receipt), routes uncertain or non-compliant records to human review, and creates unsubmitted draft Purchase Invoices (`docstatus=0`) in ERPNext.

**Current release state:** `locked_synthetic_mvp_recovered` (see [`release_lock.json`](release_lock.json)). All benchmarks and end-to-end checks below are measured on synthetic HTML/CSS/SVG Vietnamese VAT invoices (`data-build` v5, `2,651` pages) and a live native ERPNext v15 instance on Kaggle. **Not certified for commercial production** until authorized real Vietnamese VAT data (G9) and legal review (§3.7) are completed.

## Key Verified Results (Unseen Frozen Synthetic Test `n=200` & Unified T4 E2E)

| Area | Metric / Result | Evidence |
|---|---|---|
| Synthetic dataset (G1) | `2,300` originals (`2,000 / 100 / 200`), `2,651` pages, `36` layout families, `0` leaks, `0` validator errors | [`docs/status.md`](docs/status.md) |
| **Frozen Test `n=200` (`VLM-only`)** | **Critical EM `99.92%` (`1,199/1,200`)**, **Doc EM `99.50%` (`[97.22%, 99.91%]`)**, **Field F1 `99.92%`**, **Line-Item F1 `98.31%`**, **Schema `100.00%`**, **EvMatch `99.92%`**, **Unsupported auto-ready `0`** | [`docs/benchmarks.md`](docs/benchmarks.md) |
| **Frozen Test `n=200` (`Hybrid`)** | **Critical EM `100.00%`**, **Doc EM `100.00%`**, **Field F1 `100.00%`**, **Line-Item F1 `99.20%`**, **Auto-ready `122/200` (`0` false accepts)**, Brier `0.0007`, ECE `0.022` | [`docs/benchmarks.md`](docs/benchmarks.md) |
| Multi-page / Scan / Photo (`VLM-only`) | Multi-page (`n=34`): EM `100.00%`, Line F1 `97.64%`; Scan (`n=33`): `100.00%` all; Photo (`n=33`): Doc EM `100.00%`, Line F1 `98.15%`; Held-out layouts (`n=100`): EM `99.83%`, Line F1 `99.58%` | [`docs/benchmarks.md`](docs/benchmarks.md) |
| Serving profile (`n=200`, T4) | Merged `fp16_native_sdpa` (`9.42 GB` peak VRAM): `49.9s` P50 / `424.0s` P95 (`scan 34.9s`, `photo 36.6s`, `digital 59.5s`, `lines_21+ 419.6s`) | [`docs/benchmarks.md`](docs/benchmarks.md) |
| QA & live PostgreSQL (G5) | `ruff` PASS, `mypy` `62` files PASS, **`50/50` tests PASS** (`48` unit/API + `2` live PG16 concurrency) | [`docs/status.md`](docs/status.md) |
| **Unified Full-Stack T4 E2E (G7a/G8)** | Single Kaggle T4 session: PG16 + FastAPI + real `Qwen3-VL-4B` (`ac21da2ee14f...`) + React UI + native ERPNext v15 + MariaDB + Redis + Playwright (`svg_evidence_boxes=5`, `Page 1/2 -> 2/2`, Draft `ACC-PINV-2026-00001` `docstatus=0`, idempotent `1\t0`, `401/403/409`, JSON/XLSX export, WebM video) | [`docs/status.md`](docs/status.md) |

## Processing Pipeline

```mermaid
flowchart LR
    U["Upload (XML / PDF / Scan / Photo)"] --> A["FastAPI + Safe Storage"]
    A --> Q["PostgreSQL Durable Job Queue"]
    Q --> R{"Document Route"}
    R -->|XML| X["XXE-Safe XML Parser"]
    R -->|Digital PDF| P["pdfplumber Document IR"]
    R -->|Scan / Photo| V["Qwen3-VL-4B-Instruct (FP16 SDPA + Page-Aware Bands)"]
    X --> G["Financial Validation, ROW_ID_GAP & Grounding"]
    P --> G
    V --> G
    G --> M["3-Way Match (Invoice / PO / GR)"]
    M --> H["Review Workspace (Page Preview + SVG Evidence)"]
    H -->|Approved + Configured| E["ERPNext Draft Purchase Invoice (docstatus=0)"]
    H -->|ERPNext Unconfigured| F["HTTP 503 Fail-Closed"]
```

## Design Principles

- **Execution via Kaggle CLI:** Data generation, validation, model screening, fine-tuning, evaluation, backend/frontend builds, PostgreSQL/worker services, native ERPNext v15 verification, and Playwright E2E run on Kaggle kernels. Local machines act only as code editors, Git controllers, and artifact viewers.
- **No paid AI APIs:** Primary VLM is `Qwen/Qwen3-VL-4B-Instruct` (Apache-2.0, ≤ 4B) running on Tesla T4 (SM 7.5, FP16 + SDPA + NF4 QLoRA).
- **No fake fallbacks:** PostgreSQL is mandatory (no SQLite fallback). ERPNext integration requires a real instance and returns HTTP `503` when unconfigured or HTTP `502` on transport errors. VLM scan/photo outputs route to human review until independently calibrated.
- **Financial & parsing integrity:** `Decimal` arithmetic, Unicode NFC, preserved leading zeros, strict `observed` / `derived` / `user-corrected` separation, XXE-safe `defusedxml` parsing, and zero `PyMuPDF` usage.
- **License firewall:** Track R (non-commercial research) and Track P (product) remain strictly isolated.

## Repository Structure

```text
apps/
  api/               # FastAPI app, PBKDF2/HMAC auth, RBAC, audited edits, page preview, export
  web/               # React + TypeScript UI (Invoice Inbox & Review Workspace w/ SVG evidence)
configs/             # Separate calibration & matching policies, tax rules, models, Kaggle jobs
docs/                # Architecture, benchmarks, implementation status, operations runbook
infra/               # PostgreSQL migrations, Nginx proxy config, Docker packaging
kaggle/
  runner.py          # Kaggle CLI controller (auth, bundle, upload, push, status, GPU ledger)
  jobs/              # Thin Kaggle job entrypoints (infra, data, bench, train, eval, QA, E2E)
src/
  data_engine/       # Synthetic ledger, invoice builder, HTML/CSS/SVG + XML renderers, validator
  document_ai/       # IR, deskew preprocessing, page_pipeline, multipage_merge, grounding, VLM
    eval/            # Stratified sharding, SFT segments, detailed CI/taxonomy reporting, merge
  domain/            # Settings, Decimal/Unicode values, contracts, tax rules, XML parser, approval
  integrations/      # Safe storage, JSON/XLSX export, ERPNext client/bootstrap/seed, unified E2E
  reconciliation/    # Entity resolution and deterministic 3-way matching
  workers/           # PostgreSQL pool, migrations, SKIP LOCKED job queue, outbox, worker loop
tests/               # Unit, integration, domain, reconciliation, document_ai, data_engine tests
.github/workflows/   # CI quality gates (ruff, mypy, pytest, tsc, vite build)
requirements.lock    # Pinned direct dependencies from Kaggle runtime
GPU_BUDGET_LEDGER.json
release_lock.json
```

## Quick Start (Kaggle CLI Controller)

1. Copy `.env.example` and configure **one** Kaggle credential source outside Git (`KAGGLE_CONFIG_DIR` or `KAGGLE_ACCOUNTS_FILE` + `KAGGLE_ACCOUNT_ALIAS`). Do not commit credentials or `artifacts/`.
2. Check quota, bundle source, upload, and run jobs:

```bash
python kaggle/runner.py quota
python kaggle/runner.py bundle-source
python kaggle/runner.py upload-dataset --dir artifacts/kaggle_source --slug vietpayable-source --title "VietPayable Source"
python kaggle/runner.py push business-test --dataset vietpayable-source
python kaggle/runner.py push unified-e2e --dataset vietpayable-source --dataset vietpayable-g3-recovered --kernel-source vietpayable-data-build
python kaggle/runner.py status unified-e2e
python kaggle/runner.py output unified-e2e
```

For Docker packaging layout, database backup/restore, and incident procedures, see [`docs/runbook.md`](docs/runbook.md).

## Documentation

- [`docs/architecture.md`](docs/architecture.md): System architecture, data contracts, AI pipeline, and safety boundaries.
- [`docs/benchmarks.md`](docs/benchmarks.md): Full Phase A–G benchmark tables, dev/test metrics, error taxonomy, and unified E2E results.
- [`docs/status.md`](docs/status.md): Gate matrix (`G0–G9`), GPU budget reconciliation, SHA-256 artifacts, and blockers.
- [`docs/runbook.md`](docs/runbook.md): Credentials, job execution, migrations, recovery playbooks, and deployment limits.
- [`AGENTS.md`](AGENTS.md): Repository engineering standards and safety rules.

## Known Limitations

- **Real-world VAT data (G9):** Zero authorized real Vietnamese VAT originals secured; synthetic metrics do not measure real-world generalization.
- **Legal review (§3.7):** Vietnamese e-invoice decrees/circulars, VAT 8% expiry (`2026-12-31`), and PDPL compliance remain `pending_legal_review`.
- **Dataset v5 `@page` annotation caveat:** `html_renderer.py` ignored CSS `@page` margins when computing row page numbers in `annotations.json` (3–4 seam rows mis-paged to page 1). Frozen dataset v5 was not regenerated; inference avoids the bug by using `EXTRACTION_PROMPT` with 2-band overlap (`0.08`) and `ROW_ID_GAP` checks.
- **Statistical error bound:** Hybrid auto-ready (`122/200`, `0` false accepts) requires `598+` independent error-free real invoices to certify `<= 0.5%` at 95% confidence.
- **Runtime environment limits:** Docker daemon and persistent interactive ingress are unavailable inside Kaggle batch kernels. XML preview in `ReviewScreen` displays raw browser-flattened text inside `<iframe>` (functional cosmetic polish deferred).
