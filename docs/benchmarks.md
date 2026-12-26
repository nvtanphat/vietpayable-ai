# Historical Benchmark Archive — VietPayable AI

> **Superseded notice:** Sections 1+ below record the **pre-hardening** `full_eval_test_merged.json` (`f0942110...`) run before Phase 1 removed ground-truth `annotations.json` evidence reads and added full 7-column / 10-field / 13-canonical metrics. For the **current, leakage-free, fair same-cohort `n=200` comparison** (`pretrained` vs `finetuned` vs `hybrid` vs separate XML deterministic), read [`FINAL_BENCHMARK_REPORT.md`](../FINAL_BENCHMARK_REPORT.md).

Every value below comes directly from executed Kaggle jobs with verified SHA-256 manifests. No mocked or estimated numbers are included. All document-level accuracy metrics are on **synthetic HTML/CSS/SVG Vietnamese VAT invoices (`data-build` v5, `2,651` pages)** and do **not** represent real-world VAT performance.

## 1. Frozen Synthetic Test `n=200` — Final Recovered Pipeline (Phase E)

Evaluated **once** on unseen frozen `test` split (`200` documents, `4× T4` stratified shards across `full-eval` v2 & `full-eval-b` v2, zero tuning on test) with promoted adapter `ac21da2ee14fc39962812e19215a669a224b1979b0ecdb82451f8bfc9133f537`, merged FP16 SDPA, `EXTRACTION_PROMPT`, `2-band overlap=0.08` on multipage page 1, `1,048,576` px digital / `1,572,864` px scan+photo, `INTER_CUBIC` deskew-only (`allow_clahe=False`).

Source: `artifacts/test_reports/full_eval_test_merged.json` (`SHA-256: f0942110c036...`) & shard reports `full_eval_test_{0..3}of4.json` (`artifacts/manifests/full_eval_test.sha256`). Note: `full-eval` v2 and `full-eval-b` v2 raised `TypeError: Decimal is not JSON serializable` on the final `hybrid.jsonl` write *after* saving all 4 `full_eval_test_*of4.json` and `_records.jsonl` files cleanly; fixed via `default=str` in `abbb426`.

| Metric | Old Baseline (`dev n=20`) | Dev `n=100` (`SEGMENT_PROMPT`) | Target | **Frozen Test `n=200` (`VLM-only`)** | **Frozen Test `n=200` (`Hybrid`)** |
|---|---:|---:|---:|---:|---:|
| Critical EM (macro / micro) | 0.8500 | 0.9867 | ≥ 0.98 | **0.9992 / 0.9992** (`1,199/1,200`) | **1.0000 / 1.0000** |
| All-Critical Doc EM | 0.8500 | 0.9200 (`[0.85, 0.9589]`) | ≥ 0.95 | **0.9950** (`[0.9722, 0.9991]`) | **1.0000** (`200/200`) |
| Field F1 | 0.9189 | 0.9867 | ≥ 0.98 | **0.9992** | **1.0000** |
| Line-Item F1 | 0.6133 | 0.9449 | ≥ 0.95 | **0.9831** (`192/200` docs `1.0000`) | **0.9920** |
| Schema Validity | 0.8500 | 1.0000 | ≥ 0.99 | **1.0000** (`200/200`) | **1.0000** |
| Evidence Match Rate | 1.0000* | 0.9883 | ≥ 0.99 | **0.9992** | **1.0000** |
| Unsupported Auto-Ready | 0 | — | 0 | **0** (`1` flagged & routed to review) | **0** (`122/200` auto-ready, `FA=0`) |
| Peak VRAM (merged FP16 SDPA) | 10.91 GB | — | ≤ 14.56 GB | **9.42 GB** | — |
| Financial Consistency (`sub+tax=tot`) | — | 0.9300 | — | 0.9500 | — |

### Per-Stratum, Channel, Complexity & Layout Generalization (`VLM-only`, `n=200`)

