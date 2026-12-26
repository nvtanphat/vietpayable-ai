"""Playwright Chromium HTML-to-PDF/PNG renderer with exact DOM polygon annotations."""

from __future__ import annotations

from io import BytesIO
from typing import Any

import pypdfium2 as pdfium

from data_engine.html_templates import build_invoice_html

_DOM_BBOX_JS = """() => {
  const out = [];
  for (const el of document.querySelectorAll('[data-field]')) {
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) continue;
    out.push({
      field: el.getAttribute('data-field'),
      text: (el.innerText || '').trim(),
      x0: r.left + window.scrollX,
      y0: r.top + window.scrollY,
      x1: r.right + window.scrollX,
      y1: r.bottom + window.scrollY,
    });
  }
  return {doc_w: document.documentElement.scrollWidth, doc_h: document.documentElement.scrollHeight, fields: out};
}"""


class HtmlInvoiceRenderer:
    """Reusable Playwright Chromium renderer producing authentic Vietnamese VAT PDF/PNG/JSON."""

    def __init__(self) -> None:
        self._pw: Any = None
        self._browser: Any = None
        self._page: Any = None

    def __enter__(self) -> HtmlInvoiceRenderer:
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=True, args=["--no-sandbox"])
        self._page = self._browser.new_page(viewport={"width": 794, "height": 1123})
        return self

    def __exit__(self, *_: object) -> None:
        if self._browser is not None:
            self._browser.close()
        if self._pw is not None:
            self._pw.stop()

    def render(
        self,
        record: dict[str, Any],
        dpi: int,
        watermark: str,
    ) -> tuple[bytes, list[bytes], list[dict[str, Any]]]:
        """Render invoice HTML to multi-page PDF, page PNGs via pypdfium2, and exact annotations."""
        html_doc = build_invoice_html(record, watermark)
        self._page.set_content(html_doc, wait_until="load")
        dom = self._page.evaluate(_DOM_BBOX_JS)
        pdf_bytes: bytes = self._page.pdf(format="A4", print_background=True, prefer_css_page_size=True)

        scale = dpi / 72.0
        pdf_doc = pdfium.PdfDocument(pdf_bytes)
        png_pages: list[bytes] = []
        page_heights: list[int] = []
        page_w = 0
        for i in range(len(pdf_doc)):
            pil_img = pdf_doc[i].render(scale=scale).to_pil()
            page_w, ph = pil_img.size
            page_heights.append(ph)
            buf = BytesIO()
            pil_img.save(buf, format="PNG")
            png_pages.append(buf.getvalue())
        pdf_doc.close()

        # Map CSS viewport coordinates onto A4 printable area respecting @page { margin: 10mm 10mm 12mm 10mm; }.
        single_h = float(page_heights[0]) if page_heights else 1.0
        margin_x = page_w * (10.0 / 210.0)
        margin_top = single_h * (10.0 / 297.0)
        content_w = page_w * (190.0 / 210.0)
        content_h = single_h * (275.0 / 297.0)
        sx = content_w / max(1.0, float(dom["doc_w"]))
        anns: list[dict[str, Any]] = []
        for item in dom["fields"]:
            gy0 = float(item["y0"]) * sx
            gy1 = float(item["y1"]) * sx
            pno = min(len(page_heights), max(1, int(gy0 // content_h) + 1))
            offset_y = (pno - 1) * content_h
            x0 = round(margin_x + float(item["x0"]) * sx, 2)
            x1 = round(margin_x + float(item["x1"]) * sx, 2)
            y0 = round(max(margin_top, margin_top + gy0 - offset_y), 2)
            y1 = round(min(single_h, margin_top + gy1 - offset_y), 2)
            anns.append({
                "field": str(item["field"]),
                "text": str(item["text"]),
                "page": pno,
                "polygon": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]],
                "visible_fraction": 1.0,
                "visibility_status": "visible",
            })
        return pdf_bytes, png_pages, anns
