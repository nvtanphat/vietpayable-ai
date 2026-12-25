# Implementation Status — VietPayable AI (v1.9 FINAL)

Last updated: 2026-12-25
Execution mode: Kaggle CLI for all data generation, validation, training, benchmarks, services, tests, and demo. Local machine is code editor, Git controller, and artifact viewer only.

## Gate Matrix

| Gate | Scope | Status | Evidence / Notes |
|---|---|---|---|
| G0 | Infrastructure feasibility (CPU/T4, PG, worker, Playwright, ERPNext, Docker, artifact handoff) | **PASS** (external blockers noted) | `infra-smoke-cpu` v3: handoff `64/64` SHA-256 PASS, PG 16.16 PASS, FastAPI HTTP 200 PASS, Node `v22.23.4`, Playwright Chromium PASS. `infra-smoke-t4` v3: `2× Tesla T4 SM 7.5`, `torch 2.11.0+cu130`, `transformers 5.20.2`, `peft 0.21.2`, `bitsandbytes 0.51.0`, FP16+SDPA PASS, NF4/FP32-master QLoRA+resume PASS (`diff=0.0`, `0.05h` GPU). Native ERPNext v15 now **bootstraps cleanly** on Kaggle CPU (`erpnext-e2e` v3). Docker daemon & live ingress remain `BLOCKED`. |
| G1 | Data engine (2,000 train / 100 dev / 200 test, 36 layouts, 1,000 txns, multi-page ≥2p, independent validator, SHA-256) | **PASS** | `data-build` v5 (`G1-DATA-BUILD-HTML`, `4` Chromium workers, `571.77s`, `4.02 docs/s`): `2,300` originals (`2000/100/200`), **`2,651` pages** (`+351` extra pages — all `300` train + `17` dev + `34` test `multipage_invoices` genuinely ≥2 A4 pages), `36` layout families, `0` supplier/txn/heldout leaks, **`0` validator errors**, `952.64 MB`, `manifest_sha256: c428568dbd0f358c27c47ef3243a1931ee021da82680ca3e289287ceb8e4b84e`, `archive_sha256: 21f18686e9971071493295f98224a95b346bcf341a38b0312bbbeb36b7d3948a`. Report: `artifacts/test_reports/data_build_report.json`. |
| G2 | Four-model screening, E1/E2, oracle diagnostics, winner lock | **IN_PROGRESS** | ReportLab v1 baseline completed (`model-benchmark` v2, `1.163h` GPU). Now re-running fair HTML v5 cohort (`40` stratified dev docs) in parallel across `bench-oracles` v2 (CPU), `bench-qwen-2b` v1 (T4 #1), and `bench-qwen-4b` v1 (T4 #2); `bench-paddle` v4 (pinned `PP-OCRv5` + `PaddleOCR-VL-1.8`) queued for next T4 slot. |
| G3 | Smoke 32, pilot 500, main up to 2,000, E3, release manifest | PENDING | Script ready (`kaggle/jobs/model-train/run.py`); waits for G2 HTML v5 winner lock. |
| G4 | Grounding, independent alignment, calibration, risk-coverage | PENDING | Core modules tested in G5; re-running `bench-oracles` v2 on HTML v5 dev calibration (`n=20` digital remains too small for `<=0.5%` bound). |
| G5 | Entity resolution, 3-way matching, concurrency, critical scenarios | **PASS** | `business-test` v6 (`ruff` PASS, `mypy` `49` files PASS, `pytest` `34 passed, 2 skipped [PG live]`) + live PG16 integration inside `fullstack-e2e` v4 (`2/2` durable outbox/dead-letter & concurrent PO reservation anti-over-allocation) = **`36/36` PASS** (`41` collected after adding `test_eval_helpers.py` & `test_pdf_extractor_vi.py`). |
| G6 | Runtime profiling, parity, cold start, Q optimization | PENDING | `kaggle/jobs/demo-release/run.py` ready; waits for G3/G4. |
| G7a | FastAPI, PostgreSQL, durable worker, 2-screen React UI, real ERPNext draft, export | **IN_PROGRESS** | Native ERPNext v15 bootstrapped 100% in `erpnext-e2e` v3 (`mariadb 10.11`, `redis`, `frappe-bench`, `new-site`, `setup_complete` OK); `erpnext-e2e` v4 running with non-group Supplier/Item Group seed fix. Full-stack UI `fullstack-e2e` v5 running on HTML v5 dataset. |
| G7b | Deferred screens / batch UX | DEFERRED | Outside 7-day scope per architecture §8. |
| G8 | Full-stack Kaggle E2E, Playwright video demo, Docker check, release lock | **IN_PROGRESS** | `fullstack-e2e` v4 passed (`page@9c1a8189b96edb50f022595aae335387.webm`); v5 re-running on HTML v5 dataset + updated table parser. Docker runtime remains `BLOCKED` (binary absent on Kaggle). |
| G9 | Real Vietnamese VAT pilot (300–500 frozen real originals) | **BLOCKED** | Zero verified authorized real VAT originals available. |

## Known Blockers & Dependencies

- **Real VAT data (G1/G9):** Zero authorized real Vietnamese VAT originals secured; real-world performance claims remain `BLOCKED`.
- **Legal verification (§3.7):** NĐ 254/2026, TT 91/2026, QĐ 1233/QĐ-CT (XML v2.1.1), VAT 8% expiry (2026-12-31), and PDPL 91/2025/QH15 remain `pending_legal_review`.
- **Docker runtime (G8):** `docker` binary missing inside Kaggle kernel (`BLOCKED`).
- **Interactive live ingress (G8):** Kaggle CLI runs batch kernels without permanent authenticated ingress; recorded Playwright WebM demo is mandatory.
- **Statistical false-accept bound `<= 0.5%`:** Synthetic dev digital calibration (`n=20`) yields 95% exact Clopper-Pearson upper bound `0.139108`; `598+` independent error-free docs are required to certify `<=0.5%`.
- **Kaggle account pin:** Single pinned account `jy***10` (`30.00h` weekly quota, hard-capped at `24.00h` aggregate in `GPU_BUDGET_LEDGER.json`; no rotation).
