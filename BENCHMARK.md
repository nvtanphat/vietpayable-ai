# Benchmark Results — VietPayable AI

All entries must come strictly from executed Kaggle runs with linked artifact paths and SHA-256 manifests. No mock or estimated numbers are recorded as results.

## Deterministic Routes & Oracles (Synthetic Dev, `bench-oracles` CPU)

Artifact: `artifacts/test_reports/oracles_cpu_report.json` (`SHA256_OK=True`, `249.29s`, `0.00h` GPU). Synthetic data only — **not** real-world VAT performance.

| Route | Dev Docs | Critical EM (macro/micro) | All-Critical Doc EM | Field F1 | Line-Item F1 | Unsupported Critical | P50 / P95 Latency |
|---|---:|---:|---:|---:|---:|---:|---:|
| XML (`defusedxml`) | 100 | 1.0000 / 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0 | — |
| Digital PDF IR (`pdfplumber`) | 68 | 1.0000 / 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0 | 65.58 ms / 122.05 ms |

## Model Eligibility & Screening (G2 — Run M)

| Candidate | Revision | License | VN Support | Trainable on T4 | Critical EM | Field F1 | Line-Item F1 | Evidence Match | P50/P95 Latency | Peak VRAM | Status |
|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---|
| PP-OCRv5 + PP-StructureV3 (`lang='vi'`, resolved to `PP-OCRv6_medium_det/rec` via PaddleOCR) | paddleocr latest | Apache-2.0 | Yes | CPU wheel (OneDNN PIR bug fixed via `enable_mkldnn=False`) | — (recall 1.0000 on inv_no/mst/total) | — | — | — | 47.4s / 64.2s (CPU) | CPU | PASS (10 dev) |
| PaddleOCR-VL-1.8 (`PaddlePaddle/PaddleOCR-VL-1.8`) | `7ce6ff8e4aac` | Apache-2.0 | Yes | T4 FP16 smoke OK (`transformers` warnings) | — (OCR smoke OK) | — | — | — | 238.0s cold (1st gen) | 2.22 GB | PASS (smoke) |
| Qwen3-VL-2B-Instruct | pending | pending | pending | pending | — | — | — | — | — | — | NOT_RUN |
| Qwen3-VL-4B-Instruct | pending | pending | pending | pending | — | — | — | — | — | — | NOT_RUN |

## Decision Experiments (E1 / E2 / E3 / Q)

| Run | Comparison | Dev Cohort | Critical EM | Field F1 | Line-Item F1 | Unsupported Critical | P50/P95 | Decision | Artifact |
|---|---|---|---:|---:|---:|---:|---:|---|---|
| E1 | Original vs adaptive preprocessing | — | — | — | — | — | — | NOT_RUN | — |
| E2 | Fixed vs layout-aware dynamic res | — | — | — | — | — | — | NOT_RUN | — |
| E3 | Pretrained vs fine-tuned | — | — | — | — | — | — | NOT_RUN | — |
| Q | Native vs optimized runtime | — | — | — | — | — | — | NOT_RUN | — |

## Reliability, Reconciliation & E2E (G4 / G5 / G8)

| Suite | Result | Numerator / Denominator | Upper 95% Bound | Artifact |
|---|---|---|---:|---|
| Synthetic calibration (dev, digital) | MEASURED (small n) | 0 / 20 false accepts (Brier `0.000121`, ECE `0.011`) | 0.139108 | `artifacts/test_reports/oracles_cpu_report.json` |
| Real VAT frozen test (G9) | BLOCKED | 0 / 0 | — | Real VAT unavailable |
| Deterministic 3-way scenarios & live PG (G5) | PASS | 34 / 34 tests (32 unit + 2 live PG concurrency) | — | `artifacts/test_reports/business_test_report.json`, `artifacts/test_reports/e2e_report.json` |
| ERPNext real draft integration (G7a) | BLOCKED | — | — | Live ERPNext sandbox not configured (verified HTTP 503 fail-closed) |
| Playwright browser E2E (G8) | PASS (v2; v3 visual-fix re-running) | 2/2 uploads + edit + approve + export + 503 check | — | `artifacts/demo/` |
