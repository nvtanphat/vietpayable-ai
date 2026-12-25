# Architecture Overview — VietPayable AI

This document summarizes the implemented architecture of VietPayable AI directly from the repository source code. It does not copy or depend on unpublished design documents.

## 1. System Boundaries & Execution Model

- **Control plane (local):** Source editing, Git versioning, job dispatch, and artifact hash verification.
- **Compute plane (Kaggle CLI):** All synthetic data generation, validation, benchmarking, fine-tuning, PostgreSQL/worker runtime tests, native ERPNext v15 verification, and Playwright E2E/video recording execute inside isolated Kaggle kernels orchestrated by [`kaggle/runner.py`](../kaggle/runner.py) and [`configs/kaggle.yaml`](../configs/kaggle.yaml).
- **Storage & state:** PostgreSQL 16 is required for invoices, audit events, durable jobs, transactional outbox events, and PO quantity reservations (`infra/migrations/0001_initial_schema.sql`). Files are stored via [`src/integrations/storage.py`](../src/integrations/storage.py), which defends against path traversal using `Path.is_relative_to()`.
- **Fail-closed external dependencies:** Missing `DATABASE_URL` or `AUTH_SECRET` fails startup. Missing ERPNext configuration returns HTTP `503`; transport or API errors from ERPNext wrap into `ErpIntegrationError` and return HTTP `502`.

## 2. Document Processing Routes

Uploads enter `POST /api/invoices/upload` ([`apps/api/routes_invoices.py`](../apps/api/routes_invoices.py)), which checks file extensions and size limits from `configs/matching_policy.yaml`, deduplicates by SHA-256, persists raw bytes, writes an audit event, and enqueues an `extract` job inside one transaction.

1. **XML route (`xml`):** Parsed with `defusedxml` ([`src/domain/xml_parser.py`](../src/domain/xml_parser.py)) blocking XXE expansion and unsupported schema versions while preserving leading zeros and source XML paths.
2. **Digital PDF route (`digital_pdf`):** Parsed with `pdfplumber` and `pypdf` ([`src/document_ai/pdf_extractor.py`](../src/document_ai/pdf_extractor.py), [`src/document_ai/table_reconstruction.py`](../src/document_ai/table_reconstruction.py)) into Document IR (`src/document_ai/ir.py`) using Vietnamese locale number parsing (`_safe_dec`), dynamic header-phrase column bounds, and text-trust checks (never `PyMuPDF`).
3. **Scan / photo route (`photo`):** Uses `Qwen/Qwen3-VL-4B-Instruct` with the promoted recovered G3 LoRA adapter merged into FP16 SDPA ([`src/document_ai/vlm_adapter.py`](../src/document_ai/vlm_adapter.py), [`src/document_ai/vlm_service.py`](../src/document_ai/vlm_service.py)). Applies `INTER_CUBIC` deskew-only preprocessing (`allow_clahe=False`, `1,572,864` px cap for photos/scans, `1,048,576` px for digital pages), `EXTRACTION_PROMPT`, bounded vertical-band page-aware extraction (`src/document_ai/page_pipeline.py`, `proactive_multipage_bands=2`, `overlap_ratio=0.08`), and deterministic cross-page merging with `ROW_ID_GAP` continuity checks (`src/document_ai/multipage_merge.py`).

## 3. Reliability, Financial Safety & Matching

- **Value normalization:** [`src/domain/values.py`](../src/domain/values.py) enforces Unicode NFC, string-preserved identifiers with leading zeros, and `Decimal` parsing/rounding (`ROUND_HALF_UP`).
- **Arithmetic & tax rules:** [`src/domain/financial.py`](../src/domain/financial.py) checks line totals, subtotals, VAT amounts, and grand totals. [`src/domain/tax_rules.py`](../src/domain/tax_rules.py) loads effective-dated VAT rules from `configs/tax_rules.yaml`.
- **Evidence grounding & abstention:** [`src/document_ai/grounding.py`](../src/document_ai/grounding.py) aligns extracted values against independent OCR/PDF tokens; [`src/document_ai/calibration.py`](../src/document_ai/calibration.py) computes Brier/ECE and vetoes `auto_ready` on unsupported critical values, arithmetic failure, unsupported XML, or blocking exceptions.
- **Entity resolution & three-way matching:** [`src/reconciliation/entity_resolution.py`](../src/reconciliation/entity_resolution.py) and [`src/reconciliation/three_way_match.py`](../src/reconciliation/three_way_match.py) match Invoice, Purchase Order, and Goods Receipt lines with tolerances, duplicate detection, partial-receipt handling, and exception reason codes.

