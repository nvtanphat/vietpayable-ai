"""Quality-adaptive image preprocessing with inverse affine coordinate mapping."""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from domain.config import load_yaml


@dataclass(frozen=True)
class ImageQualityMetrics:
    blur_laplacian: float
    contrast_std: float
    estimated_skew_deg: float
    width: int
    height: int
    needs_deskew: bool
    needs_clahe: bool
    dynamic_range_p95_p5: float = 255.0


@dataclass(frozen=True)
class PreprocessResult:
    image_bgr: np.ndarray
    quality: ImageQualityMetrics
    applied_ops: list[str] = field(default_factory=list)
    inverse_affine_2x3: list[list[float]] = field(default_factory=lambda: [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])


def _estimate_skew(gray: np.ndarray) -> float:
    edges = cv2.Canny(gray, 50, 150, apertureSize=3)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=100, minLineLength=max(40, gray.shape[1] // 6), maxLineGap=15)
    if lines is None or len(lines) == 0:
        return 0.0
    angles = []
    for x1, y1, x2, y2 in lines[:, 0]:
        dx, dy = float(x2 - x1), float(y2 - y1)
        if abs(dx) < 1e-3:
            continue
        ang = float(np.degrees(np.arctan2(dy, dx)))
        if -15.0 <= ang <= 15.0:
            angles.append(ang)
    return float(np.median(angles)) if angles else 0.0


def assess_image_quality(image_bgr: np.ndarray) -> ImageQualityMetrics:
    """Measure blur, ink-to-background dynamic range, and skew routing signals."""
    cfg = load_yaml("configs/models.yaml")["preprocessing"]
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    blur = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    contrast = float(gray.std())
    gray_arr = np.asarray(gray, dtype=np.float32)
    dyn_range = float(np.percentile(gray_arr, 95) - np.percentile(gray_arr, 5))
    skew = _estimate_skew(gray)
    min_ang = float(cfg["deskew_min_angle_deg"])
    max_ang = float(cfg["deskew_max_angle_deg"])
    # Sparse white-background invoices naturally have gray.std() ~30-36; gate CLAHE on dynamic range too.
    return ImageQualityMetrics(
        blur_laplacian=round(blur, 2),
        contrast_std=round(contrast, 2),
        estimated_skew_deg=round(skew, 3),
        width=int(image_bgr.shape[1]),
        height=int(image_bgr.shape[0]),
        needs_deskew=min_ang <= abs(skew) <= max_ang,
        needs_clahe=dyn_range < 120.0 and contrast < float(cfg["contrast_std_threshold"]),
        dynamic_range_p95_p5=round(dyn_range, 2),
    )


def adaptive_preprocess(image_bgr: np.ndarray, allow_clahe: bool = True) -> PreprocessResult:
    """Apply conservative deskew and optional dynamic-range-gated CLAHE."""
    cfg = load_yaml("configs/models.yaml")["preprocessing"]
    quality = assess_image_quality(image_bgr)
    out = image_bgr
    ops: list[str] = []
    inv_mat = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]

    if quality.needs_deskew:
        h, w = out.shape[:2]
        mat = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), quality.estimated_skew_deg, 1.0)
        out = cv2.warpAffine(out, mat, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        inv = cv2.invertAffineTransform(mat)
        inv_mat = [[float(v) for v in row] for row in inv]
        ops.append("deskew")

    if allow_clahe and quality.needs_clahe:
        lab = cv2.cvtColor(out, cv2.COLOR_BGR2LAB)
        l_ch, a_ch, b_ch = cv2.split(lab)
        tile = tuple(int(x) for x in cfg["clahe_tile_grid"])
        clahe = cv2.createCLAHE(clipLimit=float(cfg["clahe_clip_limit"]), tileGridSize=tile)
        merged = cv2.merge((clahe.apply(l_ch), a_ch, b_ch))
        out = cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)
        ops.append("clahe")

    if not ops:
        ops.append("identity")
    return PreprocessResult(out, quality, ops, inv_mat)


def map_points_inverse(points: list[list[float]], inv_affine_2x3: list[list[float]]) -> list[list[float]]:
    """Map coordinates from preprocessed space back into original page space."""
    m = inv_affine_2x3
    return [
        [
            round(m[0][0] * x + m[0][1] * y + m[0][2], 2),
            round(m[1][0] * x + m[1][1] * y + m[1][2], 2),
        ]
        for x, y in points
    ]
