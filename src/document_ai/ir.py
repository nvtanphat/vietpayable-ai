"""Unified Document IR and PDF text-layer trustworthiness checks (no PyMuPDF)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from domain.config import load_yaml
from domain.contracts import DocumentRoute
from domain.values import normalize_text_nfc


@dataclass(frozen=True)
class TextToken:
    token_id: str
    page: int
    text: str
    polygon: list[list[float]]
    confidence: float = 1.0
    source: str = "pdf_text"


@dataclass(frozen=True)
class LayoutRegion:
    region_id: str
    page: int
    role: str  # header, seller_buyer, table, totals, footer
    bbox: list[float]  # [x0, y0, x1, y1] in original page coordinates
    reading_order: int


@dataclass(frozen=True)
class PageIR:
    page: int
    width: int
    height: int
    route: DocumentRoute
    tokens: list[TextToken] = field(default_factory=list)
    regions: list[LayoutRegion] = field(default_factory=list)
    transform_meta: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DocumentIR:
    document_id: str
    pages: list[PageIR] = field(default_factory=list)
    route: DocumentRoute = DocumentRoute.DIGITAL_PDF
    pdf_text_trusted: bool = False
    trust_diagnostics: dict[str, Any] = field(default_factory=dict)


def assess_pdf_text_trust(text: str) -> tuple[bool, dict[str, float | int | bool]]:
    """Score whether an embedded PDF text layer is reliable enough to bypass OCR."""
    sec = load_yaml("configs/matching_policy.yaml")["security"]
    min_glyph = float(sec["pdf_trust_min_glyph_ratio"])
    max_repl = float(sec["pdf_trust_max_replacement_ratio"])

    norm = normalize_text_nfc(text)
    total = len(norm)
    if total < 20:
        return False, {"char_count": total, "glyph_ratio": 0.0, "replacement_ratio": 0.0, "trusted": False}
    repl = norm.count("\ufffd") + sum(1 for ch in norm if ord(ch) < 32 and ch not in ("\n", "\r", "\t"))
    printable = sum(1 for ch in norm if ch.isprintable() or ch in ("\n", "\r", "\t"))
    glyph_ratio = printable / total
    repl_ratio = repl / total
    trusted = glyph_ratio >= min_glyph and repl_ratio <= max_repl
    return trusted, {
        "char_count": total,
        "glyph_ratio": round(glyph_ratio, 4),
        "replacement_ratio": round(repl_ratio, 4),
        "trusted": trusted,
    }


def extract_digital_pdf_ir(pdf_bytes: bytes, document_id: str) -> DocumentIR:
    """Build Unified Document IR from a digital PDF using pdfplumber (never PyMuPDF)."""
    from io import BytesIO

    import pdfplumber

    pages: list[PageIR] = []
    all_text_parts: list[str] = []
    with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
        for pno, page in enumerate(pdf.pages, start=1):
            pw, ph = int(round(page.width)), int(round(page.height))
            words = page.extract_words(keep_blank_chars=False, use_text_flow=True) or []
            tokens: list[TextToken] = []
            for wi, wd in enumerate(words, start=1):
                txt = normalize_text_nfc(str(wd.get("text", "")))
                if not txt:
                    continue
                x0, top, x1, bot = float(wd["x0"]), float(wd["top"]), float(wd["x1"]), float(wd["bottom"])
                poly = [[x0, top], [x1, top], [x1, bot], [x0, bot]]
                tokens.append(TextToken(f"p{pno}_t{wi}", pno, txt, poly, confidence=1.0, source="pdf_text"))
                all_text_parts.append(txt)
            regions = [
                LayoutRegion(f"p{pno}_header", pno, "header", [0.0, 0.0, float(pw), ph * 0.2], 0),
                LayoutRegion(f"p{pno}_table", pno, "table", [0.0, ph * 0.16, float(pw), ph * 0.85], 1),
                LayoutRegion(f"p{pno}_totals", pno, "totals", [0.0, ph * 0.65, float(pw), float(ph)], 2),
            ]
            pages.append(PageIR(pno, pw, ph, DocumentRoute.DIGITAL_PDF, tokens, regions))

    trusted, diag = assess_pdf_text_trust(" ".join(all_text_parts))
    return DocumentIR(
        document_id=document_id,
        pages=pages,
        route=DocumentRoute.DIGITAL_PDF if trusted else DocumentRoute.SCAN,
        pdf_text_trusted=trusted,
        trust_diagnostics=diag,
    )
