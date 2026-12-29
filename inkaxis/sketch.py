"""Recover geometry from rectified BGR paper images without a reference answer."""

from __future__ import annotations

import math

import cv2
import numpy as np

from ._sketch_ink import foreground, remove_words, rings
from ._sketch_lines import lines

_ROLES = {"front", "top", "left", "right", "back", "bottom", "section", "detail", "unknown"}


def _pixel_box(raw):
    if (
        not isinstance(raw, (list, tuple))
        or len(raw) != 4
        or not all(isinstance(z, (float, int, np.number)) and math.isfinite(z) for z in raw)
    ):
        raise ValueError("像素框应为四个有限数")
    a, b, c, d = map(round, raw)
    if a >= c or b >= d:
        raise ValueError("像素框须有正宽高")
    return [a, b, c, d]


def _views(layout, w, h):
    specs = layout.get("views", [{"id": "view-1", "role": "unknown", "pixel_box": [0, 0, w, h]}])
    if not isinstance(specs, list) or not specs:
        raise ValueError("views 须为非空数组")
    ids = set()
    result = []
    for i, spec in enumerate(specs, 1):
        if not isinstance(spec, dict):
            raise TypeError("视图配置须为字典")
        key = spec.get("id", f"view-{i}")
        role = spec.get("role", "unknown")
        if not isinstance(key, str) or not key.strip() or key in ids:
            raise ValueError("视图 id 必须唯一且非空")
        ids.add(key)
        if role not in _ROLES:
            raise ValueError("未识别的视图角色")
        box = _pixel_box(spec.get("pixel_box", [0, 0, w, h]))
        a, b, c, d = box
        if not (0 <= a < c <= w and 0 <= b < d <= h):
            raise ValueError("视图像素框超出照片范围")
        for _, _, (x, y, u, v) in result:
            if max(x, a) < min(u, c) and max(y, b) < min(v, d):
                raise ValueError("视图像素框重叠，可能重复计算同一笔画")
        result.append((key, role, box))
    return result


def _convert(image, texts, box, px, key, role):
    x, y, u, v = box
    boxes = [
        [max(a, x) - x, max(b, y) - y, min(c, u) - x, min(d, v) - y]
        for a, b, c, d in texts
        if max(a, x) < min(c, u) and max(b, y) < min(d, v)
    ]
    raw = foreground(image[y:v, x:u])
    binary, width = remove_words(raw, boxes)
    view = {
        "id": key,
        "role": role,
        "page": 1,
        "pixel_box": box,
        "box": [x / px, (image.shape[0] - v) / px, u / px, (image.shape[0] - y) / px],
        "scale": 1.0,
        "curves": [],
        "circles": [],
        "dimensions": [],
        "stroke_px": round(width, 3),
        "confidence": 0.0,
    }
    fraction = cv2.countNonZero(binary) / binary.size
    if fraction > 0.24 or (fraction > 0.13 and binary.size > 100_000):
        return view, 0, "笔画过密或背景干扰明显，需核对原图。"
    candidates, residual = rings(binary, width, raw=raw, boxes=boxes)
    segments, ignored = lines(residual, width, boxes, candidates)

    def coords(point):
        return [round(float(point[0] / px), 6), round(float((v - y - point[1]) / px), 6)]

    def pixels(point):
        return [round(float(point[0] + x), 3), round(float(point[1] + y), 3)]

    for i, (center, radius, band, err, support) in enumerate(candidates, 1):
        confidence = max(0.0, min(0.99, support - 2 * err / radius))
        view["circles"].append(
            {
                "id": f"{key}-C{i}",
                "center": coords(center),
                "diameter": round(2 * radius / px, 6),
                "layer": "visible",
                "inferred": True,
                "confidence": round(confidence, 3),
                "pixel_center": pixels(center),
                "pixel_radius": round(radius, 3),
                "fit_error_px": round(err, 3),
                "stroke_px": round(band, 3),
            }
        )
    for i, (start, end, error, layer) in enumerate(segments, 1):
        confidence = max(0.0, 0.98 - 0.20 * error / max(1, width))
        if layer == "hidden":
            confidence = min(0.8, confidence)
        view["curves"].append(
            {
                "id": f"{key}-L{i}",
                "points": [coords(start), coords(end)],
                "layer": layer,
                "confidence": round(confidence, 3),
                "pixel_points": [pixels(start), pixels(end)],
                "fit_error_px": round(error, 3),
            }
        )
    features = view["circles"] + view["curves"]
    if not features:
        return view, ignored, "未找到可靠的轮廓或圆，请核对分区、焦距和纸面光照。"
    view["confidence"] = round(sum(item["confidence"] for item in features) / len(features), 3)
    return view, ignored, None


def vectorize(image, *, texts=None, layout=None):
    """Return the standard drawing. Pixel boxes refer to the rectified input image.

    px_per_mm is pixels per real part mm. When omitted numerical coordinates
    remain in pixels, with an explicit flag for the later calibration stage.
    """
    if (
        not isinstance(image, np.ndarray)
        or image.dtype != np.uint8
        or image.ndim != 3
        or image.shape[2] != 3
        or min(image.shape[:2]) < 2
    ):
        raise ValueError("需要非空的 8 位 BGR 图像")
    if layout is not None and not isinstance(layout, dict):
        raise ValueError("layout 须为字典")
    layout = layout or {}
    px = layout.get("px_per_mm", 1)
    if type(px) not in (float, int) or not math.isfinite(px) or px <= 0:
        raise ValueError("px_per_mm 须为有限正数")
    boxes = [_pixel_box(t["box"]) for t in (texts or []) if t.get("box") is not None]
    h, w = image.shape[:2]
    source = {
        "kind": "scan",
        "format": "image",
        "size": [w, h],
        "px_per_mm": float(px),
        "calibrated": "px_per_mm" in layout,
        "text_boxes": len(boxes),
        "suppressed_paths": 0,
    }
    out = {
        "id": "sketch",
        "units": "mm",
        "source": source,
        "views": [],
        "warnings": [],
        "dimensions_readable": False,
        "sheet": {"width": w / px, "height": h / px, "scale": 1.0},
    }
    if layout.get("projection") is not None:
        if layout["projection"] not in ("first", "third"):
            raise ValueError("无法识别投影方法")
        out["projection"] = layout["projection"]
    if not source["calibrated"]:
        out["warnings"].append("尚未标定实长，坐标暂按像素记录，请先确认比例。")
    for key, role, box in _views(layout, w, h):
        view, ignored, issue = _convert(image, boxes, box, px, key, role)
        out["views"].append(view)
        source["suppressed_paths"] += ignored
        if issue:
            out["warnings"].append(f"{key} 视图{issue}")
    source["confidence"] = round(sum(v["confidence"] for v in out["views"]) / len(out["views"]), 3)
    out["geometry_readable"] = any(v["curves"] or v["circles"] for v in out["views"])
    source["needs_review"] = bool(out["warnings"])
    return out
