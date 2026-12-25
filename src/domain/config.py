"""Typed configuration loaders for VietPayable AI."""

from __future__ import annotations

import hashlib
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


def repo_root() -> Path:
    """Resolve repository root from env override or package location."""
    override = os.environ.get("VIETPAYABLE_ROOT")
    if override:
        return Path(override).resolve()
    return Path(__file__).resolve().parents[2]


@lru_cache(maxsize=16)
def _load_yaml_cached(path_str: str, mtime_ns: int) -> dict[str, Any]:
    _ = mtime_ns
    path = Path(path_str)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected mapping in config file: {path}")
    return data


def load_yaml(relative_path: str) -> dict[str, Any]:
    """Load a YAML configuration file under the repository root (mtime-cached)."""
    path = repo_root() / relative_path
    if not path.is_file():
        raise FileNotFoundError(f"Missing required config file: {path}")
    return _load_yaml_cached(str(path), path.stat().st_mtime_ns)


def sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest of a file in streaming chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class RuntimeSettings(BaseModel):
    """Environment-backed runtime settings (fail closed on missing secrets)."""

    app_env: str = Field(default_factory=lambda: os.environ.get("APP_ENV", "development"))
    database_url: str = Field(default_factory=lambda: os.environ.get("DATABASE_URL", ""))
    storage_root: Path = Field(
        default_factory=lambda: Path(os.environ.get("STORAGE_ROOT", "artifacts/storage"))
    )
    api_host: str = Field(default_factory=lambda: os.environ.get("API_HOST", "127.0.0.1"))
    api_port: int = Field(default_factory=lambda: int(os.environ.get("API_PORT", "8000")))
    web_origin: str = Field(
        default_factory=lambda: os.environ.get("WEB_ORIGIN", "http://127.0.0.1:5173")
    )
    auth_secret: str = Field(default_factory=lambda: os.environ.get("AUTH_SECRET", ""))
    auth_token_ttl_seconds: int = Field(
        default_factory=lambda: int(os.environ.get("AUTH_TOKEN_TTL_SECONDS", "3600"))
    )
    max_upload_bytes: int = Field(
        default_factory=lambda: int(os.environ.get("MAX_UPLOAD_BYTES", "20971520"))
    )
    erpnext_base_url: str = Field(default_factory=lambda: os.environ.get("ERPNEXT_BASE_URL", ""))
    erpnext_api_key: str = Field(default_factory=lambda: os.environ.get("ERPNEXT_API_KEY", ""))
    erpnext_api_secret: str = Field(
        default_factory=lambda: os.environ.get("ERPNEXT_API_SECRET", "")
    )
    erpnext_company: str = Field(default_factory=lambda: os.environ.get("ERPNEXT_COMPANY", ""))
    erpnext_timeout_seconds: float = Field(
        default_factory=lambda: float(os.environ.get("ERPNEXT_TIMEOUT_SECONDS", "20"))
    )
    hf_home: str = Field(default_factory=lambda: os.environ.get("HF_HOME", "/tmp/hf_home"))
    active_model_key: str = Field(default_factory=lambda: os.environ.get("ACTIVE_MODEL_KEY", ""))
    vlm_adapter_dir: str = Field(default_factory=lambda: os.environ.get("VLM_ADAPTER_DIR", ""))
    model_max_pixels: int = Field(
        default_factory=lambda: int(os.environ.get("MODEL_MAX_PIXELS", "1048576"))
    )
    model_max_new_tokens: int = Field(
        default_factory=lambda: int(os.environ.get("MODEL_MAX_NEW_TOKENS", "2048"))
    )

    def require_database(self) -> str:
        """Return PostgreSQL URL or fail closed (no SQLite fallback)."""
        if not self.database_url.startswith(("postgresql://", "postgres://")):
            raise RuntimeError("DATABASE_URL must be a PostgreSQL connection string")
        return self.database_url

    def require_auth_secret(self) -> str:
        """Return signing secret or fail closed."""
        if len(self.auth_secret) < 16:
            raise RuntimeError("AUTH_SECRET must be set to at least 16 characters")
        return self.auth_secret

    def require_erpnext(self) -> tuple[str, str, str]:
        """Return ERPNext credentials or fail closed."""
        if not (self.erpnext_base_url and self.erpnext_api_key and self.erpnext_api_secret):
            raise RuntimeError("ERPNext integration requires base URL, API key, and secret")
        return (self.erpnext_base_url.rstrip("/"), self.erpnext_api_key, self.erpnext_api_secret)
