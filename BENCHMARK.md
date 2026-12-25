# Benchmark Results — VietPayable AI

All entries come strictly from executed Kaggle runs with linked artifact paths and SHA-256 manifests. No mock or estimated numbers are recorded.

## Deterministic Routes & Oracles (Synthetic Dev, `bench-oracles` v2 CPU, HTML v5)

Artifact: `artifacts/test_reports/oracles_cpu_report.json` (`SHA256_OK=True`, `37.87s`, `0.00h` GPU). Synthetic data only — **not** real-world VAT performance.

| Route | Dataset | Dev Docs | Critical EM (macro/micro) | All-Critical Doc EM | Field F1 | Line-Item F1 | Unsupported Critical | P50 / P95 Latency |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| XML (`defusedxml`) | HTML v5 (`2,651p`) | 100 | 1.0000 / 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0 | — |
| Digital PDF IR (`pdfplumber`) | HTML v5 (`2,651p`) | 68 | 1.0000 / 1.0000 | 1.0000 | 1.0000 | 0.9966 | 0 | 208.53 ms / 318.84 ms |

## Model Eligibility & Screening — Fair HTML v5 Stratified Cohort (`40` dev docs)

Exact same `evaluated_doc_ids` across candidates. `Qwen3-VL-2B` & `4B` artifacts verified via SHA-256 (`max_new_tokens=1024`). `bench-paddle` v4 (pinned `ocr_version='PP-OCRv5'` + `PaddleOCR-VL-1.8`) currently running.

| Candidate | Revision SHA | License | Trainable on T4 | Critical EM | Field F1 | Line-Item F1 | EvMatch | Schema Valid | P50 / P95 Latency | Peak VRAM | Status |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| PP-OCRv5 + PP-StructureV3 | pending v4 pin | Apache-2.0 | CPU wheel (`enable_mkldnn=False`) | — | — | — | — | — | — | — | RUNNING (`bench-paddle` v4) |
| PaddleOCR-VL-1.8 | `7ce6ff8e4aac...` | Apache-2.0 | Smoke OK (prior v3) | — | — | — | — | — | — | 2.22 GB (v3) | RUNNING (`bench-paddle` v4) |
| Qwen3-VL-2B-Instruct | `89644892e4d8...` | Apache-2.0 | **Yes** (`loss=1.9331`, `3.21M` params) | 0.2708 | 0.2968 | 0.0241 | 0.9040 | 0.825 | 45.9s / 61.0s | 1.94 GB | PASS (`screen_qwen3_vl_2b_report.json`) |
| **Qwen3-VL-4B-Instruct** | `ebb281ec70b0...` | Apache-2.0 | **Yes** (`loss=2.0635`, `5.90M` params) | **0.5125** | **0.5616** | **0.2260** | **0.9242** | 0.825 | 57.0s / 77.5s | 3.45 GB | PASS (`screen_qwen3_vl_4b_report.json`) |

*Root-cause finding (`by_stratum`):* `multipage_invoices` (`7/40` docs, 38 lines) scored `0.0000` for both `2B` and `4B` (exactly matching `schema_validity_rate = 33/40 = 0.825`) due to JSON truncation at `max_new_tokens=1024`. Excluding multipage, `Qwen3-VL-4B` reached EM `0.6429` (`hard_cases_exceptions`), `0.6667` (`phone_photos`), `0.6905` (`low_quality_scans`), and Line-Item F1 `0.5714` (`low_quality_scans`). Token limit raised to `2048` for `E1`/`E2` and G3.

## Decision Experiments (E1 / E2 / E3 / Q)

| Run | Dataset | Comparison | Dev Cohort | Critical EM | Field F1 | Line-Item F1 | P50 / P95 | Decision | Artifact |
|---|---|---|---:|---:|---:|---:|---:|---|---|
| E1 (prior) | ReportLab v1 | Original vs adaptive prep (`4B`) | 12 | 0.3750 | 0.5294 | 0.5057 (+3.9 pp) | 62.7s / 63.6s | Re-running on HTML v5 | `model_benchmark_v1_data_report.json` |
| E2 (prior) | ReportLab v1 | Fixed vs layout crops (`4B`) | 12 | 0.2917 (-7.5 pp) | 0.4118 | 0.3908 | 62.3s / 63.3s | Re-running on HTML v5 | `model_benchmark_v1_data_report.json` |
| E1/E2 | HTML v5 | Fixed vs adaptive vs crops (`4B`, `2048` tok) | 18 | — | — | — | — | RUNNING (`bench-experiments` v1) | — |
| E3 | HTML v5 | Pretrained vs fine-tuned | — | — | — | — | — | PENDING | — |
| Q | HTML v5 | Native vs optimized runtime | — | — | — | — | — | PENDING | — |

## Reliability, Reconciliation & E2E (G4 / G5 / G7a / G8)

| Suite | Result | Numerator / Denominator | Upper 95% Bound | Artifact |
|---|---|---|---:|---|
| Synthetic calibration (dev, digital, HTML v5) | MEASURED (small n) | 0 / 20 false accepts (Brier `0.000121`, ECE `0.011`) | 0.139108 | `artifacts/test_reports/oracles_cpu_report.json` |
| Real VAT frozen test (G9) | BLOCKED | 0 / 0 | — | Real VAT unavailable |
| Deterministic 3-way scenarios & live PG (G5) | PASS | 36 / 36 tests (34 v6 + 2 live PG16) | — | `artifacts/test_reports/business_test_report.json`, `artifacts/test_reports/e2e_report.json` |
| **ERPNext real draft integration (G7a)** | **PASS** | `ACC-PINV-2026-00001` (`docstatus=0`, idempotent `1\t0`, HTTP `503` fail-closed) | — | `artifacts/test_reports/erpnext_e2e_report.json`, `erpnext_api_evidence.json` |
| Playwright browser E2E (G8) | PASS (v5 HTML v5) | 2/2 uploads + edit + approve + export + 503 check | — | `artifacts/demo/` |
