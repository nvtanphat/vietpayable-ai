export interface InvoiceRow {
  id: number;
  document_id: string;
  filename: string;
  route: string;
  status: string;
  version: number;
  invoice_number: string | null;
  seller_tax_id: string | null;
  total_amount: string | null;
  auto_ready: boolean;
  reason_codes: string[];
  erp_draft_id: string | null;
  created_at: string;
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
    seller_name: string | null;
    buyer_tax_id: string | null;
    po_reference: string | null;
    currency: string;
    subtotal_amount: string | null;
    total_tax_amount: string | null;
    calibration_prob: number | null;
    page_count?: number;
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

function authHeaders(token: string): Record<string, string> {
  return { Authorization: `Bearer ${token}` };
}

async function readErrorMessage(resp: Response, fallback = "Yêu cầu thất bại"): Promise<string> {
  const raw = await resp.text();
  if (!raw) return fallback;
  try {
    const parsed = JSON.parse(raw) as { detail?: unknown };
    if (typeof parsed.detail === "string") return parsed.detail;
  } catch {
    // Non-JSON error body; display verbatim text.
  }
  return raw;
}

export async function loginUser(username: string, password: string): Promise<AuthSession> {
  const resp = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  if (!resp.ok) throw new Error(await readErrorMessage(resp, "Đăng nhập thất bại"));
  return resp.json();
}

export async function fetchInvoices(token: string): Promise<InvoiceRow[]> {
  const resp = await fetch("/api/invoices", { headers: authHeaders(token) });
  if (!resp.ok) throw new Error("Không tải được danh sách hóa đơn");
  return resp.json();
}

export async function uploadInvoiceFile(token: string, file: File): Promise<{ id: number; document_id: string }> {
  const body = new FormData();
  body.append("file", file);
  const resp = await fetch("/api/invoices/upload", {
    method: "POST",
    headers: authHeaders(token),
    body,
  });
  if (!resp.ok) throw new Error(await readErrorMessage(resp));
  return resp.json();
}

export async function fetchInvoiceDetail(token: string, id: number): Promise<InvoiceDetail> {
  const resp = await fetch(`/api/invoices/${id}`, { headers: authHeaders(token) });
  if (!resp.ok) throw new Error("Không tải được chi tiết hóa đơn");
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
    body: JSON.stringify({ expected_version: expectedVersion, reason: "Approved in Review Workspace" }),
  });
  if (!resp.ok) throw new Error(await readErrorMessage(resp));
}

export async function createErpDraft(token: string, id: number): Promise<{ erp_draft_id: string }> {
  const resp = await fetch(`/api/invoices/${id}/create-erp-draft`, {
    method: "POST",
    headers: authHeaders(token),
  });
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
