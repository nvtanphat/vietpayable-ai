"""Independent OCR evidence extraction for scan/photo images (zero ground-truth access)."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

from PIL import Image

from document_ai.ir import TextToken
from domain.config import load_yaml
from domain.values import normalize_text_nfc


@dataclass(frozen=True)
class OcrPageResult:
    engine: str
    available: bool
    page: int
    width: int
    height: int
    tokens: list[TextToken] = field(default_factory=list)
    mean_confidence: float | None = None
    elapsed_ms: float = 0.0
    error: str | None = None


def _parse_tesseract_tsv(tsv_text: str, page: int, min_conf: float) -> tuple[list[TextToken], float | None]:
    tokens: list[TextToken] = []
    confs: list[float] = []
    lines = tsv_text.splitlines()
    if len(lines) < 2:
        return [], None
    for idx, line in enumerate(lines[1:], start=1):
        cols = line.split("\t")
        if len(cols) < 12 or cols[0] != "5":
            continue
        raw_txt = normalize_text_nfc(cols[11].strip())
        if not raw_txt:
            continue
        try:
            conf = float(cols[10])
            left, top, width, height = float(cols[6]), float(cols[7]), float(cols[8]), float(cols[9])
        except ValueError:
            continue
        if conf < min_conf or width <= 0 or height <= 0:
            continue
        poly = [[left, top], [left + width, top], [left + width, top + height], [left, top + height]]
        tokens.append(TextToken(f"p{page}_ocr{idx}", page, raw_txt, poly, confidence=round(conf / 100.0, 4), source="tesseract_ocr"))
        confs.append(conf / 100.0)
    mean_conf = round(sum(confs) / len(confs), 4) if confs else None
    return tokens, mean_conf


def extract_ocr_tokens_from_image(
    image: Image.Image,
    page: int = 1,
    cache_dir: Path | None = None,
) -> OcrPageResult:
    """Run independent Tesseract OCR on an image page and return word bboxes + confidences."""
    import json
    import time

    ev_cfg = load_yaml("configs/evaluation_policy.yaml")["evidence"]
    lang = str(ev_cfg.get("ocr_languages", "vie+eng"))
    min_conf = float(ev_cfg.get("ocr_min_word_confidence", 35.0))
    t0 = time.perf_counter()
    w, h = image.size
    exe = shutil.which("tesseract")
    if not exe:
        return OcrPageResult("tesseract", False, page, w, h, [], None, 0.0, "tesseract_binary_missing")

    buf = BytesIO()
    image.convert("RGB").save(buf, format="PNG")
    img_bytes = buf.getvalue()
    cache_path: Path | None = None
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(img_bytes + f"|{lang}|{min_conf}|p{page}".encode()).hexdigest()
        cache_path = cache_dir / f"{digest}.json"
        if cache_path.is_file():
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            toks = [
                TextToken(t["token_id"], int(t["page"]), t["text"], t["polygon"], float(t["confidence"]), t["source"])
                for t in cached["tokens"]
            ]
            return OcrPageResult(
                "tesseract", True, page, w, h, toks, cached["mean_confidence"],
                round((time.perf_counter() - t0) * 1000.0, 2), None,
            )

    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
        tf.write(img_bytes)
        tmp_png = Path(tf.name)
    try:
        proc = subprocess.run(
            [exe, str(tmp_png), "stdout", "-l", lang, "--psm", "6", "tsv"],
            capture_output=True, text=True, timeout=60,
        )
        if proc.returncode != 0:
            return OcrPageResult("tesseract", True, page, w, h, [], None, round((time.perf_counter() - t0) * 1000.0, 2), proc.stderr[:240])
        tokens, mean_conf = _parse_tesseract_tsv(proc.stdout, page, min_conf)
    except (subprocess.TimeoutExpired, OSError) as exc:
        return OcrPageResult("tesseract", True, page, w, h, [], None, round((time.perf_counter() - t0) * 1000.0, 2), str(exc))
    finally:
        tmp_png.unlink(missing_ok=True)

    if cache_path is not None:
        payload = {
            "mean_confidence": mean_conf,
            "tokens": [
                {"token_id": t.token_id, "page": t.page, "text": t.text, "polygon": t.polygon, "confidence": t.confidence, "source": t.source}
                for t in tokens
            ],
        }
        cache_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return OcrPageResult("tesseract", True, page, w, h, tokens, mean_conf, round((time.perf_counter() - t0) * 1000.0, 2), None)


def extract_ocr_tokens_from_pages(
    images: list[Image.Image],
    cache_dir: Path | None = None,
) -> tuple[list[TextToken], float | None, bool, float]:
    """Run independent OCR across all pages and aggregate tokens, mean confidence, and timing."""
    all_toks: list[TextToken] = []
    confs: list[float] = []
    total_ms = 0.0
    any_avail = False
    for idx, im in enumerate(images, start=1):
        res = extract_ocr_tokens_from_image(im, page=idx, cache_dir=cache_dir)
        any_avail = any_avail or res.available
        all_toks.extend(res.tokens)
        if res.mean_confidence is not None:
            confs.append(res.mean_confidence)
        total_ms += res.elapsed_ms
    mean_c = round(sum(confs) / len(confs), 4) if confs else None
    return all_toks, mean_c, any_avail, round(total_ms, 2)
