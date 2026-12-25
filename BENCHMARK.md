# Benchmark Results — VietPayable AI

All entries come strictly from executed Kaggle runs with linked artifact paths and SHA-256 manifests. No mock or estimated numbers are recorded.

## Deterministic Routes & Oracles (Synthetic Dev, `bench-oracles` v2 CPU, HTML v5)

Artifact: `artifacts/test_reports/oracles_cpu_report.json` (`SHA256_OK=True`, `37.87s`, `0.00h` GPU). Synthetic data only — **not** real-world VAT performance.

| Route | Dataset | Dev Docs | Critical EM (macro/micro) | All-Critical Doc EM | Field F1 | Line-Item F1 | Unsupported Critical | P50 / P95 Latency |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| XML (`defusedxml`) | HTML v5 (`2,651p`) | 100 | 1.0000 / 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0 | — |
| Digital PDF IR (`pdfplumber`) | HTML v5 (`2,651p`) | 68 | 1.0000 / 1.0000 | 1.0000 | 1.0000 | 0.9966 | 0 | 208.53 ms / 318.84 ms |

## Model Eligibility & Screening — Fair HTML v5 Stratified Cohort (`40` dev docs)

Exact same `evaluated_doc_ids` across `Qwen3-VL-2B`, `Qwen3-VL-4B`, and `PP-OCRv5` (`40` dev docs; `PaddleOCR-VL-1.8` ran on `10` dev docs at `max_new_tokens=512` due to `~9.3 min/page` latency). All four artifacts verified via SHA-256.

| Candidate | Revision SHA | License | Trainable on T4 | Critical EM | Field F1 | Line-Item F1 | EvMatch | Schema Valid | P50 / P95 Latency | Peak VRAM | Status |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| PP-OCRv5 + PP-StructureV3 (`latin_PP-OCRv5_mobile_rec` + `PP-OCRv5_server_det`, `PPStructureV3` available) | `explicit_PP-OCRv5` | Apache-2.0 | CPU wheel (`enable_mkldnn=False`) | 0.1667* | 0.2857* | 0.0000 | 1.0000 | — | 127.5s / 364.8s (CPU) | CPU | PASS (`ppocr_v5_cpu_report.json`, regex KV baseline*) |
| PaddleOCR-VL-1.8 | `7ce6ff8e4aac...` | Apache-2.0 | Smoke OK (prior v3) | 0.4333** | **0.5977** | 0.0000 | **1.0000** | — | 557.1s / 557.7s | 2.35 GB | PASS (`paddleocr_vl_report.json`, 10 dev; **10× slower**) |
| Qwen3-VL-2B-Instruct | `89644892e4d8...` | Apache-2.0 | **Yes** (`loss=1.9331`, `3.21M` params) | 0.2708 | 0.2968 | 0.0241 | 0.9040 | 0.825 | 45.9s / 61.0s | 1.94 GB | PASS (`screen_qwen3_vl_2b_report.json`) |
| **Qwen3-VL-4B-Instruct** | `ebb281ec70b0...` | Apache-2.0 | **Yes** (`loss=2.0635`, `5.90M` params) | **0.5125** | **0.5616** | **0.2260** | **0.9242** | 0.825 | 57.0s / 77.5s | 3.45 GB | PASS (`screen_qwen3_vl_4b_report.json`) |

*Caveats & G2 Winner Lock:* `*` `PP-OCRv5` (`0.1667`) used pre-fix accented Vietnamese regex anchors (`strip_diacritics()` added in `4ad2308`). `**` `PaddleOCR-VL-1.8` (`10` dev docs, `max_new_tokens=512`) reached `invoice_number=0.90`, `invoice_date=0.90`, `seller_tax_id=0.80`, `evidence_match=1.0`, stopped before totals, and ran **`557.1s/page` (~9.3 min/page)** on T4. **Locked G2 Winner: `Qwen3-VL-4B-Instruct`** (best EM & line-item F1, `10×` faster than `PaddleOCR-VL-1.8`, verified QLoRA T4 trainability).

*Root-cause finding (`by_stratum`):* `multipage_invoices` (38 lines across 2 pages) scored `0.0000` at both `max_new_tokens=1024` (`7/40` docs) **and** `2048` (`3/18` docs in E1/E2) — full 38-line Vietnamese JSON exceeds `2,048` output tokens and requires per-page extraction + deterministic cross-page merge. E1 (OpenCV adaptive prep) hurt scan EM (`0.5000 → 0.2778`) and Line-Item F1 (`0.5000 → 0.2222`); E2 (layout crops under shared pixel budget) crashed EM (`0.4352 → 0.1852`), EvMatch (`0.8889 → 0.4583`), and unsupported count (`10 → 39`). Therefore **Original RGB + Single Global View** is locked for G3.

## Decision Experiments (E1 / E2 / E3 / Q)

