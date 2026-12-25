# Implementation Status — VietPayable AI

Last updated: 2026-12-26  
Release state: **`locked_synthetic_mvp_recovered`** ([`release_lock.json`](../release_lock.json)) — **not** certified for commercial production.  
Verified commit (`QA` + `Unified E2E`): **`4dd95c0beb3640f614a2ac12cf6ed8d31facc02b`**.  
Execution mode: All compute workloads execute on Kaggle via [`kaggle/runner.py`](../kaggle/runner.py).

## Gate & Recovery Matrix

| Gate / Phase | Scope | Status | Verified Evidence |
|---|---|---|---|
| **G0** | Infrastructure feasibility (CPU/2×T4, PG16, worker, Playwright, ERPNext, Docker, handoff) | **PASS** (external blockers) | `infra-smoke-cpu` v3 (`64/64` SHA-256), `infra-smoke-t4` v3 (`2× Tesla T4`, FP16+SDPA, QLoRA resume `diff=0.0`), native ERPNext v15. Docker daemon & live ingress: `BLOCKED`. |
| **G1** | Synthetic data engine (`2,000 / 100 / 200`, `36` layouts, `1,000` txns, multi-page ≥ 2p) | **PASS** (caveat noted) | `data-build` v5 (`571.77s`, `4` Chromium workers): `2,300` originals, `2,651` pages, `0` leaks, `0` validator errors, `952.64 MB`. Caveat: `@page` margin offset in `annotations.json` documented below. |
| **G2** | Four-model screening, E1/E2 ablations, oracle diagnostics, winner lock | **PASS** | 4/4 candidates evaluated on HTML v5. Locked winner: `Qwen/Qwen3-VL-4B-Instruct` (`ebb281ec70b0...`). Oracles: XML `1.0000`, Digital PDF IR `1.0000` EM / `0.9966–1.0000` Line F1 (`150.5 ms` P50). |
| **G3 + Phase D** | Initial SFT (`1,400/2,000`) + Warm-start recovery (`324` unseen docs, `~565` unclipped examples) | **PASS** (promoted) | Recovered adapter `jyang10/vietpayable-g3-recovered` (`ac21da2ee14fc39962812e19215a669a224b1979b0ecdb82451f8bfc9133f537`, loss `0.0143 → 0.0004`, trainer state `d71a9fec1afc...`). |
| **Phase A–C** | Root-cause audit, multi-page band ablation, deskew-only & `1.57M` px photo ablation | **PASS** | `pipeline-audit` v1–v2 (found `>2,048` tok truncation, CLAHE bug, `@page` offset); `recovery-ablation` v1 + `mp-verify` v1 (`EXTRACTION_PROMPT` + 2-band `0.08` → MP Line F1 `0.9974`; `1.57M` px + `INTER_CUBIC` deskew → 5/5 worst photos `1.0000`). |
| **G4 + Phase E** | Full `dev 100` & unseen `frozen test 200` (`VLM-only` & `Hybrid`), calibration, abstention | **PASS** (synthetic) | `full-eval` v2 + `full-eval-b` v2 (`4× T4` shards, `f0942110c036...`): `VLM-only` EM **`0.9992`**, Doc EM **`0.9950`**, Field F1 **`0.9992`**, Line F1 **`0.9831`**, MP EM **`1.0000`** / LF1 **`0.9764`**, Schema **`1.0000`**, EvMatch **`0.9992`**, unsupported auto-ready **`0`**. `Hybrid`: EM/DocEM **`1.0000`**, LF1 **`0.9920`**, `122/200` auto-ready (`0` FA, Brier `0.0007`, ECE `0.022`). |
| **G5** | Entity resolution, 3-way match, concurrency, QA | **PASS** | `business-test` v23 (`4dd95c0`, `531ea60b34b8...`): `ruff` PASS, `mypy` `62` files PASS, `pytest` `48 passed, 2 skipped` (`8.16s`) + `2/2` live PG16 (`unified-e2e` v2) = **`50/50` PASS**. |
| **G6 + Phase F** | Runtime profiling, VRAM, parity, latency by channel & complexity | **PASS** | Merged `fp16_native_sdpa` (`9.42 GB` peak VRAM on T4, `n=200` cohort): `49.9s` P50 / `424.0s` P95 (`scan 34.9s`, `photo 36.6s`, `digital 59.5s`, `lines_21+ 419.6s`). Single-doc microbenchmark: `6.18s` load (`9.5×`), parity `85132deacc6e`. |
| **G7a + Phase G** | Unified full-stack T4 E2E (PG16 + FastAPI + `Qwen3-VL-4B` + React + ERPNext v15 + Playwright) | **PASS** | `unified-e2e` v2 (`616.34s`, `113d1d0a37f2...`): 3 uploads (MP PDF `Page 1/2 -> 2/2`, `5` SVG boxes; real VLM phone photo `0002005`; PO XML → real Draft **`ACC-PINV-2026-00001`** `docstatus=0`, idempotent `1\t0`), `401/403/409`, JSON/XLSX export, WebM `page@857f2f2efb78d00406cfa6655a6805f3.webm`. |
| **G7b** | Deferred screens & batch UX | DEFERRED | Outside MVP scope. |
| **G8 + Phase H/I** | Repo hygiene, separate policy hashes, `requirements.lock`, `release_lock.json` v2 | **PASS** (Docker/ingress outside) | `LONG_FILES: []`, `BAD_NAMES: []`, `BANNED_IMPORTS: []`, distinct `calibration_policy.yaml` vs `matching_policy.yaml` hashes, pinned `requirements.lock`, all manifests SHA-256 verified. |
| **G9** | Real Vietnamese VAT pilot (`300–500` frozen originals) | **BLOCKED** | Zero authorized real VAT originals available. |

