# Operations Runbook — VietPayable AI

All heavy workloads, services, benchmarks, training, and browser E2E run on Kaggle via `kaggle/runner.py`. Do not run local GPU training or mock ERPNext in production verification.

## 1. Environment & Secrets

Configure credentials exclusively outside Git (see `.env.example`):

- **Kaggle CLI:** `KAGGLE_ACCOUNTS_FILE` + `KAGGLE_ACCOUNT_ALIAS` (pinned single account `jy***10`; no rotation).
- **Database:** `DATABASE_URL` (`postgresql://...` required; fails closed if missing).
- **Auth:** `AUTH_SECRET` (minimum 16 characters).
- **ERPNext (optional sandbox):** `ERPNEXT_BASE_URL`, `ERPNEXT_API_KEY`, `ERPNEXT_API_SECRET`, `ERPNEXT_COMPANY`. Unconfigured state returns HTTP `503` fail-closed.
- **Model cache:** `HF_HOME=/tmp/hf_home` before importing `transformers`.

## 2. Standard Kaggle Job Workflow

```bash
python kaggle/runner.py quota
python kaggle/runner.py bundle-source
python kaggle/runner.py upload-dataset --dir artifacts/kaggle_source --slug vietpayable-source --title "VietPayable Source" --message "Sync source"
python kaggle/runner.py push <job> --dataset vietpayable-source [--kernel-source vietpayable-data-build]
python kaggle/runner.py status <job>
python kaggle/runner.py logs <job>
python kaggle/runner.py output <job>
```

Available jobs in `configs/kaggle.yaml`: `infra-smoke-cpu`, `infra-smoke-t4`, `data-build`, `data-preview`, `bench-oracles`, `bench-paddle`, `bench-ppocr-cpu`, `bench-paddle-vl`, `bench-qwen-2b`, `bench-qwen-4b`, `bench-experiments`, `model-train`, `business-test`, `fullstack-e2e`, `erpnext-e2e`, `demo-release`.

## 3. Database Migration, Backup & Restore

- Apply migrations: `workers.db.apply_migrations(RuntimeSettings())` (`infra/migrations/0001_initial_schema.sql`).
- Backup: `pg_dump "$DATABASE_URL" -Fc -f backup.dump`.
- Restore into a clean DB: `pg_restore --clean --if-exists -d "$DATABASE_URL" backup.dump`, then re-run `tests/integration/test_pg_concurrency.py` to confirm durable queue and PO reservation constraints.

## 4. Incident & Recovery Playbook

- **ERPNext unavailable / HTTP `503` or `502`:** Verify ERPNext `/api/method/ping`, credentials, and company setting. Do **not** bypass `docstatus=0` draft creation or replay without `bill_no` idempotency lookup (`ErpNextClient.lookup_by_external_ref`).
- **Stuck durable job / dead letter:** Inspect `jobs` table (`status='dead_letter'`, `last_error`). Fix root cause, then trigger `POST /api/invoices/{id}/retry`.
- **Non-finite loss / OOM on T4:** Stop immediately, verify FP32 LoRA master params + FP16 autocast + SDPA + `max_pixels` / `max_seq_tokens` caps, resume only from a SHA-256-verified `trainer_state.pt` checkpoint.
- **GPU budget cap (`24.0h`):** `kaggle/runner.py` blocks GPU pushes once `GPU_BUDGET_LEDGER.json` reaches `24.0h`.

## 5. Known Deployment Limits

- Docker packaging files exist under `infra/`, but live Docker daemon runtime checks remain `BLOCKED` inside Kaggle kernels.
- Real-world VAT generalization (G9) and legal effective-date sign-off (§3.7) remain `BLOCKED` until authorized real documents and legal review are provided.
