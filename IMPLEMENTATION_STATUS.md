# Implementation Status — VietPayable AI (v1.9 FINAL)

Last updated: 2026-12-25
Execution mode: Kaggle CLI for all data generation, validation, training, benchmarks, services, tests, and demo. Local machine is code editor, Git controller, and artifact viewer only.

## Gate Matrix

| Gate | Scope | Status | Evidence / Notes |
|---|---|---|---|
| G0 | Infrastructure feasibility (CPU/T4, PG, worker, Playwright, ERPNext, Docker, artifact handoff) | **PASS** (external blockers noted) | `infra-smoke-cpu` v3: handoff `64/64` SHA-256 PASS, PG 16.16 PASS, FastAPI HTTP 200 PASS, Node `v22.23.4`, Playwright Chromium PASS. `infra-smoke-t4` v3: `2× Tesla T4 SM 7.5`, FP16+SDPA PASS, NF4/FP32-master QLoRA+resume PASS (`diff=0.0`). Native ERPNext v15 **PASS** on Kaggle CPU (`erpnext-e2e` v5). Docker daemon & live ingress remain `BLOCKED`. |
| G1 | Data engine (2,000 train / 100 dev / 200 test, 36 layouts, 1,000 txns, multi-page ≥2p, independent validator, SHA-256) | **PASS** | `data-build` v5 (`G1-DATA-BUILD-HTML`, `4` Chromium workers, `571.77s`, `4.02 docs/s`): `2,300` originals, **`2,651` pages**, `36` layout families, `0` leaks, **`0` validator errors**, `952.64 MB`, `manifest_sha256: c428568dbd0f...`, `archive_sha256: 21f18686e997...`. |
| G2 | Four-model screening, E1/E2, oracle diagnostics, winner lock | **IN_PROGRESS** | Same 40-doc stratified HTML v5 cohort: **`Qwen3-VL-4B-Instruct` leads** (EM `0.5125`, Field F1 `0.5616`, Line F1 `0.2260`, EvMatch `0.9242`, VRAM `3.45 GB`, train smoke `ok=true`) over `Qwen3-VL-2B` (EM `0.2708`, Line F1 `0.0241`). `bench-paddle` v4 (pinned `PP-OCRv5` + `PaddleOCR-VL-1.8`) and `bench-experiments` v1 (`E1`/`E2` on `4B`, `max_new_tokens=2048`) running on 2× T4. |
| G3 | Smoke 32, pilot 500, main up to 2,000, E3, release manifest | PENDING | Script ready (`kaggle/jobs/model-train/run.py`, default `qwen3_vl_4b`, `max_new_tokens=2048`); waits for G2 `bench-paddle` + `E1`/`E2`. |
| G4 | Grounding, independent alignment, calibration, risk-coverage | PENDING | HTML v5 `bench-oracles` v2 measured `n=20` digital (`0/20` false accepts, 95% Clopper-Pearson upper bound `0.139108` — insufficient to certify `<=0.5%`). |
| G5 | Entity resolution, 3-way matching, concurrency, critical scenarios | **PASS** | `business-test` v6 (`ruff`/`mypy`/`pytest` `34 passed`) + live PG16 integration in `fullstack-e2e` v5 (`2/2` durable outbox/dead-letter & concurrent PO reservation) = **`36/36` PASS** (`41` collected). |
| G6 | Runtime profiling, parity, cold start, Q optimization | PENDING | Digital PDF IR v5 measured (`cold 207.2 ms`, `P50 208.5 ms`, `P95 318.8 ms`). VLM profiling waits for G3. |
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
- **Multi-page VLM JSON truncation (diagnosed G2):** Both `Qwen3-VL-2B` & `4B` scored `0.0000` on `multipage_invoices` (`7/40` docs, `38` line items) with `max_new_tokens=1024`; bumped to `2048` in `qwen_screen.py` and `model-train/run.py`.
- **Kaggle account pin:** Single pinned account `jy***10` (`30.00h` weekly quota, `2.88h` live used / `2.8549h` ledgered, cap `24.00h`; no rotation).
