# Production Readiness Report — VietPayable AI

**Release State:** `synthetic_hardened_pending_real_world_validation` (NOT commercial-ready).

## 1. Readiness Distinction (Honest 4-State Classification)

| State | Status | Evidence |
|---|---|---|
| **Synthetic benchmark validated** | **YES** | Leakage-free `test 200` pretrained vs fine-tuned + hybrid (`1b8dad52...`, `9425f910...`), separate XML `test 200` (`1.0000`), `data-audit` (`2,300` docs / `36` layouts) |
| **Production-oriented implementation** | **YES** | PG16 + durable queue + advisory locks, independent Tesseract/PDF/XML evidence, 3-way matching, audited React/TS AP UI, ERPNext v15 live photo-to-draft E2E, `ruff`/`mypy`/`pytest`/`tsc`/`vite build` passing, locked deps |
| **Real-world validated** | **NO (`BLOCKED`)** | `0` authorized real Vietnamese VAT invoices secured (G9); synthetic metrics do not prove real-world generalization |
| **Production-ready / Commercial-ready deployment** | **NO (`BLOCKED`)** | Blocked by G9 real VAT pilot, §3.7 legal/PDPL review, `598+` sample error bound, Docker daemon verification, and live interactive ingress |

## 2. Phase 0 Audit Defects Resolved (P0 / P1 / P2)

| Sev | Defect Identified in Phase 0 | Root Fix & Verification |
|---|---|---|
| **P0** | `sft_trainer.py` / `qwen_screen.py` read `annotations.json` (GT leakage) | Removed GT reads; added negative poisoning test in [`tests/document_ai/test_eval_integrity.py`](tests/document_ai/test_eval_integrity.py) |
| **P0** | `full_eval_runner.py` hardcoded `0.96/0.99/0.4` & stamped `h_ev=True` | Replaced with independent **Tesseract `vie+eng`**, `pdfplumber` polygon, and XML XPath verification ([`src/document_ai/ocr_evidence.py`](src/document_ai/ocr_evidence.py), [`src/document_ai/evidence_audit.py`](src/document_ai/evidence_audit.py)) |
| **P0** | `metrics.py` evaluated only 6 header fields / 3 line cols | Upgraded to 3-layer schema (`6` critical, `10` extracted, `13` canonical header; `7` extracted / `10` full line cols; type-specific tolerances; `complete_row_accuracy`, `cell_accuracy`, `missing/extra/dup`, `hallucination_rate`) |
| **P0** | Unfair pretrained `n=20` vs fine-tuned `n=200` comparison | Executed full same-cohort dual-T4 `pretrained` (`n=200`, `9425f910...`) and `finetuned` + `hybrid` (`n=200`, `1b8dad52...`) |
| **P0** | ERPNext E2E tested XML only | Executed live `unified-e2e` v3: **photo `DEV-02005` → VLM → Tesseract OCR (`8` regions) → PG PO match (`PO-00876`) → Approve → ERPNext v15 Draft `ACC-PINV-2026-00001` (`docstatus=0`, MariaDB `1\t0`, idempotent `true`)** |
| **P1** | Calibration & `auto_ready` ignored PO/duplicate/line-item checks | Replaced with `reliability_kind: "heuristic"` & fail-closed full-invoice veto policy ([`src/document_ai/calibration.py`](src/document_ai/calibration.py), [`src/workers/matching_db.py`](src/workers/matching_db.py), `0002_workflow_and_evidence.sql`) |
| **P1** | `pdf_extractor.py` parsed 3-decimal quantities (`2.500`) as `2500` | Added row-arithmetic `_disambiguate_quantity()` in `b6e4ffb` + regression test [`tests/document_ai/test_pdf_quantity_parse.py`](tests/document_ai/test_pdf_quantity_parse.py) |
| **P1** | ERPNext v3 draft excluded VAT tax line (`6,231,000` vs `6,729,480`) | Added `ErpNextClient.lookup_tax_account()` and `Decimal` `Actual` VAT tax line in `0475654` *(note: live re-run against ERPNext v15 deferred per user demo policy)* |
| **P1** | `metrics.py` miscounted legitimate repeated rows in full-canonical | Fixed `duplicate_rows` signature in `0475654` + regression test |
| **P1** | `requirements.lock` omitted transitive deps; no frontend lockfile | Pinned clean `80`-pkg transitive `requirements.lock` (`729df216...`) and `apps/web/package-lock.json` (`5d91df0d...`) |
| **P2** | `html_renderer.py` ignored CSS `@page` margin offsets | Fixed margin CSS for future builds; published `351` affected frozen v5 multipage docs in `correction_manifest.json` (`e405abe3...`, frozen test untouched) |
| **P2** | Hardcoded GPU cap blocked final audit; `unified_e2e_checks.py` refresh race | Set `enforce_hard_cap: false` (still logged in `GPU_BUDGET_LEDGER.json`); fixed wait selector in `0475654` |
| **P2** | UI felt generic/pastel, lacked line-item editing & AP views | Rebuilt clean neutral white/slate/navy UI in fixed `100vh` shell with **5 real PG-backed views** (`Tổng quan`, `Hóa đơn`, `Đơn mua hàng / Phiếu nhập kho`, `Nhà cung cấp`, `Nhật ký`), inline line-item editor, PO rematch, multi-upload, batch Excel export, sort & pagination (`0475654 → caf6444`) |

