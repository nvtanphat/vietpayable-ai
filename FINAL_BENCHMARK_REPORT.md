# Final Benchmark Report — VietPayable AI

All evaluations below were executed on **Kaggle Tesla T4 / 2×T4** via Kaggle CLI on the **exact same unseen frozen synthetic test cohort (`n=200`)** under identical preprocessing, prompt (`EXTRACTION_PROMPT`, SHA-256 `2c7ae35c69c4f607...`), decoding, independent evidence verification (no `annotations.json` access), and metric implementation (commit `336ccd3`, leakage-free Phase 1 pipeline).

> **Scope disclaimer:** Results measure synthetic HTML/CSS/SVG Vietnamese VAT invoices (`data-build` v5, `2,651` pages, `36` layout families, `100` representative + `100` held-out layouts). They do **not** measure real-world VAT generalization (G9 remains `BLOCKED` pending authorized real documents).

## 1. Fair Same-Cohort Comparison (`n=200` Frozen Synthetic Test)

| Metric | Pretrained `Qwen3-VL-4B` | Fine-tuned `Qwen3-VL-4B` (VLM-only) | Hybrid (`PDF IR` + Fine-tuned VLM) | Fine-tuned vs Pretrained Delta | XML Deterministic (Separate, `n=200`) |
|---|---:|---:|---:|---:|---:|
| **Critical EM (`6` fields, macro)** | `78.67%` | **`99.92%`** | **`100.00%`** | **`+21.25 pp`** | `100.00%` |
| **All-Critical Doc EM (`6` fields)** | `53.00%` `[46.09%, 59.80%]` | **`99.50%`** `[97.22%, 99.91%]` | **`100.00%`** `[98.12%, 100.00%]` | **`+46.50 pp`** | `100.00%` |
| **Extracted Header F1 (`10` fields)** | `72.79%` | **`99.65%`** | **`99.95%`** | **`+26.86 pp`** | `100.00%` |
| **Full Canonical Header (`13` fields, P / R / F1)** | `72.79 / 55.94 / 63.26%` | `99.65 / 76.58 / 86.61%` | `99.95 / 76.81 / 86.87%` | `+23.35 pp F1` | `100.00 / 100.00 / 100.00%` |
| **Full-Schema Doc EM (`10` hdr + `7` line cols)** | `2.50%` (`5/200`) | **`92.00%`** (`184/200`) | **`94.50%`** (`189/200`) | **`+89.50 pp`** | `100.00%` |
| **Line-Item F1 (`7` extracted cols)** | `16.42%` | **`98.21%`** | **`99.45%`** | **`+81.79 pp`** | `100.00%` |
| **Legacy 3-col Line-Item F1** (`sku, qty, amt`) | `53.33%` | `98.31%` | `99.45%` | `+44.98 pp` | `100.00%` |
| **Complete Row Accuracy (`7` cols)** | `14.19%` | **`98.19%`** | **`99.45%`** | **`+84.00 pp`** | `100.00%` |
| **Line-Item Row Errors (`miss / extra / dup`)** | `541 / 0 / 498` | `2 / 1 / 22` | `0 / 0 / 0` | — | `0 / 0 / 0` |
| **Numeric Accuracy** | `59.51%` | **`99.50%`** | **`99.86%`** | **`+39.99 pp`** | `100.00%` |
| **Schema Validity** | `100.00%` | `100.00%` | `100.00%` | `0.00 pp` | `100.00%` |
| **Financial Consistency (`|sub+tax−tot| ≤ 1`)** | `81.50%` | `95.00%` (`190/200`)* | `95.00%` (`190/200`)* | `+13.50 pp` | — |
| **Independent Evidence Match (`1,200` crit)** | `86.17%` | **`94.08%`** (`1,129/1,200`) | **`94.17%`** (`1,130/1,200`) | **`+7.91 pp`** | `100.00%` (`1,200/1,200` XPath) |
| **Unsupported / Hallucination Rate (`10` hdr)** | `12.70%` (`166` crit) | `6.38%` (`71` crit) | `6.07%` (`70` crit) | `−6.32 pp` | `0.00%` (`0`) |
| **Auto-Ready (`auto_ready`, `FA`)** | `0/200` | `0/200` (human-review policy) | `122/200` (`61%`), `0` FA (`95% UB: 2.43%`) | — | — |

*\*All `10/200` non-matching totals (`95.00%`) are the intentionally injected `+1,000 VND` `arithmetic_mismatch` test invoices (`TEST-02160`, `TEST-02246`, `TEST-02141`, `TEST-02205`, `TEST-02291`, `TEST-02124`, `TEST-02220`, `TEST-02153`, `TEST-02274`, `TEST-02223`); the fine-tuned VLM extracted the printed wrong digit faithfully instead of fabricating `subtotal + tax`.*

