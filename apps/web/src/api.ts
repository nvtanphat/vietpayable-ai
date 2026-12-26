import { formatVndExact } from "./decimal";
import type {
  AuthSession,
  GlobalAuditRow,
  GoodsReceiptRow,
  InvoiceDetail,
  InvoiceQuery,
  InvoiceRow,
  LineItemEdit,
  OverviewSummary,
  PurchaseOrderRow,
  SupplierRow,
} from "./types";

export type {
  AuditEvent,
  AuthSession,
  EvidenceEntry,
  GlobalAuditRow,
  GoodsReceiptRow,
  InvoiceDetail,
  InvoiceQuery,
  InvoiceRow,
  LineItemEdit,
  MatchLineDetail,
  OverviewSummary,
  PurchaseOrderRow,
  SupplierRow,
} from "./types";

export function formatVnd(raw: string | number | null | undefined): string {
  return formatVndExact(raw);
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
    // Non-JSON body; show verbatim response.
  }
  return raw;
}

export async function fetchHealthPolicy(): Promise<{ reasonCodes: string[]; blockingApprovalCodes: string[] }> {
  const resp = await fetch("/api/health");
  if (!resp.ok) return { reasonCodes: [], blockingApprovalCodes: [] };
  const data = (await resp.json()) as {
    extra?: { reason_codes?: string[]; blocking_approval_codes?: string[] };
  };
  return {
    reasonCodes: Array.isArray(data.extra?.reason_codes) ? data.extra.reason_codes : [],
    blockingApprovalCodes: Array.isArray(data.extra?.blocking_approval_codes)
      ? data.extra.blocking_approval_codes
      : [],
  };
}

export async function fetchReasonCodes(): Promise<string[]> {
  return (await fetchHealthPolicy()).reasonCodes;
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

export async function fetchInvoices(token: string, query: InvoiceQuery = {}): Promise<InvoiceRow[]> {
  const qs = new URLSearchParams();
  if (query.q?.trim()) qs.set("q", query.q.trim());
  if (query.status) qs.set("status", query.status);
  if (query.route) qs.set("route", query.route);
  if (query.exception) qs.set("exception", query.exception);
  if (query.sort) qs.set("sort", query.sort);
  if (query.limit) qs.set("limit", String(query.limit));
  if (query.offset !== undefined && query.offset > 0) qs.set("offset", String(query.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const resp = await fetch(`/api/invoices${suffix}`, { headers: authHeaders(token) });
  if (!resp.ok) throw new Error(await readErrorMessage(resp, "Không tải được danh sách hóa đơn"));
  return resp.json();
}

export async function fetchPurchaseOrders(token: string, q = "", supplierTaxId = ""): Promise<PurchaseOrderRow[]> {
  const qs = new URLSearchParams();
  if (q.trim()) qs.set("q", q.trim());
  if (supplierTaxId.trim()) qs.set("supplier_tax_id", supplierTaxId.trim());
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const resp = await fetch(`/api/procurement/pos${suffix}`, { headers: authHeaders(token) });
  if (!resp.ok) throw new Error(await readErrorMessage(resp, "Không tải được đơn mua hàng"));
  return resp.json();
}

export async function fetchGoodsReceipts(token: string, q = ""): Promise<GoodsReceiptRow[]> {
  const qs = new URLSearchParams();
  if (q.trim()) qs.set("q", q.trim());
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const resp = await fetch(`/api/procurement/grs${suffix}`, { headers: authHeaders(token) });
  if (!resp.ok) throw new Error(await readErrorMessage(resp, "Không tải được phiếu nhập kho"));
  return resp.json();
}

export async function fetchOverview(token: string): Promise<OverviewSummary> {
  const resp = await fetch("/api/overview", { headers: authHeaders(token) });
  if (!resp.ok) throw new Error(await readErrorMessage(resp, "Không tải được dữ liệu tổng quan"));
  return resp.json();
}

export async function fetchSuppliers(token: string, q = ""): Promise<SupplierRow[]> {
  const qs = new URLSearchParams();
  if (q.trim()) qs.set("q", q.trim());
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const resp = await fetch(`/api/suppliers${suffix}`, { headers: authHeaders(token) });
  if (!resp.ok) throw new Error(await readErrorMessage(resp, "Không tải được danh sách nhà cung cấp"));
  return resp.json();
}

export async function fetchAuditLogs(token: string, q = "", action = ""): Promise<GlobalAuditRow[]> {
  const qs = new URLSearchParams();
  if (q.trim()) qs.set("q", q.trim());
  if (action.trim()) qs.set("action", action.trim());
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const resp = await fetch(`/api/audit-logs${suffix}`, { headers: authHeaders(token) });
  if (!resp.ok) throw new Error(await readErrorMessage(resp, "Không tải được nhật ký hệ thống"));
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
  if (!resp.ok) throw new Error(await readErrorMessage(resp, "Không tải được chi tiết hóa đơn"));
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
  updates: Record<string, string | null>,
  lineItems?: LineItemEdit[]
): Promise<void> {
  const payload: Record<string, unknown> = { expected_version: expectedVersion, reason, updates };
  if (lineItems) payload.line_items = lineItems;
  const resp = await fetch(`/api/invoices/${id}/fields`, {
    method: "PATCH",
    headers: { ...authHeaders(token), "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await readErrorMessage(resp));
}

export async function rematchInvoice(
  token: string,
  id: number,
  expectedVersion: number,
  poReference: string | null
): Promise<{ match_status: string; reason_codes: string[] }> {
  const resp = await fetch(`/api/invoices/${id}/rematch`, {
    method: "POST",
    headers: { ...authHeaders(token), "Content-Type": "application/json" },
    body: JSON.stringify({ expected_version: expectedVersion, po_reference: poReference }),
  });
  if (!resp.ok) throw new Error(await readErrorMessage(resp));
  return resp.json();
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

export async function exportInvoicesBatch(token: string, ids: number[]): Promise<void> {
  const resp = await fetch("/api/invoices/export-batch", {
    method: "POST",
    headers: { ...authHeaders(token), "Content-Type": "application/json" },
    body: JSON.stringify({ invoice_ids: ids }),
  });
  if (!resp.ok) throw new Error(await readErrorMessage(resp));
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "vietpayable-bang-ke.xlsx";
  a.click();
  URL.revokeObjectURL(url);
}
