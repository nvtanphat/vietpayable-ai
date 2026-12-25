# Implementation Status — VietPayable AI

Last updated: 2026-12-25  
Release state: **`locked_synthetic_mvp`** ([`release_lock.json`](../release_lock.json)) — **not** certified for commercial production.  
Execution mode: All compute workloads execute on Kaggle via [`kaggle/runner.py`](../kaggle/runner.py).

## Gate Matrix

| Gate | Scope | Status | Verified Evidence |
|---|---|---|---|
| **G0** | Infrastructure feasibility (CPU/T4, PG16, worker, Playwright, ERPNext, Docker, handoff) | **PASS** (external blockers) | `infra-smoke-cpu` v3 (`64/64` SHA-256 handoff, PG 16.16, FastAPI, Node `v22.23.4`, Playwright); `infra-smoke-t4` v3 (`2× Tesla T4`, FP16+SDPA, NF4/FP32-master QLoRA resume `diff=0.0`); native ERPNext v15 (`erpnext-e2e` v5). Docker daemon & live ingress: `BLOCKED`. |
| **G1** | Synthetic data engine (`2,000 / 100 / 200`, `36` layouts, `1,000` txns, multi-page ≥ 2p) | **PASS** | `data-build` v5 (`571.77s`, `4` Chromium workers): `2,300` originals, `2,651` pages, `0` leaks, `0` validator errors, `952.64 MB`. Manifest `c428568dbd0f...`, archive `21f18686e997...`. |
| **G2** | Four-model screening, E1/E2 ablations, oracle diagnostics, winner lock | **PASS** | All 4/4 candidates evaluated on HTML v5; E1/E2 rejected in favor of Original RGB + Global View. Locked winner: `Qwen/Qwen3-VL-4B-Instruct` (`ebb281ec70b0...`). |
| **G3** | SFT (`smoke 32 → pilot 500 → main ≤ 2,000`), E3 before/after, manifest lock | **PASS** (promoted) | `model-train` v1 (`1,400/2,000` samples, vision frozen, all 3 checkpoints saved & hashed; `len(losses[-10:])` typo fixed in `0fa1706`). Merged FP16 SDPA `E3_AFTER` (`demo-release` v4, `50e910e2a326...`): EM `0.4667 → 0.8500`, Doc EM `0.0000 → 0.8500` (`17/17` single-page exact), Field F1 `0.5045 → 0.9189`, Line F1 `0.2067 → 0.6133`, EvMatch `0.8922 → 1.0000`, unsupported `11 → 0`. |
| **G4** | Evidence grounding, calibration, abstention | **PASS** (synthetic dev) | Dev digital (`n=20`): Brier `0.000121`, ECE `0.011`, `0/20` false accepts, 95% exact Clopper-Pearson upper bound `0.139108`. Cross-page merge (`multipage_merge.py`) `3/3` PASS. |
| **G5** | Entity resolution, 3-way match, concurrency, QA | **PASS** | `business-test` v12 (`9516f06`, `92fffaf7efc8...`): `ruff`, `mypy` (`54` files), `pytest` `43 passed, 2 skipped` (`6.38s`) + `2/2` live PG16 (`fullstack-e2e` v8, `0.90s`) = `45/45` PASS. |
| **G6** | Runtime profiling, parity, `Q` optimization | **PASS** (post-G3) | `demo-release` v4 (`0.5458h` GPU, `50e910e2a326...`): Digital PDF IR `150.48 ms` P50 (`20/20 = 1.0000`); merged `fp16_native_sdpa` (`6.18s` load = `9.5×`, `37.81s` P50 = `1.88×`, `10.91 GB`, parity `85132deacc6e`). |
| **G7a** | FastAPI, PG16, worker, 2-screen UI, live ERPNext v15 draft | **PASS** | `fullstack-e2e` v8 (PG16 + React + 38 lines + clean `503` banner) & `erpnext-e2e` v5 (`613.86s`, native ERPNext v15 + MariaDB 10.11 + Redis + Draft `ACC-PINV-2026-00001` `docstatus=0`, idempotent `1\t0`). |
| **G7b** | Deferred screens & batch UX | DEFERRED | Outside 7-day MVP scope. |
| **G8** | Release engineering, Playwright video, CI, repo hygiene, lock | **PASS** (Docker/ingress outside) | `fullstack-e2e` v8 (`cc234cd7082d...`, WebM `page@4ba6a605a08907d6f0b2e95f035979f6.webm`), CI fixed (`npm install`), repo renamed & dead jobs removed, `release_lock.json` locked (`8/8` SHA-256 verified). |
| **G9** | Real Vietnamese VAT pilot (`300–500` frozen originals) | **BLOCKED** | Zero authorized real VAT originals available. |