**Why full-canonical recall is `76.6–76.8%`:** Three canonical header fields (`invoice_form`, `currency`, `buyer_name`) and three line-item detail columns (`discount_rate`, `discount_amount`, `vat_amount`) are omitted from `EXTRACTION_PROMPT` on the VLM/PDF-extractor route, so `line_item_full_canonical_detail` scores `0.00%` exact 10-col row match (reported transparently instead of hiding missing schema fields). Only the XML deterministic route extracts all 13 canonical header + 10 line-item fields (`1.0000`).

## 2. Per-Channel, Per-Stratum, Complexity & Held-Out Breakdown (`n=200`)

| Slice | `n` | Pretrained Crit EM / LF1 | Fine-tuned VLM Crit EM / LF1 / Full-Doc EM / EvMatch | Hybrid Crit EM / LF1 / Full-Doc EM / EvMatch |
|---|---:|---:|---:|---:|
| **Channel: `digital`** | `134` | `76.62% / 13.74%` | `99.88% / 98.11% / 89.55% / 99.88%` | `100.00% / 99.49% / 93.28% / 100.00%` |
| **Channel: `photo`** | `33` | `82.32% / 39.81%` | `100.00% / 98.15% / 93.94% / 83.33%` | `100.00% / 98.15% / 93.94% / 83.33%` |
| **Channel: `scan`** | `33` | `83.33% / 31.07%` | `100.00% / 100.00% / 100.00% / 81.31%` | `100.00% / 100.00% / 100.00% / 81.31%` |
| `standard_electronic` | `33` | `78.79% / 32.00%` | `99.49% / 100.00% / 93.94% / 99.49%` | `100.00% / 96.80% / 87.88% / 100.00%` |
| `complex_tables` | `34` | `73.04% / 16.81%` | `100.00% / 100.00% / 94.12% / 100.00%` | `100.00% / 100.00% / 100.00% / 100.00%` |
| `multipage_invoices` | `34` | `75.98% / 7.83%` | `100.00% / 97.48% / 76.47% / 100.00%` | `100.00% / 99.77% / 91.18% / 100.00%` |
| `hard_cases_exceptions` | `33` | `78.79% / 38.52%` | `100.00% / 99.18% / 93.94% / 100.00%` | `100.00% / 98.36% / 93.94% / 100.00%` |
| `low_quality_scans` | `33` | `83.33% / 31.07%` | `100.00% / 100.00% / 100.00% / 81.31%` | `100.00% / 100.00% / 100.00% / 81.31%` |
| `phone_photos` | `33` | `82.32% / 39.81%` | `100.00% / 98.15% / 93.94% / 83.33%` | `100.00% / 98.15% / 93.94% / 83.33%` |
| `lines_1_6` | `132` | `80.81% / 35.37%` | `99.87% / 99.34% / 95.45%` | `100.00% / 98.25% / 93.94%` |
| `lines_7_20` | `34` | `73.04% / 16.81%` | `100.00% / 100.00% / 94.12%` | `100.00% / 100.00% / 100.00%` |
| `lines_21_plus` | `34` | `75.98% / 7.83%` | `100.00% / 97.48% / 76.47%` | `100.00% / 99.77% / 91.18%` |
| Cohort: `representative` | `100` | `79.33% / 12.76%` | `100.00% / 97.79% / 90.00% / 93.83%` | `100.00% / 99.67% / 95.00% / 93.83%` |
| Cohort: `heldout_layout` | `100` | `78.00% / 26.11%` | `99.83% / 99.58% / 94.00% / 94.33%` | `100.00% / 98.73% / 94.00% / 94.50%` |

## 3. Root-Cause Findings Surfaced by Leakage-Free Evaluation

1. **Line-item cell accuracies (`7` extracted cols):** Fine-tuned VLM achieved `sku 99.90%`, `description 99.80%`, `uom 99.90%`, `unit_price 99.90%`, `line_amount 99.75%`, `vat_rate 99.90%`, `quantity 98.44%`. Almost all VLM row errors (`29` rows on `TEST-02150` and `TEST-02180`, multi-page `digital`) came from copying `discount_amount` into `quantity`.
2. **Digital PDF `1,000×` quantity bug (fixed post-eval in `b6e4ffb`):** On `9` digital PDFs (`TEST-02157`, `TEST-02277`, `TEST-02180`, `TEST-02228`, `TEST-02211`, `TEST-02128`, `TEST-02162`, `TEST-02278`, `TEST-02127`), `pdf_extractor.py` parsed 3-decimal English quantities (`2.500`, `50.000`, `6.250`, `12.500`) as Vietnamese integers (`2500`, `50000`, `6250`, `12500`). Fixed via row-arithmetic disambiguation (`_disambiguate_quantity()` checking `en` vs `vi` against `unit_price`, `discount_amount`, and `line_amount`) with unit regression tests in [`tests/document_ai/test_pdf_quantity_parse.py`](tests/document_ai/test_pdf_quantity_parse.py). Frozen eval numbers above remain unchanged at commit `336ccd3`.
3. **Independent OCR evidence misses on `scan` / `photo` (`81.31%` / `83.33%`):** Even though fine-tuned VLM reached `100.00%` critical EM on both `scan` and `photo`, independent **Tesseract `vie+eng` OCR** missed or misread tilted/degraded tokens — predominantly `invoice_number` (`21` photo / `12` scan), `invoice_series` (`16` photo / `12` scan), `po_reference` (`5` photo / `9` scan), and `subtotal_amount` (`8` photo / `7` scan). Under our fail-closed policy, these fields are truthfully marked `unverified` (`auto_ready = 0/66` on `scan+photo`), never silently stamped valid.

