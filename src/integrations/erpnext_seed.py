"""Frappe-environment seed scripts for real ERPNext v15 sandbox verification."""

from __future__ import annotations

import json

SEED_COMPANY = "VietPayable Demo Mfg"
SEED_SUPPLIER = "Cong ty TNHH Co khi Tran Minh 078"
SEED_SUPPLIER_TAX_ID = "9999000078"
SEED_ITEM_CODE = "BRG-6205"
SEED_ITEM_NAME = "Vong bi 6205"
SEED_PO_QTY = 100
SEED_PR_QTY = 90
SEED_UNIT_RATE = 150000


def build_dynamic_frappe_seed_script(spec: dict[str, object]) -> str:
    """Build a Frappe seed script matching an arbitrary invoice PO/PR (auto-creates UOMs)."""
    payload_json = json.dumps(spec, ensure_ascii=False)
    return f"""
import json
import frappe
from frappe.core.doctype.user.user import generate_keys
from frappe.desk.page.setup_wizard.setup_wizard import setup_complete

SPEC = json.loads({payload_json!r})
COMPANY = SPEC["company"]
SUPPLIER = SPEC["supplier"]
SUPPLIER_TAX = SPEC["supplier_tax_id"]
PO_DATE = SPEC.get("po_date", "2026-06-10")
PR_DATE = SPEC.get("pr_date", "2026-06-12")

frappe.init(site="vietpayable.localhost")
frappe.connect()
frappe.set_user("Administrator")

if not frappe.db.exists("Company", COMPANY):
    setup_complete({{
        "language": "English", "country": "Vietnam", "timezone": "Asia/Ho_Chi_Minh",
        "currency": "VND", "full_name": "Admin", "email": "admin@example.com",
        "company_name": COMPANY, "company_abbr": "VPD", "chart_of_accounts": "Standard",
        "fy_start_date": "2026-01-01", "fy_end_date": "2026-12-31",
    }})
    frappe.db.commit()

for it in SPEC["items"]:
    uom_name = str(it["uom"])
    if not frappe.db.exists("UOM", uom_name):
        frappe.get_doc({{"doctype": "UOM", "uom_name": uom_name, "enabled": 1}}).insert()

if not frappe.db.exists("Supplier", SUPPLIER):
    sg = frappe.db.get_value("Supplier Group", {{"is_group": 0}}, "name")
    if not sg:
        sg = frappe.get_doc({{"doctype": "Supplier Group", "supplier_group_name": "VietPayable Suppliers", "parent_supplier_group": "All Supplier Groups", "is_group": 0}}).insert().name
    frappe.get_doc({{
        "doctype": "Supplier", "supplier_name": SUPPLIER, "supplier_group": sg,
        "tax_id": SUPPLIER_TAX, "default_currency": "VND",
    }}).insert()

ig = frappe.db.get_value("Item Group", {{"is_group": 0}}, "name")
if not ig:
    ig = frappe.get_doc({{"doctype": "Item Group", "item_group_name": "VietPayable Goods", "parent_item_group": "All Item Groups", "is_group": 0}}).insert().name

for it in SPEC["items"]:
    if not frappe.db.exists("Item", it["sku"]):
        frappe.get_doc({{
            "doctype": "Item", "item_code": it["sku"], "item_name": str(it["name"])[:120],
            "item_group": ig, "stock_uom": it["uom"], "is_stock_item": 1, "is_purchase_item": 1,
        }}).insert()

wh = frappe.db.get_value("Warehouse", {{"company": COMPANY, "is_group": 0}}, "name")
po_items = [{{"item_code": it["sku"], "qty": float(it["qty"]), "rate": float(it["rate"]), "uom": it["uom"], "warehouse": wh, "schedule_date": "2026-12-31"}} for it in SPEC["items"]]
po = frappe.get_doc({{
    "doctype": "Purchase Order", "company": COMPANY, "supplier": SUPPLIER, "currency": "VND",
    "transaction_date": PO_DATE, "schedule_date": "2026-12-31", "items": po_items,
}}).insert()
po.submit()

pr_items = [
    {{"item_code": it["sku"], "qty": float(it["qty"]), "rate": float(it["rate"]), "uom": it["uom"], "warehouse": wh, "purchase_order": po.name, "purchase_order_item": po.items[idx].name}}
    for idx, it in enumerate(SPEC["items"])
]
pr = frappe.get_doc({{
    "doctype": "Purchase Receipt", "company": COMPANY, "supplier": SUPPLIER, "currency": "VND",
    "posting_date": PR_DATE, "set_posting_time": 1, "items": pr_items,
}}).insert()
pr.submit()

keys = generate_keys("Administrator")
api_key = frappe.db.get_value("User", "Administrator", "api_key")
frappe.db.commit()

print("SEED_RESULT=" + json.dumps({{
    "company": COMPANY, "supplier": SUPPLIER, "supplier_tax_id": SUPPLIER_TAX,
    "warehouse": wh, "po": po.name, "pr": pr.name,
    "items": [
        {{"sku": it["sku"], "uom": it["uom"], "qty": str(it["qty"]), "rate": str(it["rate"]), "po_detail": po.items[idx].name, "pr_detail": pr.items[idx].name}}
        for idx, it in enumerate(SPEC["items"])
    ],
    "api_key": api_key, "api_secret": keys["api_secret"],
}}, ensure_ascii=False))
"""


FRAPPE_SEED_SCRIPT = build_dynamic_frappe_seed_script({
    "company": SEED_COMPANY,
    "supplier": SEED_SUPPLIER,
    "supplier_tax_id": SEED_SUPPLIER_TAX_ID,
    "items": [{"sku": SEED_ITEM_CODE, "name": SEED_ITEM_NAME, "uom": "Nos", "qty": SEED_PO_QTY, "rate": SEED_UNIT_RATE}],
})
