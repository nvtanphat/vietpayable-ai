"""Independent evidence grounding against OCR/PDF tokens (no hallucination acceptance)."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from document_ai.ir import TextToken
from domain.values import normalize_identifier, normalize_text_nfc, parse_decimal_locale


@dataclass(frozen=True)
class GroundingMatch:
    supported: bool
    ambiguous: bool
    page: int | None
    polygon: list[list[float]] | None
    token_ids: list[str] = field(default_factory=list)
    reason: str = ""


def _canon_numeric(value: str) -> Decimal | None:
    for loc in ("vi", "en"):
        try:
            return parse_decimal_locale(value, locale=loc)
        except ValueError:
            continue
    return None


def _tokens_match(predicted: str, token_text: str, field_type: str) -> bool:
    pred = normalize_text_nfc(predicted)
    tok = normalize_text_nfc(token_text)
    if not pred or not tok:
        return False
    if field_type in ("invoice_number", "tax_id", "po_reference", "sku"):
        return normalize_identifier(pred) == normalize_identifier(tok)
    if field_type == "money":
        p_num, t_num = _canon_numeric(pred), _canon_numeric(tok)
        return p_num is not None and t_num is not None and p_num == t_num
    return pred.lower() in tok.lower()


def align_value_to_tokens(
    predicted_raw: str | None,
    tokens: list[TextToken],
    field_type: str = "text",
) -> GroundingMatch:
    """Independently align a raw predicted field value to source OCR/PDF token polygons."""
    if not predicted_raw or not str(predicted_raw).strip():
        return GroundingMatch(False, False, None, None, [], "empty_prediction")
    exact_hits = [t for t in tokens if _tokens_match(str(predicted_raw), t.text, field_type)]
    if len(exact_hits) == 1:
        hit = exact_hits[0]
        return GroundingMatch(True, False, hit.page, hit.polygon, [hit.token_id], "unique_token_match")
    if len(exact_hits) > 1:
        return GroundingMatch(True, True, exact_hits[0].page, exact_hits[0].polygon, [h.token_id for h in exact_hits], "ambiguous_multiple_matches")
    return GroundingMatch(False, False, None, None, [], "unsupported_no_token_match")
