# VietPayable AI

Intelligent Accounts Payable automation for Vietnamese manufacturing and distribution SMEs. VietPayable AI ingests supplier VAT invoices (XML, digital PDF, scan, and phone photo), extracts structured fields with evidence grounding, runs deterministic three-way matching (Invoice, Purchase Order, Goods Receipt), routes uncertain or non-compliant records to human review, and creates unsubmitted draft Purchase Invoices (`docstatus=0`) in ERPNext.

**Current release state:** `locked_synthetic_mvp` (see [`release_lock.json`](release_lock.json)). All benchmarks and end-to-end checks below are measured on synthetic HTML/CSS/SVG Vietnamese VAT invoices and a native ERPNext v15 instance on Kaggle CPU. **Not certified for commercial production** until authorized real Vietnamese VAT data (G9) and legal review (§3.7) are completed.

## Key Verified Results (Synthetic HTML v5 Dev & Live ERPNext v15)

| Area | Metric / Result | Evidence |
|---|---|---|
| Synthetic dataset (G1) | `2,300` originals (`2,000 / 100 / 200`), `2,651` pages, `36` layout families, `0` leaks, `0` validator errors | [`docs/status.md`](docs/status.md) |
| XML & Digital PDF IR (G2/G6) | XML: `1.0000` EM / `1.0000` Line F1; Digital PDF IR: `1.0000` EM / `0.9966–1.0000` Line F1, `150.5 ms` P50 | [`docs/benchmarks.md`](docs/benchmarks.md) |
| Fine-tuned VLM `Qwen3-VL-4B-Instruct` (G3) | `E3_BEFORE → E3_AFTER` (`n=20` stratified dev, merged FP16 SDPA): Critical EM `0.4667 → 0.8500`, Doc EM `0.0000 → 0.8500` (`17/17` single-page exact), Field F1 `0.5045 → 0.9189`, Line F1 `0.2067 → 0.6133`, EvMatch `0.8922 → 1.0000`, unsupported `11 → 0` | [`docs/benchmarks.md`](docs/benchmarks.md) |
| Serving optimization `Q` (G6) | Merged `fp16_native_sdpa`: `6.18s` load (`9.5×` vs NF4), `37.81s` P50 (`1.88×` vs unmerged NF4 LoRA), `10.91 GB` VRAM, parity `85132deacc6e` | [`docs/benchmarks.md`](docs/benchmarks.md) |
| QA & live PostgreSQL (G5) | `ruff` PASS, `mypy` `54` files PASS, `45/45` tests PASS (`43` unit/API + `2` live PG16 concurrency) | [`docs/status.md`](docs/status.md) |
| Live ERPNext v15 draft (G7a) | PO `PUR-ORD-2026-00001`, PR `MAT-PRE-2026-00001`, Draft `ACC-PINV-2026-00001` (`docstatus=0`), idempotent `1\t0`, HTTP `503` fail-closed | [`docs/benchmarks.md`](docs/benchmarks.md) |
| Browser E2E (G8) | Upload → extraction → preview → edit → approve → export → honest HTTP `503` banner + recorded Playwright WebM demo | [`docs/status.md`](docs/status.md) |

## Processing Pipeline

```mermaid
flowchart LR
    U["Upload (XML / PDF / Scan / Photo)"] --> A["FastAPI + Safe Storage"]
    A --> Q["PostgreSQL Durable Job Queue"]
    Q --> R{"Document Route"}
    R -->|XML| X["XXE-Safe XML Parser"]
    R -->|Digital PDF| P["pdfplumber Document IR"]
    R -->|Scan / Photo| V["Qwen3-VL-4B-Instruct (Merged FP16 SDPA)"]
    X --> G["Financial Validation & Grounding"]
    P --> G
    V --> G
    G --> M["3-Way Match (Invoice / PO / GR)"]
    M --> H["Review Workspace (Human Approval)"]
    H -->|Approved + Configured| E["ERPNext Draft Purchase Invoice (docstatus=0)"]
    H -->|ERPNext Unconfigured| F["HTTP 503 Fail-Closed"]
```

## Design Principles

