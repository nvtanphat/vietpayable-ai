# Architecture Overview — VietPayable AI

Implemented modular monolith architecture directly reflecting repository source code at HEAD (`b6e4ffb` + Phase 9 docs).

## 1. System Boundaries & Execution Model

- **Control plane (local):** Source editing, Git versioning, job dispatch, SHA-256 verification, and lightweight artifact replay (`tools/replay_demo_server.py`).
- **Compute plane (Kaggle CLI):** Data generation, validation, benchmarking, fine-tuning, PostgreSQL/worker runtime tests, native ERPNext v15 verification, and Playwright E2E/video recording execute via [`kaggle/runner.py`](../kaggle/runner.py) and [`configs/kaggle.yaml`](../configs/kaggle.yaml).
- **Storage & state:** PostgreSQL 16 (`infra/migrations/0001_initial_schema.sql` + `0002_workflow_and_evidence.sql`) stores invoices, original AI predictions (`original_extracted_json`), independent evidence (`evidence_json`), match details (`match_json`), heuristic reliability fields, purchase orders, goods receipts, immutable audit events, durable jobs, and outbox events. Raw bytes live in [`src/integrations/storage.py`](../src/integrations/storage.py) with `Path.is_relative_to()` traversal protection.
- **Fail-closed external dependencies:** Missing `DATABASE_URL` or `AUTH_SECRET` fails startup. Missing ERPNext config returns HTTP `503`; transport/API errors wrap into `ErpIntegrationError` (HTTP `502`).

## 2. Document Processing & Independent Evidence Routes

1. **XML (`xml`):** XXE-safe `defusedxml` parser ([`src/domain/xml_parser.py`](../src/domain/xml_parser.py)) + XPath evidence verification (`verify_xml_evidence()` in [`src/document_ai/evidence_audit.py`](../src/document_ai/evidence_audit.py)).
2. **Digital PDF (`digital_pdf`):** `pdfplumber` / `pypdf` Document IR ([`src/document_ai/pdf_extractor.py`](../src/document_ai/pdf_extractor.py), [`src/document_ai/table_reconstruction.py`](../src/document_ai/table_reconstruction.py)) with row-arithmetic quantity disambiguation (`_disambiguate_quantity()` resolving `2.500` vs `2500`), dynamic header bounds, and per-field token polygon verification (`verify_pred_against_tokens()`). Zero `PyMuPDF` usage.
3. **Scan / photo (`photo`):** `Qwen/Qwen3-VL-4B-Instruct` merged FP16 SDPA + recovered G3 LoRA (`ac21da2ee14f...`) via [`src/document_ai/vlm_service.py`](../src/document_ai/vlm_service.py), `INTER_CUBIC` deskew-only preprocessing, page-aware band pipeline (`proactive_multipage_bands=2`, `overlap_ratio=0.08`), deterministic cross-page merging ([`src/document_ai/multipage_merge.py`](../src/document_ai/multipage_merge.py)), and **independent Tesseract `vie+eng` TSV OCR evidence** ([`src/document_ai/ocr_evidence.py`](../src/document_ai/ocr_evidence.py)) with SHA-256 caching and zero ground-truth access.

## 3. Reliability, Matching & Evaluation Integrity

- **Metrics:** [`src/document_ai/metrics_schema.py`](../src/document_ai/metrics_schema.py) and [`src/document_ai/metrics.py`](../src/document_ai/metrics.py) expose 3-layer header metrics (`6` critical, `10` extracted, `13` canonical), full line-item columns (`7` extracted / `10` canonical) plus legacy 3-col comparison, type-specific tolerances (`configs/evaluation_policy.yaml`), and `binomial_upper_bound()`.
- **Calibration & abstention:** [`src/document_ai/calibration.py`](../src/document_ai/calibration.py) separates heuristic reliability (`reliability_kind: "heuristic"`) from calibrated probabilities (`None` unless dev temperature fitted). Safe `auto_ready` vetoes on missing schema, missing critical fields, unsupported evidence, invalid line items, arithmetic failure, duplicates, failed PO match, or VLM scan/photo routes.
- **Database-backed matching:** [`src/workers/matching_db.py`](../src/workers/matching_db.py) performs live PostgreSQL duplicate detection (`seller_tax_id + invoice_series + invoice_number`) and 3-way PO/GR matching (`purchase_orders`, `goods_receipts`).

## 4. Backend API (`apps/api/`)

- `routes_invoices.py`: upload, server-side search/filter/sort/pagination (`invoice_helpers.py` SQL whitelist), retry, and audited header + line-item edits (keeping `original_extracted_json` untouched).
- `routes_invoice_files.py`: authenticated raw download + `pypdfium2` page raster preview (`PREVIEW_RENDER_SCALE = 1.6`).
- `routes_actions.py`: login, approve, reject, rematch (`POST /rematch`), ERPNext draft creation (dynamic `Actual` VAT tax line via `ErpNextClient.lookup_tax_account()` + read-back `docstatus == 0` check + snapshot SHA-256), single JSON/XLSX export, and batch Excel export (`POST /export-batch`).
- `routes_procurement.py`: searchable PO (`GET/POST /pos`) and Goods Receipt (`GET/POST /grs`) endpoints.
- `routes_workspace.py`: live SQL `GET /overview`, `GET /suppliers`, and `GET /audit-logs`.

## 5. Frontend AP Workspace (`apps/web/`)

Fixed `100vh` neutral white/slate/navy accounting shell (`Be Vietnam Pro`, zero mock/hardcoded data, independent internal scrolling):
- `App.tsx`: persistent multi-file `Tải hóa đơn lên` sidebar trigger + 5 live views.
- `features/overview/OverviewScreen.tsx`: live SQL summary table, recent invoices, recent audit activity.
- `features/inbox/InboxScreen.tsx`: quick status underline tabs, search/filter/sort, pagination, checkboxes + batch Excel export, duplicate original link, retry.
- `features/review/ReviewScreen.tsx`, `LineItemsEditor.tsx`, `PoMatchTab.tsx`: multi-page preview with single-field navy focus highlight, formatted XML view, always-inline editable line items (VAT dropdown, delete, `+ Thêm dòng`, live arithmetic balance, `Tính lại tổng`), `datalist` suppliers/POs, live PO rematch, preserved original values, audit history, approve/reject, ERPNext draft trigger, JSON/XLSX export.
- `features/po/PurchaseOrdersView.tsx`: searchable `Đơn mua hàng` and `Phiếu nhập kho` tabs.
- `features/suppliers/SuppliersView.tsx` & `features/audit/AuditLogsView.tsx`: live supplier directory and global immutable audit log.
- `labels.ts`: Vietnamese UI translation map, amount input formatting/stripping, numeric equality comparison, and XML pretty-printer.

## 6. Deployment & Packaging

`infra/` contains Dockerfiles, Nginx `/api/` proxy, `docker-compose.yml`, and SQL migrations (`0001`, `0002`). Python direct + transitive deps are pinned in `requirements.lock` (`80` packages) and frontend deps in `apps/web/package-lock.json`. Live Docker daemon verification inside Kaggle kernels remains `BLOCKED`.
