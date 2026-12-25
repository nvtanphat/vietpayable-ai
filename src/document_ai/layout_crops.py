"""Layout-aware dynamic resolution and pixel-budgeted crop generation."""

from __future__ import annotations

import math
from dataclasses import dataclass

from PIL import Image

from domain.config import load_yaml


@dataclass(frozen=True)
class CropView:
    role: str
    image: Image.Image
    source_bbox: tuple[int, int, int, int]  # (x0, y0, x1, y1) in original pixels
    scale_x: float
    scale_y: float


def resize_to_max_pixels(image: Image.Image, max_pixels: int) -> tuple[Image.Image, float, float]:
    """Resize image preserving aspect ratio to stay within max_pixels."""
    w, h = image.size
    area = w * h
    if area <= max_pixels:
        return image, 1.0, 1.0
    factor = math.sqrt(max_pixels / float(area))
    nw = max(1, int(round(w * factor)))
    nh = max(1, int(round(h * factor)))
    resized = image.resize((nw, nh), Image.Resampling.BICUBIC)
    return resized, nw / float(w), nh / float(h)


def build_layout_views(
    image: Image.Image,
    enable_crops: bool = True,
    max_pixels: int | None = None,
) -> list[CropView]:
    """Return global view plus optional padded header/table/totals crops within budget."""
    models_cfg = load_yaml("configs/models.yaml")
    budget = int(max_pixels or models_cfg["compute_contract"]["max_pixels_initial"])
    pad_ratio = float(models_cfg["preprocessing"]["crop_padding_ratio"])
    w, h = image.size

    if not enable_crops:
        global_img, sx, sy = resize_to_max_pixels(image, budget)
        return [CropView("global", global_img, (0, 0, w, h), sx, sy)]

    # Split pixel budget across global view and three semantic vertical bands.
    global_img, sx, sy = resize_to_max_pixels(image, int(budget * 0.40))
    views = [CropView("global", global_img, (0, 0, w, h), sx, sy)]
    bands = (
        ("header", 0.0, 0.25, 0.18),
        ("table", 0.18, 0.78, 0.27),
        ("totals", 0.65, 1.0, 0.15),
    )
    for role, y0_frac, y1_frac, frac in bands:
        pad = int(h * pad_ratio)
        y0 = max(0, int(h * y0_frac) - pad)
        y1 = min(h, int(h * y1_frac) + pad)
        crop = image.crop((0, y0, w, y1))
        resized, csx, csy = resize_to_max_pixels(crop, max(100_000, int(budget * frac)))
        views.append(CropView(role, resized, (0, y0, w, y1), csx, csy))
    return views
