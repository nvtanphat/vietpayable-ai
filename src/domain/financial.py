"""Deterministic financial arithmetic verification (never mutates printed totals)."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from domain.config import load_yaml
from domain.contracts import InvoiceDocument
from domain.tax_rules import rounding_policy
from domain.values import round_decimal


@dataclass(frozen=True)
class FinancialCheckResult:
    valid: bool
    computed_subtotal: Decimal
    computed_tax: Decimal
    computed_total: Decimal
    printed_subtotal: Decimal | None
    printed_tax: Decimal | None
    printed_total: Decimal | None
    flags: list[str] = field(default_factory=list)


def _as_decimal(val: object) -> Decimal | None:
    if isinstance(val, Decimal):
        return val
    if val is None:
        return None
    return Decimal(str(val))


def verify_invoice_arithmetic(doc: InvoiceDocument) -> FinancialCheckResult:
    """Recompute line/tax/total amounts independently using Decimal arithmetic."""
    money_q, _, _ = rounding_policy()
    policy = load_yaml("configs/matching_policy.yaml")["matching"]
    line_tol = Decimal(str(policy["line_amount_tolerance_abs"]))
    total_tol = Decimal(str(policy["invoice_total_tolerance_abs"]))

    subtotal = Decimal("0")
    tax_total = Decimal("0")
    flags: list[str] = []
    for item in doc.line_items:
        qty = _as_decimal(item.quantity.normalized)
        price = _as_decimal(item.unit_price.normalized)
        printed_line = _as_decimal(item.line_amount.normalized)
        disc_rate = _as_decimal(item.discount_rate.normalized) or Decimal("0")
        disc_amt = _as_decimal(item.discount_amount.normalized) or Decimal("0")
        vat_rate = _as_decimal(item.vat_rate.normalized) or Decimal("0")
        if qty is None or price is None or printed_line is None:
            flags.append(f"LINE_MISSING_NUMERIC:{item.row_id}")
            continue
        gross = qty * price
        computed_disc = disc_amt if disc_amt > 0 else gross * disc_rate
        expected_line = round_decimal(gross - computed_disc, money_q)
        if abs(expected_line - printed_line) > line_tol:
            flags.append(f"LINE_ARITHMETIC_MISMATCH:{item.row_id}")
        subtotal += expected_line
        tax_total += round_decimal(expected_line * vat_rate, money_q)

    computed_total = subtotal + tax_total
    p_sub = _as_decimal(doc.subtotal_amount.normalized)
    p_tax = _as_decimal(doc.total_tax_amount.normalized)
    p_tot = _as_decimal(doc.total_amount.normalized)
    if p_sub is not None and abs(subtotal - p_sub) > total_tol:
        flags.append("SUBTOTAL_MISMATCH")
    if p_tax is not None and abs(tax_total - p_tax) > total_tol:
        flags.append("TAX_TOTAL_MISMATCH")
    if p_tot is None or abs(computed_total - p_tot) > total_tol:
        flags.append("GRAND_TOTAL_MISMATCH")

    return FinancialCheckResult(
        valid=len(flags) == 0,
        computed_subtotal=subtotal,
        computed_tax=tax_total,
        computed_total=computed_total,
        printed_subtotal=p_sub,
        printed_tax=p_tax,
        printed_total=p_tot,
        flags=flags,
    )
