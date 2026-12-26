# Implementation Status — VietPayable AI

Updated after completing **Phases 0–9** of the Final Production Completion & Quality Hardening cycle (leakage-free same-cohort `test 200` + live photo-to-ERPNext E2E + production AP UI).

## 1. Gate & Hardening Matrix

| Phase / Gate | Status | Key Verified Evidence |
|---|---|---|
| **G0** Infrastructure Feasibility | **PASS** | Kaggle T4/CPU/PG16/ERPNext v15 native feasibility verified |
| **G1 / Phase 8** Data Engine & Full Audit | **PASS** | `data-audit` v1 (`61be42be...`): `2,300` docs / `36` layouts, `0` dups/tx/held-out leaks; `351` `@page` offsets disclosed in `correction_manifest.json` (`e405abe3...`); sentinel `"9999999999"` noted |
| **G2** Model Benchmark | **PASS** | 4-candidate screening completed; `Qwen/Qwen3-VL-4B-Instruct` selected |
| **G3** Fine-tuning | **PASS** | Recovered LoRA adapter `ac21da2ee14f...` (`jyang10/vietpayable-g3-recovered`) |
| **Phase 1** Leakage-Free Evaluation (`n=200`) | **PASS** | `pretrained` (`9425f910...`) vs `finetuned` + `hybrid` (`1b8dad52...`), independent Tesseract/PDF/XML evidence, 3-layer full schema, XML `test 200` separated (`1.0000`) |
| **G4 / Phase 2** Reliability & Auto-Ready | **PASS** | Heuristic score + fail-closed veto policy; `hybrid` `122/200` auto-ready (`0` FA, 95% UB `2.43%`); `scan+photo` `0/66` auto-ready |
| **G5 / Phase 7** QA & Security | **PASS** | Kaggle `business-test` v29 (`20cf2d63...`, `53 passed, 2 skipped`); local HEAD `b6e4ffb` `ruff` PASS, `mypy` `73` files PASS, `pytest` `57 passed, 2 skipped [PG live]` |
| **G6 / Phase 3** Runtime Profiling | **PASS** | `runtime-profile` v2 (`796edfa8...`): Digital PDF IR `~0.49s` (`~900×` faster than VLM MP); decode-bound `~93 ms/tok`; batched 3-view `2048` truncated (`0.7676` LF1) → rejected |
| **G7a / Phase 4** Live Photo-to-ERPNext E2E | **PASS** | `unified-e2e` v3 (`ce40be55...`): photo `DEV-02005` → VLM → Tesseract OCR (`8` boxes) → `PO-00876` match → Approve → `ACC-PINV-2026-00001` (`docstatus=0`, MariaDB `1\t0`, idempotent `true`) |
| **G7b** Additional Channels | **DEFERRED** | Deferred outside current scope |
| **Phase 5** AP Product UI | **PASS (local build/layout)** | Neutral white/slate/navy fixed `100vh` shell (`caf6444`), 5 live PG views, inline line-item editor, PO rematch, multi-upload, batch Excel export, sort/pagination (`tsc` + `vite build` + local `1280×800` browser check) |
| **G8 / Phase 6 / Phase 9** Release & Repro | **PASS (synthetic)** | `requirements.lock` (`80` pkgs, `729df216...`), `apps/web/package-lock.json` (`5d91df0d...`), `release_lock.json` v3, `FINAL_BENCHMARK_REPORT.md`, `PRODUCTION_READINESS_REPORT.md` |
| **G9** Real-world VAT Pilot | **BLOCKED** | Zero authorized real Vietnamese VAT originals secured |
| **Docker Daemon Runtime** | **BLOCKED** | No Docker daemon inside Kaggle kernels |
| **Legal Review (§3.7)** | **BLOCKED** | Decrees/VAT 8% expiry (`2026-12-31`)/PDPL `pending_legal_review` |

## 2. GPU Quota & Ledger Reconciliation (`jy***10`)

- **Prior week (`2026-12-25`, `27` logged runs):** `21.2096h` (recorded in `GPU_BUDGET_LEDGER.json`).
- **Refreshed weekly quota (`2026-12-26+`, `30.00h` pool, reset `2027-01-02T00:00:00Z`):**
  - Live Kaggle quota reported used: **`7.81h / 30.00h`** (**`22.19h` remaining**).
  - Hardening cycle runs logged this week: `unified-e2e` v3 (`0.2565h`), `full-eval` v3 (`1.7702h`), `full-eval-b` v3 (`1.6370h`), `pretrained-eval-a` v1 (`1.3231h`), `pretrained-eval-b` v1 (`1.2150h`) = **`6.2018h`** (remaining `~1.61h` reflects earlier same-day `runtime-profile` v2 + `unified-e2e` runs executed prior to `02:16Z`).
- **Policy:** `enforce_hard_cap: false` (tracking only; single pinned account `jy***10`, zero account rotation).

## 3. Verified Artifacts (`artifacts/manifests/` & `artifacts/test_reports/`)

- `eval_pretrained_test_merged.json` (`9425f910d3084b2ab663059c2e2c20ddf787f58280960b38c13ae6055b3e141e`)
- `eval_finetuned_test_merged.json` (`1b8dad52403ad528fbde34b9af1542095914e6d0a9782244491712e932702b61`)
- `runtime_profile_phase3.json` (`796edfa8c96c2e8cd42eeda05de755d1a3c2495f68893f5de0f5439531821134`)
- `data_audit_report.json` (`61be42beaf3afa01f549930d78ecc5862b10520d1dbdbfac48a23a8163031d0b`)
- `correction_manifest.json` (`e405abe3823281b4708d27a63ce3ac471250f65a75cd988349a93514e536e5e5`)
- `business_test_report.json` (`20cf2d63953388a50d43c036c122e3ab96d4e8691a44c0b7c1c25010bb50b12f`)
- `unified_e2e_report.json` (`ce40be552d789713696bc3d714202274922785208511e776b653da88953f2523`)
- `artifacts/demo/page@261446b37de372bbf51556c4db8c768f.webm` (`0542317b1cccf05bbb27a457551abf66f9ac34a5027cedc51234cc41a92a92b6`)
