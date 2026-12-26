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

export function formatVnd(raw: string | number | null | undefined): string {
  if (raw === null || raw === undefined || String(raw).trim() === "") return "—";
  const text = String(raw).trim();
  const neg = text.startsWith("-");
  const clean = neg ? text.slice(1) : text;
  const [intPart] = clean.split(".");
  const grouped = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  return `${neg ? "-" : ""}${grouped} ₫`;
}

export async function fetchPurchaseOrders(token: string): Promise<PurchaseOrderRow[]> {
  const resp = await fetch("/api/procurement/pos", { headers: authHeaders(token) });
  if (!resp.ok) throw new Error(await readErrorMessage(resp, "Không tải được đơn mua hàng"));
  return resp.json();
}

export async function fetchReasonCodes(): Promise<string[]> {
  const resp = await fetch("/api/health");
  if (!resp.ok) return [];
  const data = (await resp.json()) as { extra?: { reason_codes?: string[] } };
  return Array.isArray(data.extra?.reason_codes) ? data.extra.reason_codes : [];
}

function authHeaders(token: string): Record<string, string> {
  return { Authorization: `Bearer ${token}` };
}

async function readErrorMessage(resp: Response, fallback = "Request failed"): Promise<string> {
  const raw = await resp.text();
  if (!raw) return fallback;
  try {
    const parsed = JSON.parse(raw) as { detail?: unknown };
    if (typeof parsed.detail === "string") return parsed.detail;
  } catch {
    // Non-JSON body; show verbatim response.
  }
  return raw;
}

export async function loginUser(username: string, password: string): Promise<AuthSession> {
  const resp = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  if (!resp.ok) throw new Error(await readErrorMessage(resp, "Sign-in failed"));
  return resp.json();
}

export async function fetchInvoices(token: string, query: InvoiceQuery = {}): Promise<InvoiceRow[]> {
  const qs = new URLSearchParams();
  if (query.q?.trim()) qs.set("q", query.q.trim());
  if (query.status) qs.set("status", query.status);
  if (query.route) qs.set("route", query.route);
  if (query.exception) qs.set("exception", query.exception);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const resp = await fetch(`/api/invoices${suffix}`, { headers: authHeaders(token) });
  if (!resp.ok) throw new Error(await readErrorMessage(resp, "Failed to load invoices"));
  return resp.json();
}

export async function uploadInvoiceFile(token: string, file: File): Promise<{ id: number; document_id: string }> {
  const body = new FormData();
  body.append("file", file);
  const resp = await fetch("/api/invoices/upload", { method: "POST", headers: authHeaders(token), body });
  if (!resp.ok) throw new Error(await readErrorMessage(resp));
  return resp.json();
}

export async function fetchInvoiceDetail(token: string, id: number): Promise<InvoiceDetail> {
  const resp = await fetch(`/api/invoices/${id}`, { headers: authHeaders(token) });
  if (!resp.ok) throw new Error(await readErrorMessage(resp, "Failed to load invoice details"));
  return resp.json();
}

export async function retryInvoice(token: string, id: number): Promise<void> {
  const resp = await fetch(`/api/invoices/${id}/retry`, { method: "POST", headers: authHeaders(token) });
  if (!resp.ok) throw new Error(await readErrorMessage(resp));
}

export async function saveCorrections(
  token: string,
  id: number,
  expectedVersion: number,
  reason: string,
  updates: Record<string, string | null>
): Promise<void> {
  const resp = await fetch(`/api/invoices/${id}/fields`, {
    method: "PATCH",
    headers: { ...authHeaders(token), "Content-Type": "application/json" },
    body: JSON.stringify({ expected_version: expectedVersion, reason, updates }),
  });
  if (!resp.ok) throw new Error(await readErrorMessage(resp));
}

export async function approveInvoice(token: string, id: number, expectedVersion: number): Promise<void> {
  const resp = await fetch(`/api/invoices/${id}/approve`, {
    method: "POST",
    headers: { ...authHeaders(token), "Content-Type": "application/json" },
    body: JSON.stringify({ expected_version: expectedVersion, reason: "Approved in Invoice Review" }),
  });
  if (!resp.ok) throw new Error(await readErrorMessage(resp));
}

export async function rejectInvoice(token: string, id: number, expectedVersion: number, reason: string): Promise<void> {
  const resp = await fetch(`/api/invoices/${id}/reject`, {
    method: "POST",
    headers: { ...authHeaders(token), "Content-Type": "application/json" },
    body: JSON.stringify({ expected_version: expectedVersion, reason }),
  });
  if (!resp.ok) throw new Error(await readErrorMessage(resp));
}

export async function createErpDraft(token: string, id: number): Promise<{ erp_draft_id: string }> {
  const resp = await fetch(`/api/invoices/${id}/create-erp-draft`, { method: "POST", headers: authHeaders(token) });
  if (!resp.ok) throw new Error(await readErrorMessage(resp));
  return resp.json();
}

export async function downloadExport(token: string, id: number, fmt: "json" | "xlsx", docId: string): Promise<void> {
  const resp = await fetch(`/api/invoices/${id}/export?fmt=${fmt}`, { headers: authHeaders(token) });
  if (!resp.ok) throw new Error(await readErrorMessage(resp));
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${docId}.${fmt}`;
  a.click();
  URL.revokeObjectURL(url);
}