| Slice | Docs | Critical EM | Doc EM | Field F1 | Line-Item F1 | EvMatch | Unsupported |
|---|---:|---:|---:|---:|---:|---:|---:|
| `standard_electronic` | 33 | 0.9949 | 0.9697 | 0.9949 | 1.0000 | 0.9949 | 1 |
| `complex_tables` | 34 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0 |
| `hard_cases_exceptions` | 33 | 1.0000 | 1.0000 | 1.0000 | 0.9918 | 1.0000 | 0 |
| `low_quality_scans` | 33 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0 |
| `phone_photos` | 33 | 1.0000 | 1.0000 | 1.0000 | 0.9815 | 1.0000 | 0 |
| `multipage_invoices` | 34 | **1.0000** | **1.0000** | **1.0000** | **0.9764** | **1.0000** | 0 |
| Channel: `digital` | 134 | 0.9988 | 0.9925 | 0.9988 | 0.9823 | 0.9988 | 1 |
| Channel: `photo` | 33 | 1.0000 | 1.0000 | 1.0000 | 0.9815 | 1.0000 | 0 |
| Channel: `scan` | 33 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0 |
| Complexity: `lines_1_6` | 132 | 0.9987 | 0.9924 | 0.9987 | 0.9934 | — | — |
| Complexity: `lines_7_20` | 34 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | — | — |
| Complexity: `lines_21_plus` | 34 | 1.0000 | 1.0000 | 1.0000 | 0.9764 | — | — |
| Cohort: `heldout_layout` (unseen layouts) | 100 | 0.9983 | 0.9900 | 0.9983 | 0.9958 | — | — |
| Cohort: `representative` | 100 | 1.0000 | 1.0000 | 1.0000 | 0.9792 | — | — |

**Cell accuracy (`VLM-only`, `n=200`):** `sku 0.9990`, `quantity 0.9844`, `unit_price 0.9990`, `line_amount 0.9975`, `vat_rate 0.9990`.

**Latency (`VLM-only`, merged FP16 SDPA on T4):** overall P50 `49.9s` / P95 `424.0s`; `scan` P50 `34.9s` / P95 `59.1s`; `photo` P50 `36.6s` / P95 `58.6s`; `digital` P50 `59.5s` / P95 `436.8s`; `lines_1_6` P50 `36.6s`; `lines_7_20` P50 `63.6s`; `lines_21_plus` P50 `419.6s` / P95 `684.1s`.

**Risk-coverage & calibration:**
- `VLM scan+photo` (`n=66`): Brier `0.0016`, ECE `0.0400`, `0` auto-ready false accepts (conservative `human_review_rate=1.0`).
- `Hybrid pipeline` (`n=200`, per-shard aggregate across `0..3`): `122/200` (`61.0%`) auto-ready, `0` false accepts, Brier `0.00067–0.00070`, ECE `0.0214–0.0220`.

### Honest Error Taxonomy (`VLM-only`, `n=200`)

- **Only 1 critical-field miss in 1,200 fields:** `TEST-02259` (`LF32`, held-out) predicted `00002259` instead of `0002259` — flagged immediately as `unsupported_or_hallucinated_field` and routed to review.
- **Only 8/200 docs with `line_item_f1 < 1.0`:**
  - `TEST-02150` (`LF25`, `0.6053`) & `TEST-02180` (`LF10`, `0.6316`): discount/zero column shifted into `quantity` on rows 15–20 while `sku`, `unit_price`, and `line_amount` stayed exact (`qty × unit_price != line_amount` catches 100%).
  - `TEST-02174` (`LF07`, `0.9867`) & `TEST-02234` (`LF07`, `0.9867`): missing row `29` at page seam — both flagged automatically by `ROW_ID_GAP:29` + `CROSS_PAGE_SUBTOTAL_MISMATCH`.
  - `TEST-02168` (`LF04`, `0.9870`): `39/38` rows after split — flagged by `CROSS_PAGE_SUBTOTAL_MISMATCH`.
  - `TEST-02254` (`LF17`, `0.8000`), `TEST-02255` (`LF36`, `0.8333`), `TEST-02117` (`LF33`, `0.7500`): single-digit numeric typos on `line_amount` — all caught by `ARITHMETIC_MISMATCH`.
- `TEST-02198`, `TEST-02108`, `TEST-02228`: initial `output_truncation` recovered cleanly to **`38/38` exact (`1.0000` Line F1)** via bounded vertical splits.

## 2. Quality Recovery Ablations (Phases A–D, Dev Split Only)

