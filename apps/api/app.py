"""FastAPI entrypoint serving VietPayable AI API and optional built React UI."""

from __future__ import annotations

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from apps.api.auth import get_settings
from apps.api.routes_actions import router as actions_router
from apps.api.routes_invoice_files import router as invoice_files_router
from apps.api.routes_invoices import router as invoices_router
from apps.api.routes_procurement import router as procurement_router
from apps.api.routes_workspace import router as workspace_router
from apps.api.schemas import HealthResponse
from domain.config import RuntimeSettings, repo_root
from workers.db import get_conn


def create_app() -> FastAPI:
    settings = RuntimeSettings()
    app = FastAPI(title="VietPayable AI", version="1.0.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.web_origin],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(invoices_router)
    app.include_router(invoice_files_router)
    app.include_router(actions_router)
    app.include_router(procurement_router)
    app.include_router(workspace_router)

    @app.get("/api/health", response_model=HealthResponse)
    def health(cfg: RuntimeSettings = Depends(get_settings)) -> HealthResponse:
        db_state = "error"
        try:
            with get_conn(cfg) as conn:
                conn.execute("SELECT 1")
            db_state = "ok"
        except Exception as exc:
            db_state = f"unavailable:{type(exc).__name__}"
        erp_ready = bool(cfg.erpnext_base_url and cfg.erpnext_api_key and cfg.erpnext_api_secret)
        from domain.config import load_yaml

        mpol = load_yaml("configs/matching_policy.yaml")
        reason_codes = list(mpol.get("reason_codes", []))
        blocking_codes = list(mpol.get("blocking_approval_codes", []))
        return HealthResponse(
            status="ok" if db_state == "ok" else "degraded",
            database=db_state,
            erpnext_configured=erp_ready,
            extra={"reason_codes": reason_codes, "blocking_approval_codes": blocking_codes},
        )

    dist = repo_root() / "apps" / "web" / "dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=str(dist), html=True), name="web")
    return app


app = create_app()
