"""Independent OCR evidence extraction for scan/photo images (zero ground-truth access)."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import time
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


def _map_poly_back(poly: list[list[float]], scale: float, inv_affine: list[list[float]]) -> list[list[float]]:
    out: list[list[float]] = []
    for x, y in poly:
        sx, sy = x / scale, y / scale
        ox = inv_affine[0][0] * sx + inv_affine[0][1] * sy + inv_affine[0][2]
        oy = inv_affine[1][0] * sx + inv_affine[1][1] * sy + inv_affine[1][2]
        out.append([round(ox, 2), round(oy, 2)])
    return out


def _parse_tesseract_tsv(
    tsv_text: str, page: int, min_conf: float, scale: float, inv_affine: list[list[float]], id_prefix: str
) -> tuple[list[TextToken], float | None]:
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
        raw_poly = [[left, top], [left + width, top], [left + width, top + height], [left, top + height]]
        poly = _map_poly_back(raw_poly, scale, inv_affine)
        tokens.append(
            TextToken(
                f"p{page}_{id_prefix}{idx}",
                page,
                raw_txt,
                poly,
                confidence=round(conf / 100.0, 4),
                source="tesseract_ocr",
            )
        )
        confs.append(conf / 100.0)
    mean_conf = round(sum(confs) / len(confs), 4) if confs else None
    return tokens, mean_conf


def _prepare_ocr_png(image: Image.Image) -> tuple[bytes, float, list[list[float]]]:
    """Deskew tilted photos and upscale small images while preserving inverse mapping."""
    import cv2
    import numpy as np

    from document_ai.preprocessing import adaptive_preprocess

    rgb = image.convert("RGB")
    bgr = cv2.cvtColor(np.array(rgb), cv2.COLOR_RGB2BGR)
    prep = adaptive_preprocess(bgr, allow_clahe=False)
    proc_bgr = prep.image_bgr
    inv_affine = prep.inverse_affine_2x3
    h, w = proc_bgr.shape[:2]
    scale = 1.5 if max(w, h) < 2000 else 1.0
    if scale > 1.0:
        proc_bgr = cv2.resize(proc_bgr, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_CUBIC)
    ok, enc = cv2.imencode(".png", proc_bgr)
    if not ok:
        buf = BytesIO()
        rgb.save(buf, format="PNG")
        return buf.getvalue(), 1.0, [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]
    return enc.tobytes(), scale, inv_affine


def _box_center(poly: list[list[float]]) -> tuple[float, float]:
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0


def _merge_sparse_tokens(primary: list[TextToken], sparse: list[TextToken]) -> list[TextToken]:
    """Add non-duplicate sparse-text (--psm 11) tokens missed by block-mode OCR."""
    merged = list(primary)
    for st in sparse:
        scx, scy = _box_center(st.polygon)
        dup_idx = next(
            (
                i
                for i, pt in enumerate(merged)
                if abs(_box_center(pt.polygon)[0] - scx) < 18.0 and abs(_box_center(pt.polygon)[1] - scy) < 12.0
            ),
            None,
        )
        if dup_idx is None:
            merged.append(st)
        elif st.confidence > merged[dup_idx].confidence + 0.15:
            merged[dup_idx] = st
    return merged


def _run_tesseract(exe: str, img_path: Path, lang: str, psm: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [exe, str(img_path), "stdout", "-l", lang, "--psm", psm, "tsv"],
        capture_output=True,
        text=True,
        timeout=60,
    )


def _read_cache(cache_path: Path, page: int, w: int, h: int, t0: float) -> OcrPageResult:
    cached = json.loads(cache_path.read_text(encoding="utf-8"))
    toks = [
        TextToken(t["token_id"], int(t["page"]), t["text"], t["polygon"], float(t["confidence"]), t["source"])
        for t in cached["tokens"]
    ]
    return OcrPageResult(
        "tesseract", True, page, w, h, toks, cached["mean_confidence"], round((time.perf_counter() - t0) * 1000.0, 2)
    )


def extract_ocr_tokens_from_image(
    image: Image.Image,
    page: int = 1,
    cache_dir: Path | None = None,
) -> OcrPageResult:
    """Run deskewed, upscaled Tesseract OCR (+ sparse fallback) returning original-space bboxes."""
    ev_cfg = load_yaml("configs/evaluation_policy.yaml")["evidence"]
    lang = str(ev_cfg.get("ocr_languages", "vie+eng"))
    min_conf = float(ev_cfg.get("ocr_min_word_confidence", 35.0))
    t0 = time.perf_counter()
    w, h = image.size
    exe = shutil.which("tesseract")
    if not exe:
        return OcrPageResult("tesseract", False, page, w, h, [], None, 0.0, "tesseract_binary_missing")

    raw_buf = BytesIO()
    image.convert("RGB").save(raw_buf, format="PNG")
    cache_path: Path | None = None
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(raw_buf.getvalue() + f"|v2|{lang}|{min_conf}|p{page}".encode()).hexdigest()
        cache_path = cache_dir / f"{digest}.json"
        if cache_path.is_file():
            return _read_cache(cache_path, page, w, h, t0)

    png_bytes, scale, inv_affine = _prepare_ocr_png(image)
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
        tf.write(png_bytes)
        tmp_png = Path(tf.name)
    try:
        p6 = _run_tesseract(exe, tmp_png, lang, "6")
        if p6.returncode != 0:
            return OcrPageResult(
                "tesseract", True, page, w, h, [], None, round((time.perf_counter() - t0) * 1000.0, 2), p6.stderr[:240]
            )
        tokens, mean_conf = _parse_tesseract_tsv(p6.stdout, page, min_conf, scale, inv_affine, "ocr")
        # Sparse-text fallback catches boxed invoice numbers/series/PO refs skipped by --psm 6.
        if len(tokens) < 220 or (mean_conf is not None and mean_conf < 0.86):
            p11 = _run_tesseract(exe, tmp_png, lang, "11")
            if p11.returncode == 0:
                sp_toks, _ = _parse_tesseract_tsv(p11.stdout, page, min_conf, scale, inv_affine, "sp")
                tokens = _merge_sparse_tokens(tokens, sp_toks)
                mean_conf = round(sum(t.confidence for t in tokens) / len(tokens), 4) if tokens else None
    except (subprocess.TimeoutExpired, OSError) as exc:
        return OcrPageResult(
            "tesseract", True, page, w, h, [], None, round((time.perf_counter() - t0) * 1000.0, 2), str(exc)
        )
    finally:
        tmp_png.unlink(missing_ok=True)

    if cache_path is not None:
        payload = {
            "mean_confidence": mean_conf,
            "tokens": [
                {
                    "token_id": t.token_id,
                    "page": t.page,
                    "text": t.text,
                    "polygon": t.polygon,
                    "confidence": t.confidence,
                    "source": t.source,
                }
                for t in tokens
            ],
        }
        cache_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return OcrPageResult(
        "tesseract", True, page, w, h, tokens, mean_conf, round((time.perf_counter() - t0) * 1000.0, 2)
    )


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
