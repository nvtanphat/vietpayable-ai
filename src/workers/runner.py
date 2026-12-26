"""Supervised durable background worker with independent evidence, matching, and reliability."""

from __future__ import annotations

import json
import os
import time
from decimal import Decimal
from typing import Any

from document_ai.calibration import ReliabilitySignals, evaluate_abstention
from document_ai.eval.eval_helpers import pred_from_invoice_doc
from document_ai.evidence_audit import summarize_evidence, verify_pred_against_tokens, verify_xml_evidence
from document_ai.metrics_schema import CRITICAL_FIELDS, EXTRACTED_HEADER_FIELDS
from document_ai.pdf_extractor import extract_from_digital_pdf
from domain.config import RuntimeSettings, load_yaml
from domain.financial import verify_invoice_arithmetic
from domain.xml_parser import UnsupportedXmlVersionError, XmlSecurityError, parse_invoice_xml
from integrations.storage import DocumentStorage
from workers.db import get_conn
from workers.jobs import claim_next_job, complete_job, fail_job
from workers.matching_db import check_duplicate_invoice, run_db_three_way_match


def _json_safe(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_json_safe(v) for v in obj]
    return obj


def _extract_invoice(route: str, content: bytes, filename: str, document_id: str, settings: RuntimeSettings) -> dict[str, Any]:
    if route == "xml":
        try:
            doc = parse_invoice_xml(content, document_id=document_id)
        except (XmlSecurityError, UnsupportedXmlVersionError) as exc:
            return {"extracted": {"error": str(exc)}, "flags": ["UNSUPPORTED_SCHEMA_VERSION"], "valid_math": False, "lines_ok": False, "computed_total": Decimal("0"), "ev_map": {}, "ocr_conf": None, "doc_q": None, "trusted_det": False, "schema_ok": False}
        fin = verify_invoice_arithmetic(doc)
        pred = pred_from_invoice_doc(doc)
        ev_map = verify_xml_evidence(content, pred)
        lines_ok = bool(doc.line_items) and not any(f.startswith(("LINE_MISSING_NUMERIC", "LINE_ARITHMETIC_MISMATCH")) for f in fin.flags)
        return {"extracted": _json_safe(doc.model_dump()), "flags": sorted(set(doc.validation_flags + fin.flags)), "valid_math": fin.valid, "lines_ok": lines_ok, "computed_total": fin.computed_total, "ev_map": ev_map, "ocr_conf": 1.0, "doc_q": 1.0, "trusted_det": True, "schema_ok": True}

    if route == "digital_pdf":
        doc, ir = extract_from_digital_pdf(content, document_id=document_id)
        fin = verify_invoice_arithmetic(doc)
        if ir.pdf_text_trusted and fin.valid:
            pred = pred_from_invoice_doc(doc)
            toks = [t for p in ir.pages for t in p.tokens]
            ev_map = verify_pred_against_tokens(pred, toks, "pdf_text")
            lines_ok = bool(doc.line_items) and not any(f.startswith(("LINE_MISSING_NUMERIC", "LINE_ARITHMETIC_MISMATCH")) for f in fin.flags)
            return {"extracted": _json_safe(doc.model_dump()), "flags": sorted(set(doc.validation_flags + fin.flags)), "valid_math": True, "lines_ok": lines_ok, "computed_total": fin.computed_total, "ev_map": ev_map, "ocr_conf": 1.0, "doc_q": 1.0, "trusted_det": True, "schema_ok": True}
        if not settings.vlm_adapter_dir:
            pred = pred_from_invoice_doc(doc)
            toks = [t for p in ir.pages for t in p.tokens]
            ev_map = verify_pred_against_tokens(pred, toks, "pdf_text")
            return {"extracted": _json_safe(doc.model_dump()), "flags": sorted(set(doc.validation_flags + fin.flags)), "valid_math": fin.valid, "lines_ok": False, "computed_total": fin.computed_total, "ev_map": ev_map, "ocr_conf": None, "doc_q": None, "trusted_det": False, "schema_ok": True}

    if settings.vlm_adapter_dir:
        from document_ai.vlm_service import extract_with_configured_vlm

        vdoc, vflags, meta = extract_with_configured_vlm(content, filename, document_id, settings)
        vfin = verify_invoice_arithmetic(vdoc)
        lines_ok = bool(vdoc.line_items) and not any(f.startswith(("LINE_MISSING_NUMERIC", "LINE_ARITHMETIC_MISMATCH")) for f in vfin.flags)
        return {
            "extracted": _json_safe(vdoc.model_dump()),
            "flags": sorted(set(vflags + vfin.flags)),
            "valid_math": vfin.valid, "lines_ok": lines_ok, "computed_total": vfin.computed_total,
            "ev_map": meta["evidence_results"], "ocr_conf": meta["ocr_mean_confidence"],
            "doc_q": meta["doc_quality_score"], "trusted_det": False, "schema_ok": bool(meta["schema_valid"]),
        }

    return {"extracted": {"route": route, "status": "requires_vision_model"}, "flags": ["EVIDENCE_UNVERIFIED"], "valid_math": False, "lines_ok": False, "computed_total": Decimal("0"), "ev_map": {}, "ocr_conf": None, "doc_q": None, "trusted_det": False, "schema_ok": False}


