# Implementation Status — VietPayable AI (v1.9 FINAL)

Last updated: 2026-12-25
Execution mode: Kaggle CLI for all data generation, validation, training, benchmarks, services, tests, and demo. Local machine is code editor, Git controller, and artifact viewer only.

## Gate Matrix

| Gate | Scope | Status | Evidence / Notes |
|---|---|---|---|
| G0 | Infrastructure feasibility (CPU/T4, PG, worker, Playwright, ERPNext, Docker, artifact handoff) | **PASS** (external blockers noted) | `infra-smoke-cpu` v3: handoff `64/64` SHA-256 PASS, PG 16.16 PASS, FastAPI loopback HTTP 200 PASS, Node v22.23.4, Playwright Chromium screenshot PASS. `infra-smoke-t4` v3: `2× Tesla T4 SM 7.5` (14.56 GB each), `torch 2.11.0+cu130`, `transformers 5.20.2`, `peft 0.21.2`, `bitsandbytes 0.51.0`, FP16+SDPA PASS, NF4/FP32-master QLoRA+resume PASS (`diff=0.0`, `0.05h` GPU). External blockers: Docker daemon, native ERPNext, live ingress. |
| G1 | Data engine (2,000 train / 100 dev / 200 test, 36 layouts, 1,000 txns, independent validator, SHA-256) | **PASS** (conditional note) | `data-build` v3 on Kaggle CPU (`634.73s`, `3.62 docs/s`): `100` suppliers, `2,000` SKUs, `1,000` txns, `2,300` originals (`2000/100/200`), `36` layout families, `0` supplier/txn/heldout-layout leaks, `0` validator errors. Archive `444.16 MB` (`SHA256_OK=True`, `2665266a143b...`). Note: `total_pages=2300` — `multipage_invoices` rows fit on 1 page; needs `>=36` lines/doc to span 2+ pages before final commercial claim. |
| G2 | Four-model screening, E1/E2, oracle diagnostics, winner lock | IN_PROGRESS | Uploading `vietpayable-synthetic-data`; then pushing `model-benchmark` (T4). |
| G3 | Smoke 32, pilot 500, main up to 2,000, E3, release manifest | PENDING | Script ready (`kaggle/jobs/model-train/run.py`); waits for G2 winner. |
| G4 | Grounding, independent alignment, calibration, risk-coverage | PENDING | Core modules tested in G5; calibration job ready (`kaggle/jobs/demo-release/run.py`). |
| G5 | Entity resolution, 3-way matching, concurrency, critical scenarios | **PASS** | `business-test` v5 (`ruff` PASS, `mypy` PASS 44 files, `pytest` `32/32`) + live PostgreSQL 16 integration inside `fullstack-e2e` v2 (`2/2` durable job outbox/dead-letter & concurrent PO reservation anti-over-allocation) = **`34/34` PASS**. |
| G6 | Runtime profiling, parity, cold start, Q optimization | PENDING | `kaggle/jobs/demo-release/run.py` ready; waits for G3/G4. |
| G7a | FastAPI, PostgreSQL, durable worker, 2-screen React UI, real ERPNext draft, export | IN_PROGRESS | Code implemented; pushing `fullstack-e2e` (CPU) next. Live ERPNext draft creation remains `BLOCKED` without external sandbox credentials (HTTP `503` fail-closed). |
| G7b | Deferred screens / batch UX | DEFERRED | Outside 7-day scope per architecture §8. |
| G8 | Full-stack Kaggle E2E, Playwright video demo, Docker check, release lock | PENDING | Follows `fullstack-e2e` + `demo-release`. Docker runtime remains `BLOCKED` (binary absent on Kaggle). |
| G9 | Real Vietnamese VAT pilot (300–500 frozen real originals) | **BLOCKED** | Zero verified authorized real VAT originals available. |

## Known Blockers & Dependencies

- **Real VAT data (G1/G9):** Zero authorized real Vietnamese VAT originals secured; real-world performance claims remain `BLOCKED`.
- **Legal verification (§3.7):** NĐ 254/2026, TT 91/2026, QĐ 1233/QĐ-CT (XML v2.1.1), VAT 8% expiry (2026-12-31), and PDPL 91/2025/QH15 remain `pending_legal_review`.
- **Multi-page stratum depth (G1 follow-up):** Current 12-row `multipage_invoices` docs fit on 1 A4 page (`total_pages=2300`); should bump row count to span 2+ pages for full multi-page continuation stress testing.
- **Docker runtime (G8):** `docker` binary missing inside Kaggle kernel (`BLOCKED`).
- **Live ERPNext sandbox (G7a/G8):** Native `mariadb`, `redis-server`, `bench` missing on Kaggle; requires approved external ERPNext sandbox URL/API credentials (HTTP `503` fail-closed — no mock).
- **Interactive live ingress (G8):** Kaggle CLI runs batch kernels without permanent authenticated ingress; recorded Playwright WebM demo is mandatory.
- **Kaggle account pin:** Single pinned account `jy***10` (from user-provided `RC_Pitch` accounts env, `30.00h` weekly quota, hard-capped at `24.00h` aggregate in `GPU_BUDGET_LEDGER.json`; no rotation).
