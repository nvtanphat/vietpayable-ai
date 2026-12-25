-- Initial PostgreSQL schema for VietPayable AI (single-tenant AP workflow)

CREATE TABLE IF NOT EXISTS users (
    id BIGSERIAL PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('reviewer', 'approver')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS invoices (
    id BIGSERIAL PRIMARY KEY,
    document_id TEXT NOT NULL UNIQUE,
    content_sha256 TEXT NOT NULL UNIQUE,
    storage_key TEXT NOT NULL,
    filename TEXT NOT NULL,
    route TEXT NOT NULL CHECK (route IN ('xml', 'digital_pdf', 'scan', 'photo')),
    status TEXT NOT NULL DEFAULT 'uploaded',
    version INTEGER NOT NULL DEFAULT 1,
    invoice_series TEXT,
    invoice_number TEXT,
    invoice_date TEXT,
    seller_tax_id TEXT,
    seller_name TEXT,
    buyer_tax_id TEXT,
    po_reference TEXT,
    currency TEXT NOT NULL DEFAULT 'VND',
    subtotal_amount NUMERIC(20, 2),
    total_tax_amount NUMERIC(20, 2),
    total_amount NUMERIC(20, 2),
    extracted_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    match_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    reason_codes_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    calibration_prob DOUBLE PRECISION,
    auto_ready BOOLEAN NOT NULL DEFAULT FALSE,
    erp_draft_id TEXT,
    erp_snapshot_sha256 TEXT,
    approved_by TEXT,
    approved_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS audit_events (
    id BIGSERIAL PRIMARY KEY,
    invoice_id BIGINT REFERENCES invoices(id) ON DELETE CASCADE,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    reason TEXT,
    old_value_json JSONB,
    new_value_json JSONB,
    model_version TEXT,
    schema_version TEXT,
    policy_version TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS jobs (
    id BIGSERIAL PRIMARY KEY,
    invoice_id BIGINT NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    job_type TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('queued', 'leased', 'done', 'failed', 'dead_letter')),
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    lease_owner TEXT,
    lease_expires_at TIMESTAMPTZ,
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_jobs_claim ON jobs (status, lease_expires_at, id);

CREATE TABLE IF NOT EXISTS outbox_events (
    id BIGSERIAL PRIMARY KEY,
    event_type TEXT NOT NULL,
    aggregate_id TEXT NOT NULL,
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    published_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS po_reservations (
    id BIGSERIAL PRIMARY KEY,
    po_number TEXT NOT NULL,
    po_line_id TEXT NOT NULL,
    invoice_id BIGINT NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    reserved_qty NUMERIC(18, 3) NOT NULL CHECK (reserved_qty >= 0),
    status TEXT NOT NULL CHECK (status IN ('active', 'released')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (po_line_id, invoice_id)
);

CREATE INDEX IF NOT EXISTS idx_po_res_line_active ON po_reservations (po_line_id, status);
