"""Acquisition channel degradation with exact affine inverse coordinate mapping."""

from __future__ import annotations

import math
import random
from io import BytesIO
from typing import Any

import cv2
import numpy as np
from PIL import Image


def _transform_polygon(poly: list[list[float]], mat: np.ndarray) -> list[list[float]]:
    out: list[list[float]] = []
    for x, y in poly:
        nx = float(mat[0, 0] * x + mat[0, 1] * y + mat[0, 2])
        ny = float(mat[1, 0] * x + mat[1, 1] * y + mat[1, 2])
        out.append([round(nx, 2), round(ny, 2)])
    return out


def _apply_shadow(img: np.ndarray, rng: random.Random) -> np.ndarray:
    h, w = img.shape[:2]
    axis = np.linspace(0.72 if rng.random() < 0.5 else 1.0, 1.0 if rng.random() < 0.5 else 0.78, w, dtype=np.float32)
    gradient = np.tile(axis, (h, 1))[:, :, None]
    return np.clip(img.astype(np.float32) * gradient, 0, 255).astype(np.uint8)


def _jpeg_roundtrip(img: np.ndarray, quality: int) -> np.ndarray:
    pil_img = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    buf = BytesIO()
    pil_img.save(buf, format="JPEG", quality=quality)
    buf.seek(0)
    decoded = Image.open(buf).convert("RGB")
    return cv2.cvtColor(np.array(decoded), cv2.COLOR_RGB2BGR)


def apply_acquisition(
    img_path_bytes: bytes,
    channel: str,
    annotations: list[dict[str, Any]],
    cfg: dict[str, Any],
    rng: random.Random,
) -> tuple[bytes, list[dict[str, Any]], dict[str, Any]]:
    """Apply channel-specific scan/photo degradation and transform field polygons."""
    pil_in = Image.open(BytesIO(img_path_bytes)).convert("RGB")
    bgr = cv2.cvtColor(np.array(pil_in), cv2.COLOR_RGB2BGR)
    h, w = bgr.shape[:2]

    if channel == "digital":
        return img_path_bytes, annotations, {"channel": "digital", "angle_deg": 0.0, "affine_2x3": [[1, 0, 0], [0, 1, 0]]}

    max_skew = float(cfg["max_skew_deg_photo"] if channel == "photo" else cfg["max_skew_deg_scan"])
    angle = round(rng.uniform(-max_skew, max_skew), 2)
    if abs(angle) < 0.2:
        angle = 0.6 if angle >= 0 else -0.6
    # Scale slightly down before rotation so tilted corners and watermarks never clip outside canvas.
    mat = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle, 0.88 if channel == "photo" else 0.94)
    bg_val = (242, 240, 236) if channel == "photo" else (250, 250, 250)
    warped = cv2.warpAffine(bgr, mat, (w, h), flags=cv2.INTER_LINEAR, borderValue=bg_val)

    if channel == "photo":
        warped = _apply_shadow(warped, rng)
        warped = cv2.GaussianBlur(warped, (3, 3), sigmaX=rng.uniform(0.4, 0.9))
        q_lo, q_hi = cfg["jpeg_quality_photo_range"]
    else:
        q_lo, q_hi = cfg["jpeg_quality_scan_range"]

    sigma = rng.uniform(2.0, 6.0) if channel == "photo" else rng.uniform(1.0, 3.0)
    noise = np.random.default_rng(rng.randint(1, 10_000_000)).normal(0, sigma, warped.shape)
    noisy = np.clip(warped.astype(np.float32) + noise, 0, 255).astype(np.uint8)
    compressed = _jpeg_roundtrip(noisy, rng.randint(int(q_lo), int(q_hi)))

    out_buf = BytesIO()
    Image.fromarray(cv2.cvtColor(compressed, cv2.COLOR_BGR2RGB)).save(out_buf, format="PNG")

    transformed: list[dict[str, Any]] = []
    for ann in annotations:
        new_poly = _transform_polygon(ann["polygon"], mat)
        xs = [pt[0] for pt in new_poly]
        ys = [pt[1] for pt in new_poly]
        inside_x = max(0.0, min(w, max(xs)) - max(0.0, min(xs))) / max(1e-6, max(xs) - min(xs))
        inside_y = max(0.0, min(h, max(ys)) - max(0.0, min(ys))) / max(1e-6, max(ys) - min(ys))
        vis = round(min(1.0, max(0.0, inside_x * inside_y)), 4)
        status = "visible" if vis >= 0.9 else ("partially_clipped" if vis > 0.3 else "occluded")
        transformed.append({**ann, "polygon": new_poly, "visible_fraction": vis, "visibility_status": status})

    meta = {
        "channel": channel,
        "angle_deg": angle,
        "affine_2x3": [[round(float(v), 6) for v in row] for row in mat],
        "rotation_rad": round(math.radians(angle), 6),
    }
    return out_buf.getvalue(), transformed, meta