| Run | Dataset | Comparison | Dev Cohort | Critical EM | Field F1 | Line-Item F1 | P50 / P95 | Decision | Artifact |
|---|---|---|---:|---:|---:|---:|---:|---|---|
| E1 (prior) | ReportLab v1 | Original vs adaptive prep (`4B`) | 12 | 0.3750 | 0.5294 | 0.5057 (+3.9 pp) | 62.7s / 63.6s | Re-running on HTML v5 | `model_benchmark_v1_data_report.json` |
| E2 (prior) | ReportLab v1 | Fixed vs layout crops (`4B`) | 12 | 0.2917 (-7.5 pp) | 0.4118 | 0.3908 | 62.3s / 63.3s | Re-running on HTML v5 | `model_benchmark_v1_data_report.json` |
| E1/E2 | HTML v5 | Fixed vs adaptive vs crops (`4B`, `2048` tok) | 18 | Base `0.4352` / E1 `0.3889` / E2 `0.1852` | Base `0.4747` / E1 `0.4375` / E2 `0.2222` | Base `0.1377` / E1 `0.1033` / E2 `0.0307` | Base `59.6s/171.0s` | **REJECT E1 & E2; retain Original RGB + Global View** | `artifacts/test_reports/experiments_e1_e2_report.json` |
| E3 | HTML v5 (`Qwen3-VL-4B`, `1,400` train docs, vision frozen, `2048` tok) | Pretrained (`E3_BEFORE` NF4) vs Fine-tuned (`E3_AFTER` merged FP16 SDPA) | 20 | `0.4667` → **`0.8500`** (`doc EM 0.0000 → 0.8500`; `17/17` single-page = `1.0000`) | `0.5045` → **`0.9189`** | `0.2067` → **`0.6133`** (`0.9231–1.0000` single-page) | P50 `52.0s` / P95 `182.3s` | **PROMOTE adapter `0e3e5d3ccabc...` (`unsupported 11 → 0`, `EvMatch 0.8922 → 1.0000`)** | `artifacts/test_reports/runtime_profile_report.json` |
| Q (base) | HTML v5 | NF4 vs Pure FP16 SDPA (`4B` base, `512` tok) | 1 (warmup+3) | Parity `85132deacc6e` | — | — | NF4 `40.2s/40.2s` (load `65.0s`, `3.41GB`) vs **FP16 `38.1s/38.1s` (load `6.9s`, `9.42GB`)** | Superseded by adapter `Q` below | Prior `demo-release` v1 |
| **Q (G3 adapter)** | HTML v5 | NF4 (unmerged LoRA) vs **Merged FP16 SDPA** (`4B` + `0e3e5d3ccabc...`, `512` tok) | 1 (warmup+3) | Parity `85132deacc6e` | — | — | NF4 `70.9s/71.1s` (load `58.7s`, `3.54GB`) vs **Merged FP16 `37.8s/38.0s` (load `6.2s`, `10.91GB`)** | **LOCK Merged FP16 SDPA (`9.5×` faster cold load, `1.88×` faster inference)** | `artifacts/test_reports/runtime_profile_report.json` |

*G3 E3_AFTER per-stratum breakdown (merged FP16 SDPA, `n=20` synthetic HTML v5 dev docs — NOT real-world VAT performance):* `standard_electronic` (`n=3`), `complex_tables` (`n=4`), `hard_cases_exceptions` (`n=4`), and `low_quality_scans` (`n=3`) all hit **`1.0000` Critical EM / `1.0000` Line-Item F1 / `1.0000` EvMatch / `0` unsupported**; `phone_photos` (`n=3`) hit **`1.0000` Critical EM / `0.9231` Line-Item F1 / `1.0000` EvMatch / `0` unsupported**; `multipage_invoices` (`n=3`) remained **`0.0000`** because 38-line single-pass JSON exceeds `2,048` output tokens (handled by Digital PDF IR at `1.0000` EM / `150.5 ms` P50, or pending per-page `multipage_merge.py` VLM wiring). Note: NF4 `E3_AFTER` inside `model-train` v1 log (`13480s`, `idx=1402`) measured EM `0.8250`, Doc EM `0.7500`, Field F1 `0.8919`, Line F1 `0.6133`, EvMatch `0.9706`, unsupported `3`; `model-train` v1 hit a 1-char typo (`len(losses[-10])`) after saving all 3 checkpoints and was fixed in `0fa1706`.

## Reliability, Reconciliation & E2E (G4 / G5 / G7a / G8)

| Suite | Result | Numerator / Denominator | Upper 95% Bound | Artifact |
|---|---|---|---:|---|
| Synthetic calibration (dev, digital, HTML v5) | MEASURED (small n) | 0 / 20 false accepts (Brier `0.000121`, ECE `0.011`) | 0.139108 | `artifacts/test_reports/oracles_cpu_report.json` |
| Real VAT frozen test (G9) | BLOCKED | 0 / 0 | — | Real VAT unavailable |
| Deterministic 3-way scenarios & live PG (G5) | PASS | 45 / 45 tests (43 v12 + 2 live PG16 v8) | — | `artifacts/test_reports/business_test_report.json`, `artifacts/test_reports/e2e_report.json` |
| **ERPNext real draft integration (G7a)** | **PASS** | `ACC-PINV-2026-00001` (`docstatus=0`, idempotent `1\t0`, HTTP `503` fail-closed) | — | `artifacts/test_reports/erpnext_e2e_report.json`, `erpnext_api_evidence.json` |
| Playwright browser E2E (G8) | PASS (v8 HTML v5, `9516f06`) | 2/2 uploads + edit + approve + export + clean 503 banner | — | `artifacts/demo/` |