## 4. Concurrency, Workflow & ERPNext Integration

- **Durable queue & outbox:** [`src/workers/jobs.py`](../src/workers/jobs.py) uses `FOR UPDATE SKIP LOCKED`, bounded retries with `dead_letter` transition, lease expiration recovery, and `pg_advisory_xact_lock` on PO line reservations to prevent concurrent over-allocation. [`src/workers/runner.py`](../src/workers/runner.py) keeps invoice status `queued` during transient retries and sets `failed` only on `dead_letter`.
- **Authentication & RBAC:** [`apps/api/auth.py`](../apps/api/auth.py) uses PBKDF2-SHA256 (`120,000` iterations) and HMAC-SHA256 bearer tokens with `reviewer` and `approver` roles. Approver privilege is required for invoice approval and ERPNext draft creation.
- **Approval state machine:** [`src/domain/approval.py`](../src/domain/approval.py) enforces optimistic locking (`expected_version`) and explicit transitions (`needs_review` / `ready_for_approval` → `approved` → `draft_created`). Invoices in `draft_created` reject further edits and retries with HTTP `409`.
- **ERPNext v15 REST adapter:** [`src/integrations/erpnext.py`](../src/integrations/erpnext.py) queries `bill_no` before creating a Purchase Invoice draft (`docstatus=0` only), preventing duplicate drafts across retries. Seed and live verification helpers live in [`src/integrations/erpnext_seed.py`](../src/integrations/erpnext_seed.py) and [`src/integrations/erpnext_verification.py`](../src/integrations/erpnext_verification.py).

## 5. Frontend & Export

- **React + TypeScript UI (`apps/web/`):** Two operational screens: [`InboxScreen.tsx`](../apps/web/src/features/inbox/InboxScreen.tsx) (upload, filter, status, exceptions) and [`ReviewScreen.tsx`](../apps/web/src/features/review/ReviewScreen.tsx) (multi-page PDF/image raster preview via `pypdfium2` with `Prev | Page X / Y | Next`, SVG evidence highlight boxes on field focus, confidence badge, audited field edits, line items, approval, ERPNext draft trigger, JSON/XLSX export). API error bodies unwrap JSON `detail` strings cleanly in [`api.ts`](../apps/web/src/api.ts).
- **Exports:** [`src/integrations/exporter.py`](../src/integrations/exporter.py) writes canonical JSON and XLSX workbooks with text `@` formatting to preserve leading zeros on tax IDs, invoice numbers, and SKUs.

## 6. Synthetic Data Engine

[`src/data_engine/`](../src/data_engine/) produces reproducible Vietnamese VAT corpora (`configs/data_generation.yaml`): procurement ledger (`procurement.py`), invoice generator (`invoice_builder.py`), XML renderer (`xml_renderer.py`), Playwright Chromium HTML/CSS/SVG renderer (`html_assets.py`, `html_templates.py`, `html_renderer.py`, `vi_money_words.py`), realistic scan/photo degradation (`acquisition.py`), and an independent schema/arithmetic/leakage validator (`validator.py`).

## 7. Deployment Packaging

`infra/` provides `Dockerfile.api`, `Dockerfile.worker`, `Dockerfile.web`, `nginx.conf` (`/api/` reverse proxy + SPA fallback), `docker-compose.yml`, and SQL migrations. `playwright` is isolated under the `[datagen]` extra in `pyproject.toml` so runtime API/worker images remain lean. Live Docker daemon verification inside Kaggle kernels remains `BLOCKED`.
