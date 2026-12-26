-- Add independent evidence, reliability metadata, original-vs-corrected history, reject fields, and PO/GR tables.

ALTER TABLE invoices
    ADD COLUMN IF NOT EXISTS original_extracted_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS evidence_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS match_status TEXT NOT NULL DEFAULT 'pending_po',
    ADD COLUMN IF NOT EXISTS reliability_score DOUBLE PRECISION,
    ADD COLUMN IF NOT EXISTS reliability_kind TEXT,
    ADD COLUMN IF NOT EXISTS rejected_by TEXT,
    ADD COLUMN IF NOT EXISTS rejected_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS rejection_reason TEXT;

CREATE INDEX IF NOT EXISTS idx_invoices_dup_key
    ON invoices (seller_tax_id, invoice_series, invoice_number)
    WHERE invoice_number IS NOT NULL AND seller_tax_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS purchase_orders (
    id BIGSERIAL PRIMARY KEY,
    po_number TEXT NOT NULL,
    po_line_id TEXT NOT NULL,
    supplier_tax_id TEXT NOT NULL,
    supplier_name TEXT NOT NULL DEFAULT '',
    sku TEXT NOT NULL,
    uom TEXT NOT NULL,
    ordered_qty NUMERIC(18, 3) NOT NULL CHECK (ordered_qty >= 0),
    unit_price NUMERIC(20, 2) NOT NULL CHECK (unit_price >= 0),
    already_billed_qty NUMERIC(18, 3) NOT NULL DEFAULT 0 CHECK (already_billed_qty >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (po_number, po_line_id)
);

CREATE TABLE IF NOT EXISTS goods_receipts (
    id BIGSERIAL PRIMARY KEY,
    gr_number TEXT NOT NULL,
    po_number TEXT NOT NULL,
    po_line_id TEXT NOT NULL,
    sku TEXT NOT NULL,
    uom TEXT NOT NULL,
    received_qty NUMERIC(18, 3) NOT NULL CHECK (received_qty >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (gr_number, po_line_id)
);