def process_one_job(settings: RuntimeSettings, worker_id: str) -> bool:
    """Claim and process one durable invoice job end-to-end."""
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
            out = _extract_invoice(str(inv["route"]), raw, str(inv["filename"]), str(inv["document_id"]), settings)
            extracted = out["extracted"]
            flags: list[str] = list(out["flags"])
            ev_map = out["ev_map"]
            crit_ev = summarize_evidence(ev_map, critical_only=True) if ev_map else {"evidence_accuracy": None, "unsupported": 0}
            ser = (extracted.get("invoice_series") or {}).get("normalized")
            num = (extracted.get("invoice_number") or {}).get("normalized")
            mst = (extracted.get("seller_tax_id") or {}).get("normalized")
            is_dup = check_duplicate_invoice(conn, inv_id, mst, ser, num)
            if is_dup:
                flags.append("DUPLICATE_INVOICE")
            m_status, m_codes, m_detail, po_ok = run_db_three_way_match(conn, inv, extracted, out["computed_total"], is_dup)
            present_cnt = sum(1 for f in EXTRACTED_HEADER_FIELDS if (extracted.get(f) or {}).get("normalized") not in (None, ""))
            all_crit = all((extracted.get(f) or {}).get("normalized") not in (None, "") for f in CRITICAL_FIELDS)
            abst = evaluate_abstention(ReliabilitySignals(
                ocr_confidence=out["ocr_conf"], evidence_match_ratio=crit_ev["evidence_accuracy"],
                schema_completeness=round(present_cnt / len(EXTRACTED_HEADER_FIELDS), 4),
                arithmetic_valid=bool(out["valid_math"]), schema_valid=bool(out["schema_ok"]),
                line_items_valid=bool(out["lines_ok"]), all_critical_present=all_crit,
                duplicate_detected=is_dup, po_match_ok=po_ok,
                supported_xml_or_trusted_pdf=bool(out["trusted_det"]),
                has_blocking_exception=any(f in flags for f in ("UNSUPPORTED_SCHEMA_VERSION", "ARITHMETIC_MISMATCH", "GRAND_TOTAL_MISMATCH")),
                unsupported_critical_count=int(crit_ev["unsupported"] or 0), doc_quality_score=out["doc_q"],
            ))
            all_flags = sorted(set(flags + m_codes + abst.veto_reasons))
            new_status = "ready_for_approval" if abst.auto_ready else "needs_review"
            ev_json = {k: v.to_dict() for k, v in ev_map.items()}
            ext_json_str = json.dumps(extracted, ensure_ascii=False)
            conn.execute(
                """
                UPDATE invoices
                SET status = %s, extracted_json = %s::jsonb,
                    original_extracted_json = CASE WHEN original_extracted_json = '{}'::jsonb THEN %s::jsonb ELSE original_extracted_json END,
                    evidence_json = %s::jsonb, match_json = %s::jsonb, match_status = %s,
                    reason_codes_json = %s::jsonb,
                    invoice_series = %s, invoice_number = %s, invoice_date = %s,
                    seller_tax_id = %s, seller_name = %s, buyer_tax_id = %s, po_reference = %s,
                    subtotal_amount = %s, total_tax_amount = %s, total_amount = %s,
                    calibration_prob = %s, reliability_score = %s, reliability_kind = %s,
                    auto_ready = %s, version = version + 1, updated_at = NOW()
                WHERE id = %s
                """,
                (
                    new_status, ext_json_str, ext_json_str, json.dumps(ev_json, ensure_ascii=False),
                    json.dumps(m_detail, ensure_ascii=False), m_status, json.dumps(all_flags),
                    ser, num, (extracted.get("invoice_date") or {}).get("normalized"),
                    mst, (extracted.get("seller_name") or {}).get("normalized"),
                    (extracted.get("buyer_tax_id") or {}).get("normalized"),
                    (extracted.get("po_reference") or {}).get("normalized"),
                    (extracted.get("subtotal_amount") or {}).get("normalized"),
                    (extracted.get("total_tax_amount") or {}).get("normalized"),
                    (extracted.get("total_amount") or {}).get("normalized"),
                    abst.calibrated_prob_correct, abst.reliability_score, abst.reliability_kind,
                    abst.auto_ready, inv_id,
                ),
            )
            conn.execute(
                "INSERT INTO audit_events (invoice_id, actor, action, new_value_json, schema_version) "
                "VALUES (%s, %s, %s, %s::jsonb, '2.0.0')",
                (inv_id, worker_id, "extracted", json.dumps({"status": new_status, "match_status": m_status, "reliability_score": abst.reliability_score, "flags": all_flags})),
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
        if not process_one_job(settings, worker_id):
            time.sleep(poll_seconds)
