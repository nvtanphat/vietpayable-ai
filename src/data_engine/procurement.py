"""Transaction-driven synthetic procurement ledger generator."""

from __future__ import annotations

import random
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from domain.config import load_yaml
from domain.tax_rules import rounding_policy
from domain.values import round_decimal

_SURNAMES = ("Nguyễn", "Trần", "Lê", "Phạm", "Hoàng", "Huỳnh", "Phan", "Vũ", "Đặng", "Bùi")
_INDUSTRIES = ("Cơ khí", "Thiết bị điện", "Vật tư công nghiệp", "Bao bì", "Hóa chất kỹ thuật", "Phụ tùng")
_ITEMS = (
    ("Vòng bi công nghiệp", "cai", "150000", "BRG"),
    ("Dây cáp đồng bọc PVC", "m", "28500", "CBL"),
    ("Bu lông inox 304 M12", "hop", "185000", "BLT"),
    ("Van bi đồng DN25", "cai", "240000", "VLV"),
    ("Dầu thủy lực ISO 46", "lit", "68000", "OIL"),
    ("Băng keo đóng thùng", "thung", "420000", "TPE"),
    ("Bộ khởi động từ 18A", "bo", "560000", "CTR"),
    ("Thép tấm SS400 3mm", "kg", "24500", "STL"),
    ("Cảm biến tiệm cận M18", "cai", "310000", "SNS"),
    ("Lọc gió máy nén khí", "cai", "490000", "FLT"),
)
_SCENARIOS = (
    "matched", "matched", "matched", "matched", "matched",
    "partial_receipt", "partial_invoice", "multi_receipt_po",
    "overbilling", "price_mismatch", "supplier_mismatch",
    "unknown_sku", "uom_mismatch", "duplicate_invoice",
    "missing_po", "waiting_receipt", "amount_mismatch",
    "adjustment", "cancellation",
)


@dataclass(frozen=True)
class SupplierRecord:
    supplier_id: str
    tax_id: str
    name: str
    address: str
    bank_account: str


@dataclass(frozen=True)
class SkuRecord:
    sku: str
    name: str
    model_code: str
    uom: str
    unit_price: str
    category: str
    aliases: list[str]


def _fictional_tax_id(idx: int) -> str:
    # Clearly fictional prefix 9999xxxxxx so synthetic MSTs cannot impersonate real entities.
    return f"9999{idx:06d}"


def generate_suppliers(count: int, rng: random.Random) -> list[SupplierRecord]:
    cities = ("Hà Nội", "TP. Hồ Chí Minh", "Đà Nẵng", "Bình Dương", "Đồng Nai", "Hải Phòng")
    suppliers: list[SupplierRecord] = []
    for i in range(1, count + 1):
        ind = _INDUSTRIES[i % len(_INDUSTRIES)]
        city = rng.choice(cities)
        surname = rng.choice(_SURNAMES)
        suppliers.append(SupplierRecord(
            supplier_id=f"SUP-{i:04d}",
            tax_id=_fictional_tax_id(i),
            name=f"Công ty TNHH {ind} {surname} Minh {i:03d} (MẪU)",
            address=f"Số {10 + (i * 7) % 240} Đường Mẫu {i % 30 + 1}, {city}",
            bank_account=f"00{i:010d}",
        ))
    return suppliers


def generate_skus(count: int, rng: random.Random) -> list[SkuRecord]:
    skus: list[SkuRecord] = []
    for i in range(1, count + 1):
        base_name, uom, base_price, prefix = _ITEMS[i % len(_ITEMS)]
        model = f"{prefix}-{1000 + i}"
        factor = Decimal(str(rng.uniform(0.65, 1.85))).quantize(Decimal("0.01"))
        price = round_decimal(Decimal(base_price) * factor, Decimal("100"))
        cat = "excluded_from_relief" if prefix == "STL" else "eligible_relief_goods"
        skus.append(SkuRecord(
            sku=f"{prefix}-{i:04d}",
            name=f"{base_name} {model}",
            model_code=model,
            uom=uom,
            unit_price=str(price),
            category=cat,
            aliases=[f"{base_name.lower()} {model.lower()}", f"{prefix} {i:04d}"],
        ))
    return skus


