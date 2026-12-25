"""Frappe-environment seed script for real ERPNext v15 sandbox verification."""

from __future__ import annotations

SEED_COMPANY = "VietPayable Demo Mfg"
SEED_SUPPLIER = "Cong ty TNHH Co khi Tran Minh 078"
SEED_SUPPLIER_TAX_ID = "9999000078"
SEED_ITEM_CODE = "BRG-6205"
SEED_ITEM_NAME = "Vong bi 6205"
SEED_PO_QTY = 100
SEED_PR_QTY = 90
SEED_UNIT_RATE = 150000

FRAPPE_SEED_SCRIPT = """
import json
import frappe
from frappe.core.doctype.user.user import generate_keys
from frappe.desk.page.setup_wizard.setup_wizard import setup_complete

COMPANY = "VietPayable Demo Mfg"
SUPPLIER = "Cong ty TNHH Co khi Tran Minh 078"
ITEM = "BRG-6205"

frappe.init(site="vietpayable.localhost")
frappe.connect()
frappe.set_user("Administrator")

if not frappe.db.exists("Company", COMPANY):
    setup_complete({
        "language": "English",
        "country": "Vietnam",
        "timezone": "Asia/Ho_Chi_Minh",
        "currency": "VND",
        "full_name": "Admin",
        "email": "admin@example.com",
        "company_name": COMPANY,
        "company_abbr": "VPD",
        "chart_of_accounts": "Standard",
        "fy_start_date": "2026-01-01",
        "fy_end_date": "2026-12-31",
    })
    frappe.db.commit()

if not frappe.db.exists("Supplier", SUPPLIER):
    sg = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name")
    if not sg:
        sg = frappe.get_doc({"doctype": "Supplier Group", "supplier_group_name": "VietPayable Suppliers", "parent_supplier_group": "All Supplier Groups", "is_group": 0}).insert().name
    frappe.get_doc({
        "doctype": "Supplier",
        "supplier_name": SUPPLIER,
        "supplier_group": sg,
        "tax_id": "9999000078",
        "default_currency": "VND",
    }).insert()

if not frappe.db.exists("Item", ITEM):
    ig = frappe.db.get_value("Item Group", {"is_group": 0}, "name")
    if not ig:
        ig = frappe.get_doc({"doctype": "Item Group", "item_group_name": "VietPayable Goods", "parent_item_group": "All Item Groups", "is_group": 0}).insert().name
    frappe.get_doc({
        "doctype": "Item",
        "item_code": ITEM,
        "item_name": "Vong bi 6205",
        "item_group": ig,
        "stock_uom": "Nos",
        "is_stock_item": 1,
        "is_purchase_item": 1,
    }).insert()

wh = frappe.db.get_value("Warehouse", {"company": COMPANY, "is_group": 0}, "name")
po = frappe.get_doc({
    "doctype": "Purchase Order",
    "company": COMPANY,
    "supplier": SUPPLIER,
    "currency": "VND",
    "transaction_date": "2026-06-10",
    "schedule_date": "2026-06-30",
    "items": [{"item_code": ITEM, "qty": 100, "rate": 150000, "warehouse": wh, "schedule_date": "2026-06-30"}],
}).insert()
po.submit()

pr = frappe.get_doc({
    "doctype": "Purchase Receipt",
    "company": COMPANY,
    "supplier": SUPPLIER,
    "currency": "VND",
    "posting_date": "2026-06-12",
    "set_posting_time": 1,
    "items": [{
        "item_code": ITEM,
        "qty": 90,
        "rate": 150000,
        "warehouse": wh,
        "purchase_order": po.name,
        "purchase_order_item": po.items[0].name,
    }],
}).insert()
pr.submit()

keys = generate_keys("Administrator")
api_key = frappe.db.get_value("User", "Administrator", "api_key")
frappe.db.commit()

print("SEED_RESULT=" + json.dumps({
    "company": COMPANY,
    "supplier": SUPPLIER,
    "item_code": ITEM,
    "warehouse": wh,
    "po": po.name,
    "po_detail": po.items[0].name,
    "pr": pr.name,
    "pr_detail": pr.items[0].name,
    "api_key": api_key,
    "api_secret": keys["api_secret"],
}))
"""
