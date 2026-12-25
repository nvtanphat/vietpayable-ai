# Benchmark Results — VietPayable AI

All entries come strictly from executed Kaggle runs with linked artifact paths and SHA-256 manifests. No mock or estimated numbers are recorded.

## Deterministic Routes & Oracles (Synthetic Dev, `bench-oracles` CPU)

Prior run on ReportLab v1 (`artifacts/test_reports/oracles_cpu_report.json`, `SHA256_OK=True`, `249.29s`, `0.00h` GPU). **Re-running as `bench-oracles` v2 on HTML/CSS/SVG v5 dataset (`2,651` pages).** Synthetic data only — **not** real-world VAT performance.

| Route | Dataset | Dev Docs | Critical EM (macro/micro) | All-Critical Doc EM | Field F1 | Line-Item F1 | Unsupported Critical | P50 / P95 Latency |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| XML (`defusedxml`) | ReportLab v1 | 100 | 1.0000 / 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0 | — |
| Digital PDF IR (`pdfplumber`) | ReportLab v1 | 68 | 1.0000 / 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0 | 65.58 ms / 122.05 ms |

## Model Eligibility & Screening — Prior ReportLab v1 Baseline (`model-benchmark` v2, T4)

Artifact: `artifacts/test_reports/model_benchmark_v1_data_report.json` (`1.163h` GPU, `dev_selection` `20` docs, `max_new_tokens=768`). Superseded for final winner lock by the **HTML/CSS/SVG v5 parallel benchmark** (`bench-qwen-2b` v1, `bench-qwen-4b` v1, `bench-paddle` v4 — currently running/queued).

| Candidate | Revision SHA | License | Trainable on T4 | Critical EM | Field F1 | Line-Item F1 | Schema Valid | P50 / P95 Latency | Peak VRAM | Status |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---|
| PP-OCRv5 (resolved to `PP-OCRv6_medium` via default PaddleOCR) | paddleocr latest | Apache-2.0 | CPU wheel (`enable_mkldnn=False`) | — (recall 1.0000 on 3 fields) | — | — | — | 47.4s / 64.2s | CPU | PASS (10 dev smoke; drift flagged) |
| PaddleOCR-VL-1.8 (`PaddlePaddle/PaddleOCR-VL-1.8`) | `7ce6ff8e4aac449e61f6086641912161b09216ae` | Apache-2.0 | T4 FP16 smoke OK | — (OCR smoke OK) | — | — | — | 238.0s cold (1st gen) | 2.22 GB | PASS (smoke) |
| Qwen3-VL-2B-Instruct | `89644892e4d85e24eaac8bacfd4f463576704203` | Apache-2.0 | Pending smoke | 0.2333 | 0.3218 | 0.2353 | 0.45 | 48.6s / 56.0s | 1.92 GB | PASS (20 dev v1) |
| Qwen3-VL-4B-Instruct | `ebb281ec70b05090aa6165b016eac8ec08e71b17` | Apache-2.0 | Pending smoke | 0.3667 | 0.5238 | 0.4667 | 0.40 | 62.7s / 63.3s | 3.41 GB | PASS (20 dev v1) |

*Note on PaddleOCR drift:* `bench-paddle` v3 called `PaddleOCR(lang='vi')` without `ocr_version`, which auto-downloaded `PP-OCRv6_medium`. `bench-paddle` v4 explicitly passes `ocr_version='PP-OCRv5'` and logs `resolved_models` and `PPStructureV3` availability.

## Decision Experiments (E1 / E2 / E3 / Q)

| Run | Dataset | Comparison | Dev Cohort | Critical EM | Field F1 | Line-Item F1 | P50 / P95 | Decision | Artifact |
|---|---|---|---:|---:|---:|---:|---:|---|---|
| E1 | ReportLab v1 | Original vs adaptive prep (`Qwen3-VL-4B`) | 12 | 0.3750 | 0.5294 | 0.5057 (+3.9 pp) | 62.7s / 63.6s | Preliminary positive; re-verify on HTML v5 | `artifacts/test_reports/model_benchmark_v1_data_report.json` |
| E2 | ReportLab v1 | Fixed vs layout crops (`Qwen3-VL-4B`) | 12 | 0.2917 (-7.5 pp) | 0.4118 | 0.3908 | 62.3s / 63.3s | Negative (split pixel cap degraded global view); re-verify on HTML v5 | `artifacts/test_reports/model_benchmark_v1_data_report.json` |
| E3 | HTML v5 | Pretrained vs fine-tuned | — | — | — | — | — | PENDING (waits for G2 winner & G3) | — |
| Q | HTML v5 | Native vs optimized runtime | — | — | — | — | — | PENDING (waits for G3/G4) | — |

## Reliability, Reconciliation & E2E (G4 / G5 / G7a / G8)

| Suite | Result | Numerator / Denominator | Upper 95% Bound | Artifact |
|---|---|---|---:|---|
| Synthetic calibration (dev, digital, v1) | MEASURED (small n) | 0 / 20 false accepts (Brier `0.000121`, ECE `0.011`) | 0.139108 | `artifacts/test_reports/oracles_cpu_report.json` |
| Real VAT frozen test (G9) | BLOCKED | 0 / 0 | — | Real VAT unavailable |
| Deterministic 3-way scenarios & live PG (G5) | PASS | 36 / 36 tests (34 v6 + 2 live PG16) | — | `artifacts/test_reports/business_test_report.json`, `artifacts/test_reports/e2e_report.json` |
| ERPNext real draft integration (G7a) | IN_PROGRESS | Native v15 bootstrapped OK (`erpnext-e2e` v3); v4 seeding running | — | `artifacts/kaggle_outputs/erpnext-e2e/erpnext_e2e_report.json` |
| Playwright browser E2E (G8) | PASS (v4; v5 running on HTML v5) | 2/2 uploads + edit + approve + export + 503 check | — | `artifacts/demo/` |
