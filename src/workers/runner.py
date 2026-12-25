"""Single supervised durable background worker processing invoice jobs."""

from __future__ import annotations

import json
import os
import time
from decimal import Decimal
from typing import Any

from document_ai.calibration import ReliabilitySignals, evaluate_abstention
from document_ai.pdf_extractor import extract_from_digital_pdf
from domain.config import RuntimeSettings, load_yaml
from domain.financial import verify_invoice_arithmetic
from domain.xml_parser import UnsupportedXmlVersionError, XmlSecurityError, parse_invoice_xml
from integrations.storage import DocumentStorage
from workers.db import get_conn
from workers.jobs import claim_next_job, complete_job, fail_job


def _json_safe(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_json_safe(v) for v in obj]
    return obj


def _extract_invoice(
    route: str,
    content: bytes,
    filename: str,
    document_id: str,
    settings: RuntimeSettings,
) -> tuple[dict[str, Any], list[str], bool, bool]:
    """Return (extracted_dict, flags, arithmetic_valid, has_independent_evidence)."""
    if route == "xml":
        try:
            doc = parse_invoice_xml(content, document_id=document_id)
        except (XmlSecurityError, UnsupportedXmlVersionError) as exc:
            return {"error": str(exc)}, ["UNSUPPORTED_SCHEMA_VERSION"], False, False
        fin = verify_invoice_arithmetic(doc)
        flags = sorted(set(doc.validation_flags + fin.flags))
        return _json_safe(doc.model_dump()), flags, fin.valid, True

    if route == "digital_pdf":
        doc, ir = extract_from_digital_pdf(content, document_id=document_id)
        fin = verify_invoice_arithmetic(doc)
        if ir.pdf_text_trusted and fin.valid:
            flags = sorted(set(doc.validation_flags + fin.flags))
            return _json_safe(doc.model_dump()), flags, True, True
        if settings.vlm_adapter_dir:
            from document_ai.vlm_service import extract_with_configured_vlm

            vdoc, vflags, _ = extract_with_configured_vlm(content, filename, document_id, settings)
            vfin = verify_invoice_arithmetic(vdoc)
            return _json_safe(vdoc.model_dump()), sorted(set(vflags + vfin.flags)), vfin.valid, False
        flags = sorted(set(doc.validation_flags + fin.flags))
        return _json_safe(doc.model_dump()), flags, fin.valid, ir.pdf_text_trusted

    if settings.vlm_adapter_dir:
        from document_ai.vlm_service import extract_with_configured_vlm

        vdoc, vflags, _ = extract_with_configured_vlm(content, filename, document_id, settings)
        vfin = verify_invoice_arithmetic(vdoc)
        # VLM scan/photo outputs always require independent evidence/human review before auto_ready.
        return _json_safe(vdoc.model_dump()), sorted(set(vflags + vfin.flags + ["HUMAN_REVIEW_VLM_ROUTE"])), vfin.valid, False

    return {"route": route, "status": "requires_vision_model"}, ["LOW_CONFIDENCE", "EVIDENCE_MISSING"], False, False


def process_one_job(settings: RuntimeSettings, worker_id: str) -> bool:
    """Claim and process a single queued job; returns True if work was handled."""
    sec = load_yaml("configs/matching_policy.yaml")["security"]
    storage = DocumentStorage(settings.storage_root)
    with get_conn(settings) as conn:
        job = claim_next_job(conn, worker_id, int(sec["job_lease_seconds"]))
        conn.commit()
        if job is None:
            return False
        inv_id = int(job["invoice_id"])
        inv = conn.execute("SELECT * FROM invoices WHERE id = %s", (inv_id,)).fetchone()
        if inv is None:
            fail_job(conn, job, "Invoice row missing")
            conn.commit()
            return True
        try:
            raw = storage.get_bytes(str(inv["storage_key"]))
            extracted, flags, valid_math, has_ind_ev = _extract_invoice(
                str(inv["route"]), raw, str(inv["filename"]), str(inv["document_id"]), settings
            )
            abst = evaluate_abstention(ReliabilitySignals(
                ocr_confidence=1.0 if inv["route"] == "xml" else (0.95 if (has_ind_ev and valid_math) else (0.85 if valid_math else 0.4)),
                evidence_match_ratio=1.0 if (has_ind_ev and valid_math) else 0.0,
                arithmetic_valid=valid_math,
                schema_valid="error" not in extracted and "INVALID_SCHEMA" not in flags,
                supported_xml_or_trusted_pdf=has_ind_ev and valid_math,
                has_blocking_exception=any(f in flags for f in ("UNSUPPORTED_SCHEMA_VERSION", "ARITHMETIC_MISMATCH")),
                unsupported_critical_count=0 if (has_ind_ev and valid_math) else 1,
            ))
            new_status = "ready_for_approval" if abst.auto_ready else "needs_review"
            conn.execute(
                """
                UPDATE invoices
                SET status = %s,
                    extracted_json = %s::jsonb,
                    reason_codes_json = %s::jsonb,
                    invoice_series = %s,
                    invoice_number = %s,
                    invoice_date = %s,
                    seller_tax_id = %s,
                    seller_name = %s,
                    buyer_tax_id = %s,
                    po_reference = %s,
                    subtotal_amount = %s,
                    total_tax_amount = %s,
                    total_amount = %s,
                    calibration_prob = %s,
                    auto_ready = %s,
                    version = version + 1,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (
                    new_status,
                    json.dumps(extracted, ensure_ascii=False),
                    json.dumps(sorted(set(flags + abst.veto_reasons))),
                    (extracted.get("invoice_series") or {}).get("normalized"),
                    (extracted.get("invoice_number") or {}).get("normalized"),
                    (extracted.get("invoice_date") or {}).get("normalized"),
                    (extracted.get("seller_tax_id") or {}).get("normalized"),
                    (extracted.get("seller_name") or {}).get("normalized"),
                    (extracted.get("buyer_tax_id") or {}).get("normalized"),
                    (extracted.get("po_reference") or {}).get("normalized"),
                    (extracted.get("subtotal_amount") or {}).get("normalized"),
                    (extracted.get("total_tax_amount") or {}).get("normalized"),
                    (extracted.get("total_amount") or {}).get("normalized"),
                    abst.calibrated_prob_correct,
                    abst.auto_ready,
                    inv_id,
                ),
            )
            conn.execute(
                "INSERT INTO audit_events (invoice_id, actor, action, new_value_json, schema_version) "
                "VALUES (%s, %s, %s, %s::jsonb, '1.0.0')",
                (inv_id, worker_id, "extracted", json.dumps({"status": new_status, "flags": flags})),
            )
            complete_job(conn, int(job["id"]))
            conn.commit()
        except Exception as exc:
            conn.rollback()
            next_job_status = fail_job(conn, job, f"{type(exc).__name__}: {exc}")
            inv_status = "failed" if next_job_status == "dead_letter" else "queued"
            conn.execute("UPDATE invoices SET status = %s, updated_at = NOW() WHERE id = %s", (inv_status, inv_id))
            conn.commit()
        return True


def run_worker_forever(settings: RuntimeSettings, poll_seconds: float = 0.5) -> None:
    worker_id = f"worker-{os.getpid()}"
    while True:
        did_work = process_one_job(settings, worker_id)
        if not did_work:
            time.sleep(poll_seconds)