- **Execution via Kaggle CLI:** Data generation, validation, model screening, training, backend/frontend builds, PostgreSQL/worker services, native ERPNext verification, and Playwright E2E run on Kaggle kernels. Local machines act only as code editors, Git controllers, and artifact viewers.
- **No paid AI APIs:** Primary VLM is `Qwen/Qwen3-VL-4B-Instruct` (Apache-2.0, ≤ 4B) running on Tesla T4 (SM 7.5, FP16 + SDPA + NF4 QLoRA).
- **No fake fallbacks:** PostgreSQL is mandatory (no SQLite fallback). ERPNext integration requires a real instance and returns HTTP `503` when unconfigured or HTTP `502` on transport errors.
- **Financial & parsing integrity:** `Decimal` arithmetic, Unicode NFC, preserved leading zeros, strict `observed` / `derived` / `user-corrected` separation, XXE-safe `defusedxml` parsing, and zero `PyMuPDF` usage.
- **License firewall:** Track R (non-commercial research) and Track P (product) remain strictly isolated.

## Repository Structure

```text
apps/
  api/               # FastAPI app, PBKDF2/HMAC auth, RBAC, audited edits, export
  web/               # React + TypeScript UI (Invoice Inbox & Review Workspace)
configs/             # Centralized YAML policies, tax rules, dataset, models, Kaggle jobs
docs/                # Architecture, benchmarks, implementation status, operations runbook
infra/               # PostgreSQL migrations, Nginx proxy config, Docker packaging
kaggle/
  runner.py          # Kaggle CLI controller (auth, bundle, upload, push, status, GPU ledger)
  jobs/              # Thin Kaggle job entrypoints (infra, data, bench, train, QA, ERPNext, E2E)
src/
  data_engine/       # Synthetic ledger, invoice builder, HTML/CSS/SVG + XML renderers, validator
  document_ai/       # Document IR, preprocessing, grounding, calibration, metrics, VLM adapter
    eval/            # Stratified cohort helpers, error analysis, Qwen screening, profiling, SFT
  domain/            # Settings, Decimal/Unicode values, contracts, tax rules, XML parser, approval
  integrations/      # Safe storage, JSON/XLSX export, ERPNext REST client, seed, verification
  reconciliation/    # Entity resolution and deterministic 3-way matching
  workers/           # PostgreSQL pool, migrations, SKIP LOCKED job queue, outbox, worker loop
tests/
  data_engine/       # Generator, HTML templates, Vietnamese money-in-words tests
  document_ai/       # Grounding, calibration, eval helpers, multipage merge, PDF IR tests
  domain/            # Approval state machine, value normalization, tax rules, XML XXE tests
  integration/       # Storage traversal, auth/RBAC, ERP transport wrap, XLSX, PG concurrency
  reconciliation/    # Three-way matching and entity-resolution tests
.github/workflows/   # CI quality gates (ruff, mypy, pytest, tsc, vite build)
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
python kaggle/runner.py push fullstack-e2e --dataset vietpayable-source --kernel-source vietpayable-data-build
python kaggle/runner.py status business-test
python kaggle/runner.py output business-test
```

For Docker packaging layout, database backup/restore, and incident procedures, see [`docs/runbook.md`](docs/runbook.md).

## Documentation

- [`docs/architecture.md`](docs/architecture.md): System architecture, data contracts, AI pipeline, and safety boundaries.
- [`docs/benchmarks.md`](docs/benchmarks.md): All verified Kaggle benchmark tables, ablations, error taxonomy, and E2E results.
- [`docs/status.md`](docs/status.md): Gate matrix (`G0–G9`), GPU budget reconciliation, SHA-256 artifacts, and blockers.
- [`docs/runbook.md`](docs/runbook.md): Credentials, job execution, migrations, recovery playbooks, and deployment limits.
- [`AGENTS.md`](AGENTS.md): Repository engineering standards and safety rules.

## Known Limitations

- **Real-world VAT data (G9):** Zero authorized real Vietnamese VAT originals secured; synthetic metrics do not measure real-world generalization.
- **Legal review (§3.7):** Vietnamese e-invoice decrees/circulars, VAT 8% expiry (`2026-12-31`), and PDPL compliance remain `pending_legal_review`.
- **Single-pass VLM multi-page truncation:** 38-line `multipage_invoices` exceed `2,048` output tokens in single-pass VLM JSON (`0.0000` on `n=3` dev docs). Digital PDF IR extracts these at `1.0000` EM (`150.5 ms` P50); [`src/document_ai/multipage_merge.py`](src/document_ai/multipage_merge.py) provides deterministic cross-page merging for per-page VLM inference.
- **Statistical error bound:** Synthetic dev digital calibration (`n=20`) yields a 95% exact Clopper-Pearson upper bound of `0.139108`; at least `598` independent error-free invoices are required to certify `<= 0.5%`.
- **Runtime environment limits:** Docker daemon and persistent interactive ingress are unavailable inside Kaggle batch kernels.
