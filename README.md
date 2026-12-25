# VietPayable AI

Vietnamese Intelligent Accounts Payable Automation for manufacturing and distribution SMEs.
Processes supplier VAT invoices (XML, digital PDF, scan, photo), performs deterministic three-way matching (Invoice – PO – GR), enforces evidence grounding and human review, and creates approved draft Purchase Invoices in ERPNext.

## Scope & Execution Model

- **Execution:** Data generation, validation, benchmarking, training, backend/frontend builds, PostgreSQL/worker services, Playwright E2E, and recorded demos run on **Kaggle via Kaggle CLI**. The local machine is a code editor, Git controller, and artifact viewer.
- **No paid AI APIs:** Primary model ≤ 4B running on Kaggle T4 (SM 7.5, FP16 + SDPA + NF4 QLoRA).
- **No fake fallbacks:** PostgreSQL is mandatory (no SQLite fallback); ERPNext draft creation requires a real sandbox (returns HTTP `503` when unconfigured).
- **License firewall:** Track R (non-commercial) and Track P (commercial product) stay strictly isolated; no `PyMuPDF`.

## Repository Layout

```text
apps/api/            # FastAPI backend, auth, RBAC, audited edits, export
apps/web/            # Two-screen React/TypeScript UI (Inbox + Review Workspace)
src/domain/          # Config, Unicode/Decimal values, contracts, tax rules, XML, approval
src/reconciliation/  # Entity resolution & deterministic 3-way matching
src/data_engine/     # Synthetic ledger, invoices, HTML/CSS/SVG + XML renderers, validator
src/document_ai/     # Document IR, preprocessing, dynamic crops, grounding, metrics, VLM adapter
src/integrations/    # Safe storage, JSON/XLSX export, real ERPNext v15 REST client & seed/E2E
src/workers/         # PostgreSQL connection, migrations, durable job queue, outbox, worker
kaggle/jobs/         # Thin Kaggle CLI entrypoints (infra, data, test, benchmark, train, erpnext, e2e)
configs/             # Centralized YAML policies, datasets, tax rules, models, Kaggle budget
infra/               # PostgreSQL migrations & Docker packaging deliverables
tests/               # Domain-grouped unit, mutation, approval, storage & PG concurrency tests
```

## Quick Start (Kaggle CLI Controller)

Copy `.env.example` and configure **one** Kaggle credential source outside Git (`KAGGLE_CONFIG_DIR` or `KAGGLE_ACCOUNTS_FILE` + `KAGGLE_ACCOUNT_ALIAS`):

```bash
python kaggle/runner.py quota
python kaggle/runner.py bundle-source
python kaggle/runner.py upload-dataset --dir artifacts/kaggle_source --slug vietpayable-source --title "VietPayable Source"
python kaggle/runner.py push infra-smoke-cpu --dataset vietpayable-source
python kaggle/runner.py push data-build --dataset vietpayable-source
python kaggle/runner.py push business-test --dataset vietpayable-source
python kaggle/runner.py status data-build
python kaggle/runner.py output data-build
```

## Status & Evidence

- Gate matrix and blockers: `IMPLEMENTATION_STATUS.md`
- GPU-hour tracking (24.0h cap): `GPU_BUDGET_LEDGER.json`
- Measured benchmarks: `BENCHMARK.md`
- Release manifest: `release_lock.json`
