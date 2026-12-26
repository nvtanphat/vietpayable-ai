export interface InvoiceRow {
  id: number;
  document_id: string;
  filename: string;
  route: string;
  status: string;
  version: number;
  invoice_number: string | null;
  seller_tax_id: string | null;
  seller_name: string | null;
  po_reference: string | null;
  total_amount: string | null;
  auto_ready: boolean;
  match_status: string;
  reliability_score: number | null;
  reliability_kind: string | null;
  reason_codes: string[];
  erp_draft_id: string | null;
  created_at: string;
}

export interface InvoiceQuery {
  q?: string;
  status?: string;
  route?: string;
  exception?: string;
  sort?: string;
  limit?: number;
  offset?: number;
}

export interface EvidenceEntry {
  field: string;
  status: string;
  supported: boolean;
  source_kind: string;
  page: number | null;
  polygon: number[][] | null;
  xml_path: string | null;
  token_ids: string[];
  confidence: number | null;
  reason: string;
}

export interface MatchLineDetail {
  invoice_line_id: string;
  po_line_id: string | null;
  matched_sku: string | null;
  eligible_qty: string;
  billed_qty: string;
  qty_variance: string;
  price_variance: string;
  reason_codes: string[];
}

export interface AuditEvent {
  id: number;
  actor: string;
  action: string;
  reason: string | null;
  old_value_json: Record<string, unknown> | null;
  new_value_json: Record<string, unknown> | null;
  created_at: string;
}

export interface LineItemEdit {
  row_id: string;
  sku: string;
  description: string;
  uom: string;
  quantity: string;
  unit_price: string;
  line_amount: string;
  vat_rate: string;
}

export interface InvoiceDetail {
  invoice: InvoiceRow & {
    invoice_series: string | null;
    invoice_date: string | null;
    buyer_tax_id: string | null;
    currency: string;
    subtotal_amount: string | null;
    total_tax_amount: string | null;
    calibration_prob: number | null;
    rejected_by: string | null;
    rejected_at: string | null;
    rejection_reason: string | null;
    page_count?: number;
    preview_scale?: number;
    evidence_json?: Record<string, EvidenceEntry>;
    original_extracted_json?: Record<string, { raw?: string; normalized?: string | number | null }>;
    match_json?: {
      status?: string;
      po_numbers?: string[];
      po_lines_found?: number;
      gr_lines_found?: number;
      reason_codes?: string[];
      lines?: MatchLineDetail[];
    };
    extracted_json: {
      line_items?: Array<Record<string, { raw?: string; normalized?: string | number | null }>>;
      [key: string]: unknown;
    };
  };
  audit_events: AuditEvent[];
}

export interface AuthSession {
  access_token: string;
  username: string;
  role: "reviewer" | "approver";
}

export interface PurchaseOrderRow {
  id: number;
  po_number: string;
  po_line_id: string;
  supplier_tax_id: string;
  supplier_name: string;
  sku: string;
  uom: string;
  ordered_qty: string;
  unit_price: string;
  already_billed_qty: string;
  created_at: string;
}

export interface GoodsReceiptRow {
  id: number;
  gr_number: string;
  po_number: string;
  po_line_id: string;
  sku: string;
  uom: string;
  received_qty: string;
  created_at: string;
}

export interface SupplierRow {
  tax_id: string;
  name: string;
  po_count: number;
  invoice_count: number;
  total_invoiced: string;
}

export interface GlobalAuditRow {
  id: number;
  invoice_id: number;
  document_id: string;
  actor: string;
  action: string;
  reason: string | null;
  created_at: string;
}

export interface OverviewSummary {
  total_invoices: number;
  total_amount: string;
  pending_amount: string;
  po_count: number;
  gr_count: number;
  by_status: Record<string, number>;
  by_match_status: Record<string, number>;
  recent_invoices: Array<{
    id: number;
    document_id: string;
    seller_name: string | null;
    invoice_number: string | null;
    total_amount: string | null;
    status: string;
    match_status: string;
    created_at: string;
  }>;
  recent_events: GlobalAuditRow[];
}