def _build_po_lines(tx_idx: int, skus: list[SkuRecord], rng: random.Random) -> list[dict[str, Any]]:
    n_lines = rng.randint(1, 6)
    picked = rng.sample(skus, n_lines)
    lines: list[dict[str, Any]] = []
    for li, sku in enumerate(picked, start=1):
        qty = Decimal(str(rng.choice([5, 10, 12.5, 20, 25, 50, 100])))
        price = Decimal(sku.unit_price)
        lines.append({
            "po_line_id": f"PO-{tx_idx:05d}-{li}",
            "sku": sku.sku,
            "name": sku.name,
            "model_code": sku.model_code,
            "uom": sku.uom,
            "category": sku.category,
            "ordered_qty": str(qty),
            "unit_price": str(price),
        })
    return lines


def _build_receipts(tx_idx: int, po_lines: list[dict[str, Any]], scenario: str) -> list[dict[str, Any]]:
    receipts: list[dict[str, Any]] = []
    if scenario == "waiting_receipt":
        return receipts
    if scenario == "multi_receipt_po":
        for part, frac in ((1, Decimal("0.4")), (2, Decimal("0.6"))):
            receipts.append({
                "gr_number": f"GR-{tx_idx:05d}-{part}",
                "po_number": f"PO-{tx_idx:05d}",
                "lines": [
                    {
                        "po_line_id": ln["po_line_id"],
                        "sku": ln["sku"],
                        "uom": ln["uom"],
                        "received_qty": str(round_decimal(Decimal(ln["ordered_qty"]) * frac, Decimal("0.001"))),
                    }
                    for ln in po_lines
                ],
            })
        return receipts
    frac = Decimal("0.8") if scenario in ("partial_receipt", "overbilling") else Decimal("1.0")
    receipts.append({
        "gr_number": f"GR-{tx_idx:05d}-1",
        "po_number": f"PO-{tx_idx:05d}",
        "lines": [
            {
                "po_line_id": ln["po_line_id"],
                "sku": ln["sku"],
                "uom": ln["uom"],
                "received_qty": str(round_decimal(Decimal(ln["ordered_qty"]) * frac, Decimal("0.001"))),
            }
            for ln in po_lines
        ],
    })
    return receipts


def build_procurement_ledger(seed: int | None = None) -> dict[str, Any]:
    """Generate suppliers, SKUs, and 1,000 canonical procurement transactions."""
    cfg = load_yaml("configs/data_generation.yaml")
    actual_seed = int(cfg["seed"] if seed is None else seed)
    rng = random.Random(actual_seed)
    proc = cfg["procurement"]
    suppliers = generate_suppliers(int(proc["suppliers"]), rng)
    skus = generate_skus(int(proc["skus"]), rng)
    money_q, _, _ = rounding_policy()
    base_date = date(2026, 2, 1)

    transactions: list[dict[str, Any]] = []
    for tx_idx in range(1, int(proc["transactions"]) + 1):
        supplier = suppliers[(tx_idx - 1) % len(suppliers)]
        scenario = _SCENARIOS[tx_idx % len(_SCENARIOS)]
        po_date = base_date + timedelta(days=rng.randint(0, 300))
        po_lines = _build_po_lines(tx_idx, skus, rng)
        receipts = _build_receipts(tx_idx, po_lines, scenario)
        po_total = sum(
            (round_decimal(Decimal(ln["ordered_qty"]) * Decimal(ln["unit_price"]), money_q) for ln in po_lines),
            Decimal("0"),
        )
        transactions.append({
            "transaction_id": f"TX-{tx_idx:05d}",
            "po_number": f"PO-{tx_idx:05d}",
            "po_date": po_date.isoformat(),
            "warehouse": f"WH-{(tx_idx % int(proc['warehouses'])) + 1:02d}",
            "supplier_id": supplier.supplier_id,
            "supplier_tax_id": supplier.tax_id,
            "supplier_name": supplier.name,
            "supplier_address": supplier.address,
            "scenario": scenario,
            "po_lines": po_lines,
            "goods_receipts": receipts,
            "po_subtotal": str(po_total),
        })

    return {
        "schema_version": "1.0.0",
        "seed": actual_seed,
        "track": cfg["track"],
        "suppliers": [asdict(s) for s in suppliers],
        "skus": [asdict(s) for s in skus],
        "transactions": transactions,
    }
