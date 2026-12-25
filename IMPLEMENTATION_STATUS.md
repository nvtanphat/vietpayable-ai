# Implementation Status — VietPayable AI (v1.9 FINAL)

Last updated: 2026-12-25
Execution mode: Kaggle CLI for all data generation, validation, training, benchmarks, services, tests, and demo. Local machine is code editor, Git controller, and artifact viewer only.

## Gate Matrix

| Gate | Scope | Status | Evidence / Notes |
|---|---|---|---|
| G0 | Infrastructure feasibility (CPU/T4, PG, worker, Playwright, ERPNext, Docker, artifact handoff) | **PASS** (external blockers noted) | `infra-smoke-cpu` v3: handoff `64/64` SHA-256 PASS, PG 16.16 PASS, FastAPI HTTP 200 PASS, Node `v22.23.4`, Playwright Chromium PASS. `infra-smoke-t4` v3: `2× Tesla T4 SM 7.5`, FP16+SDPA PASS, NF4/FP32-master QLoRA+resume PASS (`diff=0.0`). Native ERPNext v15 **PASS** on Kaggle CPU (`erpnext-e2e` v5). Docker daemon & live ingress remain `BLOCKED`. |
| G1 | Data engine (2,000 train / 100 dev / 200 test, 36 layouts, 1,000 txns, multi-page ≥2p, independent validator, SHA-256) | **PASS** | `data-build` v5 (`G1-DATA-BUILD-HTML`, `4` Chromium workers, `571.77s`, `4.02 docs/s`): `2,300` originals, **`2,651` pages**, `36` layout families, `0` leaks, **`0` validator errors**, `952.64 MB`, `manifest_sha256: c428568dbd0f...`, `archive_sha256: 21f18686e997...`. |
| G2 | Four-model screening, E1/E2, oracle diagnostics, winner lock | **PASS** | **All 4/4 candidates verified on HTML v5!** Locked winner: **`Qwen3-VL-4B-Instruct`** (`ebb281ec70b0...`, EM `0.5125`, Field F1 `0.5616`, Line F1 `0.2260`, P50 `57.0s`, VRAM `3.45 GB`, train smoke OK) over `Qwen3-VL-2B` (`0.2708`), `PP-OCRv5` (`0.1667*` CPU `127.5s`), and `PaddleOCR-VL-1.8` (`0.4333**`, **`557.1s/page`**!). E1/E2 completed (`bench-experiments` v1, `1.2766h`): **rejected E1 & E2; locked Original RGB + Global View**. |
| G3 | Smoke 32, pilot 500, main up to 2,000, E3, release manifest | **IN_PROGRESS** | `model-train` v1 running on T4 #1 (`Qwen3-VL-4B-Instruct`, `smoke 32 → pilot 500 → main ≤2000`, vision frozen, `pages[:2]`, `use_cache=True` before `E3_after`, `deadline 3.0h`). |
| G4 | Grounding, independent alignment, calibration, risk-coverage | **PASS** (synthetic dev; statistical limit noted) | HTML v5 `dev_calibration` (`n=20` digital): Brier `0.000121`, ECE `0.011`, `0/20` false accepts, 95% exact Clopper-Pearson upper bound **`0.139108`** (insufficient to certify `<=0.5%`; `598+` independent docs required). Cross-page merge module (`multipage_merge.py`) **`3/3` PASS**. |
| G5 | Entity resolution, 3-way matching, concurrency, critical scenarios | **PASS** | `business-test` v9 (`ruff` PASS, `mypy` `54` files PASS, `pytest` `42 passed`) + live PG16 integration in `fullstack-e2e` v5 (`2/2`) = **`44/44` PASS** (`business-test` v10 + `fullstack-e2e` v6 re-running on `e68a703` with RBAC `403`, token `401`, ERP `502` wrap, `draft_created` edit lock). |
| G6 | Runtime profiling, parity, cold start, Q optimization | **PASS** (base `Q`; re-run post-G3 adapter) | `demo-release` v1 (`SHA256_OK=True`, `0.1254h` GPU): Digital PDF IR `cold 149.8ms`, `P50 150.9ms`, `P95 157.5ms`. `Qwen3-VL-4B`: `nf4_4bit_sdpa` (load `65.0s`, P50/P95 `40.2s/40.2s`, VRAM `3.41GB`) vs **`fp16_native_sdpa`** (load **`6.9s` = `9.5×` faster**, P50/P95 **`38.1s/38.1s`**, VRAM `9.42GB`, identical parity `85132deacc6e`). |
| G7a | FastAPI, PostgreSQL, durable worker, 2-screen React UI, **real ERPNext draft**, export | **PASS** (UI+PG & live ERPNext verified separately on Kaggle CPU) | `fullstack-e2e` v5 (`PASS`, PG16 + React PNG preview + 38 line items + Playwright video) **AND** `erpnext-e2e` v5 (**`PASS`**, `613.86s`, native ERPNext v15 + MariaDB 10.11 + Redis + real PO `PUR-ORD-2026-00001` + PR `MAT-PRE-2026-00001` + Draft Purchase Invoice **`ACC-PINV-2026-00001`** with `docstatus=0`, idempotency `already_existed=true`, MariaDB `1\t0`, HTTP `503` fail-closed). SHA-256 verified. |
| G7b | Deferred screens / batch UX | DEFERRED | Outside 7-day scope per architecture §8. |
| G8 | Full-stack Kaggle E2E, Playwright video demo, Docker check, release lock | **IN_PROGRESS** | `fullstack-e2e` v5 PASS (`page@295b1f736c3c2a6b55ed14f3f7f08bef.webm`); final release E2E waits for G3 checkpoint + final repo cleanup. Docker runtime remains `BLOCKED`. |
| G9 | Real Vietnamese VAT pilot (300–500 frozen real originals) | **BLOCKED** | Zero verified authorized real VAT originals available. |

## Known Blockers & Dependencies

- **Real VAT data (G1/G9):** Zero authorized real Vietnamese VAT originals secured; real-world performance claims remain `BLOCKED`.
- **Legal verification (§3.7):** NĐ 254/2026, TT 91/2026, QĐ 1233/QĐ-CT (XML v2.1.1), VAT 8% expiry (2026-12-31), and PDPL 91/2025/QH15 remain `pending_legal_review`.
- **Docker runtime (G8):** `docker` binary missing inside Kaggle kernel (`BLOCKED`).
- **Interactive live ingress (G8):** Kaggle CLI runs batch kernels without permanent authenticated ingress; recorded Playwright WebM demo is mandatory.
- **Statistical false-accept bound `<= 0.5%`:** Synthetic dev digital calibration (`n=20`) yields 95% exact Clopper-Pearson upper bound `0.139108`; `598+` independent error-free docs are required to certify `<=0.5%`.
- **Multi-page VLM JSON truncation (diagnosed G2):** 38-line `multipage_invoices` exceed `2,048` output tokens in single-pass JSON (`0.0000` at both `1024` & `2048` tokens). Cross-page merge (`src/document_ai/multipage_merge.py`, `3/3` tests PASS) is implemented for page-by-page extraction.
- **Kaggle account pin:** Single pinned account `jy***10` (`30.00h` weekly quota, `9.68h` live used / `6.8231h` ledgered excluding running `model-train` v1, cap `24.00h`; no rotation).
