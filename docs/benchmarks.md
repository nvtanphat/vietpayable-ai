# Benchmark Results — VietPayable AI

Every value below comes directly from executed Kaggle jobs with verified SHA-256 manifests. No mocked or estimated numbers are included. All document-level accuracy metrics are on **synthetic HTML/CSS/SVG Vietnamese VAT invoices (`data-build` v5, `2,651` pages)** and do **not** represent real-world VAT performance.

## 1. Deterministic Routes & Oracles (G2, CPU)

Source: `artifacts/test_reports/oracles_cpu_report.json` (`bench-oracles` v2 CPU, `37.87s`, `0.00h` GPU).

| Route | Dev Docs | Critical EM (macro/micro) | All-Critical Doc EM | Field F1 | Line-Item F1 | Unsupported Critical | P50 / P95 Latency |
|---|---:|---:|---:|---:|---:|---:|---:|
| XML (`defusedxml`) | 100 | 1.0000 / 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0 | — |
| Digital PDF IR (`pdfplumber`) | 68 | 1.0000 / 1.0000 | 1.0000 | 1.0000 | 0.9966 | 0 | 208.53 ms / 318.84 ms |

In `demo-release` v4 (`artifacts/test_reports/runtime_profile_report.json`), Digital PDF IR on the `20`-doc calibration subset achieved `1.0000` Critical EM, `1.0000` Line-Item F1, cold `149.37 ms`, P50 `150.48 ms`, and P95 `153.97 ms`.

## 2. Candidate Screening — Four-Model Comparison (G2)

`Qwen3-VL-2B`, `Qwen3-VL-4B`, and `PP-OCRv5` ran on the same `40` stratified HTML v5 dev docs. `PaddleOCR-VL-1.8` ran on `10` dev docs at `max_new_tokens=512` due to `~9.3 min/page` latency.

| Candidate | Revision | License | T4 Trainability | Critical EM | Field F1 | Line-Item F1 | EvMatch | Schema Valid | P50 / P95 Latency | Peak VRAM | Report |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| PP-OCRv5 + PP-StructureV3 (`PP-OCRv5_server_det` + `latin_PP-OCRv5_mobile_rec`) | `explicit_PP-OCRv5` | Apache-2.0 | CPU wheel (`enable_mkldnn=False`) | 0.1667* | 0.2857* | 0.0000 | 1.0000 | — | 127.5s / 364.8s (CPU) | CPU | `ppocr_v5_cpu_report.json` |
| PaddleOCR-VL-1.8 | `7ce6ff8e4aac...` | Apache-2.0 | Smoke OK (prior run) | 0.4333** | 0.5977 | 0.0000 | 1.0000 | — | 557.1s / 557.7s | 2.35 GB | `paddleocr_vl_report.json` |
| Qwen3-VL-2B-Instruct | `89644892e4d8...` | Apache-2.0 | Yes (`loss=1.9331`, `3.21M` params) | 0.2708 | 0.2968 | 0.0241 | 0.9040 | 0.825 | 45.9s / 61.0s | 1.94 GB | `screen_qwen3_vl_2b_report.json` |
| **Qwen3-VL-4B-Instruct (winner)** | `ebb281ec70b0...` | Apache-2.0 | Yes (`loss=2.0635`, `5.90M` params) | **0.5125** | **0.5616** | **0.2260** | **0.9242** | 0.825 | 57.0s / 77.5s | 3.45 GB | `screen_qwen3_vl_4b_report.json` |

*Notes:*
- `*` `PP-OCRv5` (`0.1667`) used pre-fix accented Vietnamese regex anchors inside `error_analysis.py` (`strip_diacritics()` was added afterward in commit `4ad2308`).
- `**` `PaddleOCR-VL-1.8` (`n=10`, `max_new_tokens=512`) reached `invoice_number=0.90`, `invoice_date=0.90`, `seller_tax_id=0.80`, truncated before money totals, and ran `10×` slower than `Qwen3-VL-4B-Instruct`.
- **G2 winner lock:** `Qwen/Qwen3-VL-4B-Instruct` achieved the highest Critical EM and Line-Item F1 with verified QLoRA trainability on T4.

## 3. Decision Experiments (E1 / E2 / E3 / Q)

