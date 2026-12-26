"""Real ERPNext REST adapter (draft Purchase Invoice only, idempotent lookup before create)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import httpx

from domain.config import RuntimeSettings


class ErpIntegrationError(RuntimeError):
    """Raised when real ERPNext API is unreachable or rejects a request."""


@dataclass(frozen=True)
class ErpDraftResponse:
    draft_id: str
    already_existed: bool
    docstatus: int
    raw_response: dict[str, Any]


class ErpNextClient:
    """HTTP adapter for real ERPNext sandbox (never fabricates mock drafts)."""

    def __init__(self, settings: RuntimeSettings) -> None:
        base_url, api_key, api_secret = settings.require_erpnext()
        self.base_url = base_url
        self.company = settings.erpnext_company
        self.timeout = settings.erpnext_timeout_seconds
        self.headers = {
            "Authorization": f"token {api_key}:{api_secret}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            with httpx.Client(timeout=self.timeout, headers=self.headers) as client:
                return client.request(method, f"{self.base_url}{path}", **kwargs)
        except httpx.HTTPError as exc:
            raise ErpIntegrationError(f"ERPNext transport error ({type(exc).__name__}): {exc}") from exc

    def lookup_by_external_ref(self, external_ref: str) -> str | None:
        """Query ERPNext by stable external reference before retrying draft creation."""
        params = {
            "filters": json.dumps([["bill_no", "=", external_ref]]),
            "fields": json.dumps(["name", "docstatus"]),
        }
        resp = self._request("GET", "/api/resource/Purchase Invoice", params=params)
        if resp.status_code >= 400:
            raise ErpIntegrationError(f"ERPNext lookup failed ({resp.status_code}): {resp.text[:300]}")
        rows = resp.json().get("data", [])
        return str(rows[0]["name"]) if rows else None

    def fetch_po_and_receipt_state(self, po_number: str) -> dict[str, Any]:
        """Re-read live PO state from ERPNext before draft approval/creation."""
        resp = self._request("GET", f"/api/resource/Purchase Order/{po_number}")
        if resp.status_code >= 400:
            raise ErpIntegrationError(f"ERPNext PO read failed ({resp.status_code}): {resp.text[:300]}")
        return dict(resp.json().get("data", {}))

    def fetch_purchase_invoice(self, draft_id: str) -> dict[str, Any]:
        """Read back a Purchase Invoice draft from ERPNext API to verify persisted state."""
        resp = self._request("GET", f"/api/resource/Purchase Invoice/{draft_id}")
        if resp.status_code >= 400:
            raise ErpIntegrationError(f"ERPNext draft read-back failed ({resp.status_code}): {resp.text[:300]}")
        return dict(resp.json().get("data", {}))

    def lookup_tax_account(self) -> str | None:
        """Resolve a real non-group Tax account in ERPNext for the configured company."""
        filters: list[list[Any]] = [["account_type", "=", "Tax"], ["is_group", "=", 0]]
        if self.company:
            filters.append(["company", "=", self.company])
        params = {"filters": json.dumps(filters), "fields": json.dumps(["name"]), "limit_page_length": "1"}
        resp = self._request("GET", "/api/resource/Account", params=params)
        if resp.status_code >= 400:
            return None
        rows = resp.json().get("data", [])
        return str(rows[0]["name"]) if rows else None

    def create_draft_purchase_invoice(self, payload: dict[str, Any], external_ref: str) -> ErpDraftResponse:
        """Idempotently create an unsubmitted draft Purchase Invoice (docstatus=0 only)."""
        existing = self.lookup_by_external_ref(external_ref)
        if existing:
            return ErpDraftResponse(existing, True, 0, {"name": existing})
        body = {**payload, "bill_no": external_ref, "docstatus": 0}
        if self.company:
            body.setdefault("company", self.company)
        resp = self._request("POST", "/api/resource/Purchase Invoice", json=body)
        if resp.status_code >= 400:
            raise ErpIntegrationError(f"ERPNext draft creation failed ({resp.status_code}): {resp.text[:300]}")
        data = dict(resp.json().get("data", {}))
        name = str(data.get("name", ""))
        if not name:
            raise ErpIntegrationError("ERPNext returned empty draft name")
        return ErpDraftResponse(name, False, int(data.get("docstatus", 0)), data)