## 4. Risk-Coverage & Heuristic Reliability (`reliability_kind = "heuristic"`)

- **Hybrid (`n=200`):** `122/200` auto-ready (`61.0%`), `78/200` human review (`39.0%`), **`0` false accepts**, exact one-sided 95% Clopper-Pearson upper bound **`2.43%`** (`0.024256`; does **not** prove `<= 0.5%`, which requires `598+` independent error-free real invoices).
- **VLM-only scan+photo (`n=66`):** `0/66` auto-ready (`100%` human review). Heuristic score reference Brier `0.4116`, ECE `0.4602` (not temperature-calibrated probabilities; `calibrated_prob_correct = null`).
- **Risk-coverage curve (Hybrid, `n=200`):** `@0.50: cov 100%, sel_acc 76.0%`; `@0.80: cov 87.5%, sel_acc 84.0%`; `@0.90: cov 78.0%, sel_acc 94.23%`; `@0.95: cov 64.5%, sel_acc 97.67%` (VLM-only `@0.95: cov 66.5%, sel_acc 96.99%, far 3.01%`).

## 5. Runtime Profiling & Latency Optimization (Tesla T4, `fp16_native_sdpa`)

- **Model load & VRAM (`runtime-profile` v2, `SHA 796edfa8...`):** Load `58.74s`, peak VRAM `9.89 GB` (`9.42 GB` in shard runs).
- **Deterministic-first Digital PDF IR vs VLM multi-page:** `467–532 ms` (`~0.49s`) vs `439–448s` VLM sequential (**`~900×` speedup**).
- **Single-page photo breakdown:** `DEV-02005` (`2` lines): OCR `2.24s`, VLM `31.67s` (`1,585` in / `338` out tok); `DEV-02011` (`5` lines): OCR `2.42s`, VLM `56.89s` (`1,585` in / `609` out tok) → **`~93 ms / output token`** (`>93%` of latency is autoregressive decode, not preprocessing/OCR).
- **Full `n=200` VLM stage latencies (`P50 / P95`):** `load 36.1 / 62.4 ms`, `preprocess 0.0 / 157.8 ms`, `ocr 356.2 / 36,191.1 ms`, `evidence 13.2 / 49.2 ms`, **`vlm 49,451.7 / 422,336.5 ms`** (`scan 34.8 / 59.7s`, `photo 37.3 / 58.6s`, `digital 59.2 / 434.5s`, `lines_1_6 37.3 / 58.7s`, `lines_7_20 63.2 / 68.3s`, `lines_21+ 417.5 / 679.7s`).
- **Pretrained apparent `P95` (`253.6s` vs `422.3s`):** Shorter solely because pretrained terminated early and dropped **`541` rows** (`lines_21+` LF1 = `7.83%`).
- **Rejected optimization (not promoted):** Batched 3-view decode (`max_new_tokens=2048`) cut multipage latency `442s → 238s` (`1.86×`) / `221s` (`2.00×`), but truncated 1 verbose band (`line_item_f1: 0.9956 → 0.7676`, `schema_validity: 0.0`). Per project policy, it was **not promoted**; `baseline_seq` (`segment_max_tokens=2560`) remains locked.

## 6. Reproducibility Manifests

| Artifact | SHA-256 |
|---|---|
| `artifacts/test_reports/eval_pretrained_test_merged.json` | `9425f910d3084b2ab663059c2e2c20ddf787f58280960b38c13ae6055b3e141e` |
| `artifacts/test_reports/eval_finetuned_test_merged.json` | `1b8dad52403ad528fbde34b9af1542095914e6d0a9782244491712e932702b61` |
| `artifacts/test_reports/runtime_profile_phase3.json` | `796edfa8c96c2e8cd42eeda05de755d1a3c2495f68893f5de0f5439531821134` |
| `artifacts/test_reports/data_audit_report.json` | `61be42beaf3afa01f549930d78ecc5862b10520d1dbdbfac48a23a8163031d0b` |
| `artifacts/test_reports/correction_manifest.json` | `e405abe3823281b4708d27a63ce3ac471250f65a75cd988349a93514e536e5e5` |
| `artifacts/test_reports/unified_e2e_report.json` | `ce40be552d789713696bc3d714202274922785208511e776b653da88953f2523` |
| `artifacts/test_reports/business_test_report.json` | `20cf2d63953388a50d43c036c122e3ab96d4e8691a44c0b7c1c25010bb50b12f` |