| Phase / Job | Key Finding / Measured Delta | Report |
|---|---|---|
| Phase A (`pipeline-audit` v1–v2, CPU) | `leak_free=true`, `prompt_mask=12/12`; **`300/300` multipage exceed `2,048` tok** (`min 3,936 / p50 4,087 / max 4,358`); CLAHE triggered on clean invoices (`gray.std() 30–36 < 38`); `html_renderer.py` ignored CSS `@page` margins, mis-paging 3–4 seam rows in `annotations.json` | `phase_a_audit_report.json` |
| Phase B/C (`recovery-ablation` v1, T4) | `B0` single-pass: EM `0.7500`, MP `0.0000` → `B2` (`EXTRACTION_PROMPT` + 2-band `0.08`): MP EM **`1.0000`**, Line F1 **`0.8772`**; `C1` deskew-only (no CLAHE): `5/5` scan+photo **`1.0000`**, P50 `46.0s` (`-12.6%`) | `phase_bc_ablation_report.json` |
| Phase D (`sft-recover` v2, T4) | Warm-start from `0e3e5d3ccabc...` (`324` unseen docs, `~565` unclipped examples, loss `0.0143 → 0.0004`) → `ac21da2ee14fc399...` | `g3_recovered_adapter.sha256` |
| Phase E Dev `n=100` (`full-eval` v1 + `b` v1) | `SEGMENT_PROMPT`: EM `0.9867`, Doc EM `0.9200`, Line F1 `0.9449`, MP Line F1 `0.9298` (dropped seam rows `27–34` due to `@page` label offset) | `full_eval_dev_merged.json` |
| Targeted Fix (`mp-verify` v1, T4) | Worst 5 multipage w/ `EXTRACTION_PROMPT` + 2-band `0.08`: EM **`1.0000`**, Line F1 **`0.9974`** (`189/190` lines, `ROW_ID_GAP:29` caught lone miss); worst 5 photos w/ `1.57M` px + `INTER_CUBIC` deskew: **`1.0000` ALL** | `mp_verify_report.json` |

## 3. Deterministic Routes & Initial G2 Four-Model Screening (Historical Baseline)

| Route / Candidate | Revision | Dev n | Critical EM | Field F1 | Line-Item F1 | Latency P50 / P95 | Report |
|---|---|---:|---:|---:|---:|---:|---|
| XML (`defusedxml`) | — | 100 | 1.0000 | 1.0000 | 1.0000 | — | `oracles_cpu_report.json` |
| Digital PDF IR (`pdfplumber`) | — | 68 | 1.0000 | 1.0000 | 0.9966 | 208.5 ms / 318.8 ms | `oracles_cpu_report.json` |
| PP-OCRv5 + PP-StructureV3 | `explicit_PP-OCRv5` | 40 | 0.1667* | 0.2857* | 0.0000 | 127.5s / 364.8s (CPU) | `ppocr_v5_cpu_report.json` |
| PaddleOCR-VL-1.8 | `7ce6ff8e4aac...` | 10 | 0.4333** | 0.5977 | 0.0000 | 557.1s / 557.7s (2.35 GB) | `paddleocr_vl_report.json` |
| Qwen3-VL-2B-Instruct | `89644892e4d8...` | 40 | 0.2708 | 0.2968 | 0.0241 | 45.9s / 61.0s (1.94 GB) | `screen_qwen3_vl_2b_report.json` |
| **Qwen3-VL-4B-Instruct (G2 winner)** | `ebb281ec70b0...` | 40 | **0.5125** | **0.5616** | **0.2260** | 57.0s / 77.5s (3.45 GB) | `screen_qwen3_vl_4b_report.json` |

*Notes:* `*` `PP-OCRv5` used pre-fix accented regex anchors; `**` `PaddleOCR-VL-1.8` ran `n=10` at `max_new_tokens=512` (`~9.3 min/page`). Initial `E3_AFTER` (`n=20`, adapter `0e3e5d3ccabc...`) measured EM `0.8500`, Field F1 `0.9189`, Line F1 `0.6133`, MP `0.0000`, serving load `6.18s` (`9.5×` vs NF4), microbenchmark P50 `37.81s` (`1.88×` vs unmerged NF4).

## 4. Reliability, QA, Live ERPNext v15 & Unified E2E

| Suite | Status | Measured Result | Artifact |
|---|---|---|---|
| Synthetic calibration (`scan+photo n=66`) | MEASURED | Brier `0.0016`, ECE `0.0400`, `0` auto-ready FA (`human_review_rate=1.0`) | `full_eval_test_merged.json` |
| Real VAT pilot (G9) | **BLOCKED** | `0 / 0` authorized real originals | — |
| QA & live PostgreSQL (G5) | **PASS** | `ruff` PASS, `mypy` `62` files PASS, **`50 / 50`** (`48` unit/API + `2` live PG16) | `business_test_report.json`, `unified_e2e_report.json` |
| Unified T4 E2E (G7a/G8, `unified-e2e` v2) | **PASS** | `616.34s`, PG16 + FastAPI + real `Qwen3-VL-4B` photo (`0002005`) + multipage PDF (`Page 1/2 -> 2/2`, `5` SVG boxes) + live ERPNext v15 Draft **`ACC-PINV-2026-00001`** (`docstatus=0`, idempotent `1\t0`), `401/403/409`, JSON/XLSX export, WebM video | `unified_e2e_report.json`, `artifacts/demo/` |