| Exp | Comparison | Dev n | Critical EM | Field F1 | Line-Item F1 | Latency (P50 / P95) | Decision | Evidence |
|---|---|---:|---:|---:|---:|---:|---|---|
| E1/E2 (prior) | ReportLab v1 baseline (`4B`, archived) | 12 | E1 `0.3750` / E2 `0.2917` | E1 `0.5294` / E2 `0.4118` | E1 `0.5057` / E2 `0.3908` | `62.7s / 63.6s` | Superseded by HTML v5 | `model_benchmark_v1_data_report.json` |
| E1/E2 | HTML v5: Base RGB vs Adaptive Prep (E1) vs Layout Crops (E2) (`4B`, `2048` tok) | 18 | Base **`0.4352`** / E1 `0.3889` / E2 `0.1852` | Base **`0.4747`** / E1 `0.4375` / E2 `0.2222` | Base **`0.1377`** / E1 `0.1033` / E2 `0.0307` | Base `59.6s / 171.0s` | **Reject E1 & E2; lock Original RGB + Global View** | `experiments_e1_e2_report.json` |
| **E3** | HTML v5: `E3_BEFORE` (NF4 base) vs **`E3_AFTER` (merged FP16 LoRA, `1,400` train docs, vision frozen, `2048` tok)** | 20 | `0.4667` → **`0.8500`** (Doc EM `0.0000 → 0.8500`) | `0.5045` → **`0.9189`** | `0.2067` → **`0.6133`** | `52.0s / 182.3s` | **Promote adapter `0e3e5d3ccabc...` (`unsupported 11 → 0`, `EvMatch 0.8922 → 1.0000`)** | `runtime_profile_report.json` |
| Q (base) | NF4 vs Pure FP16 SDPA (`4B` base, `512` tok) | 1 (w+3) | Parity `85132deacc6e` | — | — | NF4 `40.2s/40.2s` (load `65.0s`, `3.41 GB`) vs FP16 `38.1s/38.1s` (load `6.9s`, `9.42 GB`) | Superseded by adapter Q below | Prior `demo-release` v1 |
| **Q (adapter)** | NF4 (unmerged LoRA) vs **Merged FP16 SDPA** (`4B` + `0e3e5d3ccabc...`, `512` tok) | 1 (w+3) | Parity `85132deacc6e` | — | — | NF4 `70.9s/71.1s` (load `58.7s`, `3.54 GB`) vs **FP16 `37.8s/38.0s` (load `6.2s`, `10.91 GB`)** | **Lock Merged FP16 SDPA (`9.5×` cold load, `1.88×` inference)** | `runtime_profile_report.json` |

### E3_AFTER Per-Stratum Breakdown (Merged FP16 SDPA, `n=20` Synthetic HTML v5 Dev)

| Stratum | Docs | Critical EM | All-Critical Doc EM | Field F1 | Line-Item F1 | EvMatch | Unsupported |
|---|---:|---:|---:|---:|---:|---:|---:|
| `standard_electronic` | 3 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0 |
| `complex_tables` | 4 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0 |
| `hard_cases_exceptions` | 4 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0 |
| `low_quality_scans` | 3 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0 |
| `phone_photos` | 3 | 1.0000 | 1.0000 | 1.0000 | 0.9231 | 1.0000 | 0 |
| `multipage_invoices` | 3 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | — | 0 |
| **Overall** | **20** | **0.8500** | **0.8500** | **0.9189** | **0.6133** | **1.0000** | **0** |

**By channel:** `digital` (`n=14`): EM `0.7857`, Line F1 `0.5289` (contains all 3 `multipage_invoices`); `photo` (`n=3`): EM `1.0000`, Line F1 `0.9231`; `scan` (`n=3`): EM `1.0000`, Line F1 `1.0000`.

*Root-cause diagnosis:*
- Single-pass VLM JSON for 38-line `multipage_invoices` exceeds `2,048` output tokens and fails JSON parsing (`schema_validity_rate=0.8500`, `17/20`). Digital PDF IR handles those invoices at `1.0000` EM in `150.5 ms` P50; `src/document_ai/multipage_merge.py` implements deterministic cross-page merging for future per-page VLM inference.
- E1 adaptive OpenCV preprocessing degraded scan EM (`0.5000 → 0.2778`) and Line-Item F1 (`0.5000 → 0.2222`).
- E2 layout crops sharing `max_pixels=1,048,576` across global + crop views degraded digit legibility (`EM 0.4352 → 0.1852`, `EvMatch 0.8889 → 0.4583`, `unsupported 10 → 39`).
- During `model-train` v1 (NF4 eval at `13,480s`, `idx=1402`, prior to fixing the `len(losses[-10:])` report typo in commit `0fa1706`), NF4 `E3_AFTER` measured EM `0.8250`, Doc EM `0.7500`, Field F1 `0.8919`, Line F1 `0.6133`, EvMatch `0.9706`, and unsupported `3`. Merged FP16 SDPA re-evaluation in `demo-release` v4 (`COMPLETE`) removed NF4 quantization noise and eliminated the remaining 3 unsupported flags.

## 4. Reliability, Reconciliation, ERPNext & E2E (G4 / G5 / G7a / G8)

| Suite | Status | Measured Result | Artifact (under `artifacts/test_reports/` or `artifacts/demo/`) |
|---|---|---|---|
| Synthetic calibration (G4, dev digital) | MEASURED (small n) | `0 / 20` false accepts, Brier `0.000121`, ECE `0.011`, 95% upper bound `0.139108` | `runtime_profile_report.json` |
| Real VAT pilot (G9) | **BLOCKED** | `0 / 0` authorized real originals | — |
| QA & live PostgreSQL (G5) | **PASS** | `ruff` PASS, `mypy` `54` files PASS, `45 / 45` tests (`43` unit/API + `2` live PG16) | `business_test_report.json`, `e2e_report.json` |
| Live ERPNext v15 draft (G7a) | **PASS** | `PUR-ORD-2026-00001` + `MAT-PRE-2026-00001` + Draft `ACC-PINV-2026-00001` (`docstatus=0`, idempotent `1\t0`, HTTP `503` fail-closed) | `erpnext_e2e_report.json`, `erpnext_api_evidence.json` |
| Playwright browser E2E (G8) | **PASS** | 2 uploads + preview + 38 lines + edit + approve + export + clean HTTP `503` banner + WebM demo | `e2e_report.json`, `artifacts/demo/` |
