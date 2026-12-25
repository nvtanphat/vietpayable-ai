"""Safe local document storage behind a small SHA-256-verified interface."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]")


class DocumentStorage:
    """Content-addressed local file store preventing path traversal."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def put_bytes(self, content: bytes, filename: str) -> tuple[str, str]:
        sha = hashlib.sha256(content).hexdigest()
        safe = _SAFE_NAME_RE.sub("_", Path(filename).name) or "document.bin"
        ext = Path(safe).suffix.lower()
        rel = Path(sha[:2]) / f"{sha}{ext}"
        target = (self.root / rel).resolve()
        if not str(target).startswith(str(self.root)):
            raise ValueError("Unsafe storage path rejected")
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            target.write_bytes(content)
        return sha, rel.as_posix()

    def get_bytes(self, relative_key: str) -> bytes:
        target = (self.root / relative_key).resolve()
        if not str(target).startswith(str(self.root)):
            raise ValueError("Path traversal rejected")
        if not target.is_file():
            raise FileNotFoundError(f"Stored document missing: {relative_key}")
        return target.read_bytes()