## GPU Budget Reconciliation

Recorded in [`GPU_BUDGET_LEDGER.json`](../GPU_BUDGET_LEDGER.json) on pinned single account `jy***10` (no account rotation):

- **Aggregate cap:** `24.00h` (weekly quota `30.00h`).
- **Ledgered total:** **`11.3758h`** (live Kaggle quota snapshot: `11.41h` used / `18.59h` remaining).
- **Superseded benchmark scripts:** `kaggle/jobs/model-benchmark/` and `kaggle/jobs/bench-paddle/` were deleted from source after their outputs were superseded; their historical GPU entries stay preserved in `GPU_BUDGET_LEDGER.json`.

## Locked Artifact Checksums

| Artifact | SHA-256 |
|---|---|
| Dataset manifest (`data-build` v5) | `c428568dbd0f358c27c47ef3243a1931ee021da82680ca3e289287ceb8e4b84e` |
| Dataset archive (`data-build` v5) | `21f18686e9971071493295f98224a95b346bcf341a38b0312bbbeb36b7d3948a` |
| G3 LoRA adapter (`adapter_model.safetensors`) | `0e3e5d3ccabc6255ae34cea5bca8a7ba1f8b6f725ab35608d0bd85367f181bd0` |
| G3 optimizer/RNG state (`main/trainer_state.pt`) | `a96db8fc983a205637afd735818ae1744e16ff573781076994fce51c857522da` |
| G3/G6 evaluation report (`runtime_profile_report.json`) | `50e910e2a32690eac6b7eeeba66fcb0c2f9ad740c6a7f6ed060bfa0ce9fe77e5` |
| Dependency spec (`pyproject.toml`) | `6b0330a8791bd79c33050f2f60ef2c3ab26563bcbcc23b8b84d2242a310075c5` |
| Business QA report (`business_test_report.json`) | `92fffaf7efc86ed1a122ecf39fcb8dbb04beca38b0011e0ec1e77a785dfe1f20` |
| Full-stack E2E report (`e2e_report.json`) | `cc234cd7082d3fc3c1b3f6d3ee834dc820749861b3b96d04f40033c1a6b353a1` |

## Open Blockers

1. **Real VAT data (G9):** Zero authorized real Vietnamese VAT originals secured; commercial generalization claims remain blocked.
2. **Legal sign-off (§3.7):** NĐ 254/2026, TT 91/2026, QĐ 1233/QĐ-CT (XML v2.1.1), VAT 8% expiry (`2026-12-31`), and PDPL 91/2025/QH15 remain `pending_legal_review`.
3. **Docker daemon (G8):** Absent inside Kaggle kernels; packaging lives in `infra/`.
4. **Interactive ingress (G8):** Unavailable in batch Kaggle kernels; recorded Playwright WebM demo replaces interactive ingress.
5. **Statistical error bound `<= 0.5%`:** Synthetic dev digital calibration (`n=20`) yields 95% exact Clopper-Pearson upper bound `0.139108`; `598+` independent error-free docs required.
6. **Single-pass VLM multi-page truncation:** 38-line `multipage_invoices` exceed `2,048` output tokens in single-pass JSON (`0.0000` on `n=3`); Digital PDF IR handles them at `1.0000` EM (`150.5 ms` P50).
