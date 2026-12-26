# Operations Runbook — VietPayable AI

All data builds, benchmarks, training, service tests, native ERPNext checks, and Playwright E2E run on Kaggle via [`kaggle/runner.py`](../kaggle/runner.py). Do not train locally or replace ERPNext with mocks during acceptance verification.

## 1. Environment & Credentials

Configure secrets strictly outside Git (template in [`.env.example`](../.env.example)):

- **Kaggle CLI:** `KAGGLE_ACCOUNTS_FILE` + `KAGGLE_ACCOUNT_ALIAS` (pinned single account `jy***10`; no rotation) or `KAGGLE_CONFIG_DIR`.
- **PostgreSQL (mandatory):** `DATABASE_URL` (`postgresql://...`). Application fails closed if missing.
- **Auth:** `AUTH_SECRET` (minimum 16 characters, recommended 32+ random bytes).
- **ERPNext (optional sandbox):** `ERPNEXT_BASE_URL`, `ERPNEXT_API_KEY`, `ERPNEXT_API_SECRET`, `ERPNEXT_COMPANY`. Leaving these unset yields HTTP `503` fail-closed.
- **Hugging Face cache:** `HF_HOME=/tmp/hf_home` before importing `transformers`.

## 2. Kaggle Job Workflow

```bash
python kaggle/runner.py quota
python kaggle/runner.py bundle-source
python kaggle/runner.py upload-dataset --dir artifacts/kaggle_source --slug vietpayable-source --title "VietPayable Source" --message "Sync source"
python kaggle/runner.py push <job> --dataset vietpayable-source [--kernel-source vietpayable-data-build]
python kaggle/runner.py status <job>
python kaggle/runner.py logs <job>
python kaggle/runner.py output <job>
```

Active jobs defined in [`configs/kaggle.yaml`](../configs/kaggle.yaml):
- **Infrastructure:** `infra-smoke-cpu`, `infra-smoke-t4`
- **Data:** `data-build`, `data-preview`
- **Evaluation & recovery:** `bench-oracles`, `bench-ppocr-cpu`, `bench-paddle-vl`, `bench-qwen-2b`, `bench-qwen-4b`, `bench-experiments`, `pipeline-audit`, `recovery-ablation`, `data-audit`, `runtime-profile`, `full-eval`, `full-eval-b`, `pretrained-eval-a`, `pretrained-eval-b`, `mp-verify`
- **Training & runtime:** `model-train`, `sft-recover`, `demo-release`
- **QA & integration:** `business-test`, `fullstack-e2e`, `erpnext-e2e`, `unified-e2e`

Attach `--kernel-source vietpayable-data-build` on downstream jobs to mount the `952.64 MB` HTML v5 dataset server-side without re-uploading it. Wait for `datasets status` to report `ready` before pushing a kernel that references a newly created dataset (for example `vietpayable-g3-recovered`). Dual-T4 kernels (`full-eval`, `full-eval-b`) pre-fetch HF weights once via `snapshot_download` and spawn isolated `CUDA_VISIBLE_DEVICES=0/1` workers with `HF_HUB_OFFLINE=1` and per-shard manifests.

## 3. Database Migration, Backup & Restore

- Apply schema: `workers.db.apply_migrations(RuntimeSettings())` (`infra/migrations/0001_initial_schema.sql`).
- Backup: `pg_dump "$DATABASE_URL" -Fc -f backup.dump`.
- Restore: `pg_restore --clean --if-exists -d "$DATABASE_URL" backup.dump`, then run `pytest tests/integration/test_pg_concurrency.py` to verify durable queue leasing, dead-letter transitions, and PO reservation locks.

## 4. Incident & Recovery Playbooks

- **ERPNext HTTP `503` / `502`:** Check `/api/method/ping`, credentials, and `ERPNEXT_COMPANY`. Never bypass `docstatus=0` draft creation or create a draft without checking `ErpNextClient.lookup_by_external_ref(bill_no)`.
- **Dead-letter job:** Inspect `jobs` where `status='dead_letter'` and read `last_error`. Fix the underlying document or service fault, then invoke `POST /api/invoices/{id}/retry` (blocked with HTTP `409` once `status='draft_created'`).
- **PEFT `torchao` import mismatch on Kaggle FP16 serving:** Kaggle ships `torchao==0.10.0`, which breaks `peft>=0.21` LoRA dispatch on plain `torch.nn.Linear`. Uninstall `torchao` before calling `PeftModel.from_pretrained(..., load_in_4bit=False)` and call `model.merge_and_unload()` for FP16 serving.
- **T4 training instability / OOM:** Stop immediately; verify FP32 LoRA master weights, FP16 autocast, SDPA attention, `freeze_vision_tower()`, and `max_pixels` / `max_seq_tokens` caps. Resume only from a SHA-256-verified `trainer_state.pt`.
- **GPU budget ledger:** `enforce_hard_cap: false` in `configs/kaggle.yaml` (all runs remain logged in `GPU_BUDGET_LEDGER.json`; single pinned account `jy***10`, zero account rotation).

## 5. Docker Packaging & Limits

- Compose stack: `infra/docker-compose.yml` (`postgres`, `api`, `worker`, `web` with Nginx `/api/` proxy).
- `playwright` is separated into the `[datagen]` extra in `pyproject.toml`, keeping API and worker images free of browser binaries.
- Live Docker daemon verification inside Kaggle kernels remains `BLOCKED`.
- Real VAT evaluation (G9) and legal effective-date sign-off (§3.7) remain `BLOCKED` pending authorized real documents and legal review.