## GPU Budget Reconciliation

Recorded in [`GPU_BUDGET_LEDGER.json`](../GPU_BUDGET_LEDGER.json) on pinned single account `jy***10` (no account rotation):

- **Aggregate cap:** `24.00h` (weekly quota `30.00h`).
- **Ledgered total:** **`21.2096h`** (`2.79h` under cap).
- **Live Kaggle quota snapshot (`2026-12-25T20:18Z`):** **`21.30h` used / `8.70h` remaining** (difference `0.09h` = `< 0.5%`, overhead/startup rounding).

## Locked Artifact Checksums

| Artifact | SHA-256 |
|---|---|
| Dataset manifest (`data-build` v5) | `c428568dbd0f358c27c47ef3243a1931ee021da82680ca3e289287ceb8e4b84e` |
| Dataset archive (`data-build` v5) | `21f18686e9971071493295f98224a95b346bcf341a38b0312bbbeb36b7d3948a` |
| Promoted G3 recovered adapter (`adapter_model.safetensors`) | `ac21da2ee14fc39962812e19215a669a224b1979b0ecdb82451f8bfc9133f537` |
| Promoted adapter optimizer state (`recovered/trainer_state.pt`) | `d71a9fec1afce7878b7d31f0bf483991e1ca0b8b8a173068cbbdfb7616c530bd` |
| Frozen test `n=200` report (`full_eval_test_merged.json`) | `f0942110c036885c18f705749ef1145668a92e0bdea8fac04776c4d36ea03023` |
| Dev `n=100` report (`full_eval_dev_merged.json`) | `19fe75c1096ab89e6703c52ea7a293eb08749a81fa0f804ba55848cd4ab1d78e` |
| Calibration policy (`configs/calibration_policy.yaml`) | `1aaf4c3e293a4d28baf50116889d62f4e6f3f16aff106f27d9d1e19d5ccd7fce` |
| Matching policy (`configs/matching_policy.yaml`) | `c4d9bed1ced286a20ccd20cfc18051bd0e983b6aac02c66f554c350e4be36ed9` |
| Dependency lock (`requirements.lock`) | `1d60c5d0f5406d64e4be9aef42d0b6aea5dd93a17914283da8f2919077da716c` |
| Business QA v23 report (`business_test_report.json`) | `531ea60b34b81f5d12f161c99d41976350840bcfb33cbd56e9a077f8700a3233` |
| Unified E2E v2 report (`unified_e2e_report.json`) | `113d1d0a37f25b17f385e8957011c68a71f458b13ee787f4426c1b0d17103458` |
| Unified E2E demo video (`page@857f2f2efb78d00406cfa6655a6805f3.webm`) | `2938c175510ac6ad78bc2017aedb9e249291508682ef1cf7b6acbc691e0f8ff6` |

## Open Blockers & Caveats

1. **Real VAT data (G9):** Zero authorized real Vietnamese VAT originals secured; commercial generalization claims remain blocked.
2. **Legal sign-off (§3.7):** NĐ 254/2026, TT 91/2026, QĐ 1233/QĐ-CT (XML v2.1.1), VAT 8% expiry (`2026-12-31`), and PDPL 91/2025/QH15 remain `pending_legal_review`.
3. **Docker daemon (G8):** Absent inside Kaggle kernels; packaging lives in `infra/`.
4. **Interactive ingress (G8):** Unavailable in batch Kaggle kernels; recorded Playwright WebM demo (`artifacts/demo/page@857f2f2efb78d00406cfa6655a6805f3.webm`) provided.
5. **Statistical error bound `<= 0.5%`:** Hybrid auto-ready (`122/200`, `0` false accepts) still requires `598+` independent error-free real invoices at 95% confidence.
6. **Dataset v5 `@page` margin caveat:** `html_renderer.py` ignored CSS `@page` margins when assigning row page numbers inside `annotations.json` (3–4 seam rows mis-paged to page 1). Frozen dataset v5 was left untouched; inference switches `segment_prompt` to `EXTRACTION_PROMPT` with 2-band overlap (`0.08`) and `ROW_ID_GAP` detection.