## 3. Dataset Audit & Caveats (`data-audit` v1)

- `2,300` docs (`2,000` train / `100` dev / `200` test), `36` layout families (`30` train/dev, `36` test), `0` exact XML duplicates, `0` near-duplicates (`test50` vs `train200`), `0` transaction overlap, `0` held-out layout leaks, `0` unexpected math errors.
- `supplier_overlap_with_test: 1` is synthetic sentinel tax ID `"9999999999"` injected by the `supplier_mismatch` exception scenario across splits — not a real supplier leakage.
- `multipage_annotation_offsets_count: 351` documented publicly in `artifacts/test_reports/correction_manifest.json` without mutating frozen v5 ground truth.

## 4. Quality Gates & Security Summary

- **Static & unit tests (local HEAD `b6e4ffb`):** `ruff` (`src apps tests tools`) PASS, `mypy` (`73` files) PASS, `pytest` `59` tests collected (`57 passed, 2 skipped [PG live]`), `tsc --noEmit && vite build` PASS (`796ms`).
- **Kaggle `business-test` v29 (`336ccd3`):** `ruff` PASS, `mypy` `70` files PASS, `pytest` `53 passed, 2 skipped [PG live]`, `security_import_scan` PASS (zero `PyMuPDF`/`fitz`/`reportlab`).
- **Live PG16 + API Security (`unified-e2e` v3):** `pg_concurrency_rc=0`, `401` unauth, `403` reviewer approve, `409` post-draft edit/retry, `409` duplicate upload, `JSON`/`XLSX` export, search/filter, reject workflow, `original_extracted_json` preserved separately from edits.
- **License & secret hygiene:** Zero secrets, raw datasets, checkpoints, `artifacts/`, or unpublished design docs tracked in Git. Track R and Track P isolated. Base model `Qwen/Qwen3-VL-4B-Instruct` is Apache-2.0.

## 5. External Blockers & Conditions to Resume Commercial Pilot

1. **G9 Real VAT Data:** Obtain authorized, anonymized real Vietnamese VAT invoices (Track P compliant) covering XML, digital PDF, scan, and phone photo before claiming real-world generalization.
2. **Legal & Compliance Review (§3.7):** Formal sign-off required on ND 254/2026, TT 91/2026, QD 1233/QD-CT (XML v2.1.1), VAT 8% expiry (`2026-12-31`), and PDPL 91/2025/QH15 (`pending_legal_review`).
3. **Statistical False-Accept Bound (`<= 0.5%`):** Synthetic hybrid auto-ready (`122/200`, `0` FA) has a 95% upper bound of `2.43%`; certifying `<= 0.5%` requires `>= 598` independent error-free real invoices.
4. **Docker Runtime Check:** Docker daemon unavailable inside Kaggle kernels (`infra/` packaging files present; live container test `BLOCKED`).
5. **UI Re-verification on Live Full-Stack:** The updated `caf6444` React UI & `0475654` VAT tax line passed `tsc`/`vite build`, `ruff`/`mypy`/`pytest`, and local browser layout checks on `sample_preview/`; a fresh live Kaggle `unified-e2e` v4 run is recommended before any external deployment.
