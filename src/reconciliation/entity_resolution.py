"""Entity resolution for Vietnamese suppliers and SKUs with attribute gating."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from domain.config import load_yaml
from domain.values import normalize_identifier, normalize_text_nfc, normalize_uom, strip_diacritics

_MODEL_TOKEN_RE = re.compile(r"\b(?=[A-Za-z0-9-]*\d)[A-Za-z0-9-]{3,}\b")


@dataclass(frozen=True)
class CatalogItem:
    sku: str
    name: str
    uom: str
    model_code: str = ""
    pack_size: str = ""
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class ResolutionCandidate:
    sku: str
    score: float
    attribute_match: bool
    reason: str


@dataclass(frozen=True)
class ResolutionResult:
    matched_sku: str | None
    auto_matched: bool
    abstained: bool
    candidates: list[ResolutionCandidate] = field(default_factory=list)
    reason: str = ""


def _fold(text: str) -> str:
    return strip_diacritics(normalize_text_nfc(text)).lower()


def _extract_model_tokens(text: str) -> set[str]:
    return {tok.lower() for tok in _MODEL_TOKEN_RE.findall(text)}


def _attributes_compatible(raw_desc: str, raw_uom: str | None, item: CatalogItem) -> bool:
    if raw_uom and normalize_uom(raw_uom) != normalize_uom(item.uom):
        return False
    desc_tokens = _extract_model_tokens(_fold(raw_desc))
    if item.model_code:
        mc = item.model_code.lower()
        if desc_tokens and mc not in desc_tokens:
            return False
    return True


def resolve_sku(
    description: str,
    raw_sku: str | None,
    raw_uom: str | None,
    catalog: list[CatalogItem],
) -> ResolutionResult:
    """Resolve SKU deterministically: exact code first, then attribute-gated fuzzy rank."""
    cfg = load_yaml("configs/matching_policy.yaml")["entity_resolution"]
    min_score = float(cfg["fuzzy_candidate_threshold"])
    top_k = int(cfg["top_k_candidates"])
    reject_mismatch = bool(cfg["reject_attribute_mismatch"])

    if raw_sku:
        norm_code = normalize_identifier(raw_sku).upper()
        for item in catalog:
            if item.sku.upper() == norm_code:
                uom_ok = not raw_uom or normalize_uom(raw_uom) == normalize_uom(item.uom)
                if uom_ok:
                    cand = ResolutionCandidate(item.sku, 1.0, True, "exact_sku_and_uom")
                    return ResolutionResult(item.sku, True, False, [cand], "exact_sku_and_uom")
                cand = ResolutionCandidate(item.sku, 1.0, False, "exact_sku_uom_mismatch")
                return ResolutionResult(None, False, True, [cand], "uom_mismatch")

    q = _fold(description)
    scored: list[ResolutionCandidate] = []
    for item in catalog:
        names = (item.name, *item.aliases)
        best = max(SequenceMatcher(None, q, _fold(n)).ratio() for n in names)
        if best < min_score:
            continue
        attr_ok = _attributes_compatible(description, raw_uom, item)
        if reject_mismatch and not attr_ok:
            continue
        scored.append(ResolutionCandidate(item.sku, round(best, 4), attr_ok, "lexical_candidate"))
    scored.sort(key=lambda c: c.score, reverse=True)
    top = scored[:top_k]
    if not top:
        return ResolutionResult(None, False, True, [], "no_compatible_candidate")
    # Never auto-match purely on fuzzy semantic similarity without exact SKU.
    return ResolutionResult(top[0].sku, False, True, top, "fuzzy_requires_review")
