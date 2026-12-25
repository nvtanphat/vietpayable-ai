"""Effective-dated VAT rule resolver driven by configs/tax_rules.yaml."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from domain.config import load_yaml


@dataclass(frozen=True)
class VatRuleDecision:
    rule_id: str | None
    rate: Decimal | None
    excluded_from_relief: bool
    requires_review: bool
    reason: str


def _in_interval(target: date, start_str: str, end_str: str | None) -> bool:
    start = date.fromisoformat(start_str)
    if target < start:
        return False
    return not (end_str is not None and target > date.fromisoformat(end_str))


def _load_tax_config() -> dict[str, Any]:
    return load_yaml("configs/tax_rules.yaml")


def supported_xml_versions() -> set[str]:
    cfg = _load_tax_config()
    return {str(entry["version"]) for entry in cfg.get("supported_xml_versions", [])}


def rounding_policy() -> tuple[Decimal, Decimal, Decimal]:
    cfg = _load_tax_config()["rounding"]
    return (
        Decimal(str(cfg["money_quantum"])),
        Decimal(str(cfg["unit_price_quantum"])),
        Decimal(str(cfg["quantity_quantum"])),
    )


def resolve_vat_rate(invoice_date: date, category: str) -> VatRuleDecision:
    """Resolve effective-dated VAT rate; unknown or unverified rules route to review."""
    cfg = _load_tax_config()
    legal_pending = cfg.get("legal_status") != "verified"
    rules = cfg.get("vat_rate_rules", [])
    excluded = False
    for rule in rules:
        if not _in_interval(invoice_date, str(rule["effective_from"]), rule.get("effective_to")):
            continue
        if category in rule.get("exclusions", []):
            excluded = True
            continue
        if category in rule.get("categories", []):
            review = legal_pending or rule.get("verification_status") != "verified"
            return VatRuleDecision(
                rule_id=str(rule["rule_id"]),
                rate=Decimal(str(rule["rate"])),
                excluded_from_relief=excluded,
                requires_review=review,
                reason="matched_rule_pending_legal_verification" if review else "matched_verified_rule",
            )
    if excluded:
        return VatRuleDecision(
            rule_id="vn_standard_vat_10",
            rate=Decimal("0.10"),
            excluded_from_relief=True,
            requires_review=True,
            reason="category_excluded_from_relief",
        )
    return VatRuleDecision(
        rule_id=None,
        rate=None,
        excluded_from_relief=False,
        requires_review=True,
        reason="unknown_category_or_effective_date",
    )
