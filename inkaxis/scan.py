"""Read a drawing from paper without looking at an answer. All raw observations are retained."""

from __future__ import annotations

import math
from pathlib import Path
from statistics import median

import cv2
import numpy as np

from .cad import export_dxf
from .constraints import from_drawing
from .nx75.storage import atomic_json, digest
from .recognition import open_photo, recognize
from .sketch import vectorize

from .engineering_ocr import parse, model_path


def _parse(word):
    reading = parse(word["text"])
    if reading["kind"] not in ("linear", "diameter", "radius") or reading["value"] <= 0:
        return
    desc = {
        k: reading[k]
        for k in ["kind", "value", "quantity", "depth", "through", "fit", "upper", "lower"]
        if k in reading
    }
    desc.update(text=reading["normalized"], confidence=word["confidence"], ocr_id=word["id"])
    if any(k in reading for k in ("fit", "upper", "lower")):
        desc["uncertain"] = ["value"]
    return desc


def _bounds(v):
    pairs = [p for c in v["curves"] if c["layer"] == "visible" for p in c["pixel_points"]]
    if not pairs:
        pairs = [
            [c["pixel_center"][0] + s * c["pixel_radius"], c["pixel_center"][1] + s * c["pixel_radius"]]
            for c in v["circles"]
            for s in (-1, 1)
        ]
    if not pairs:
        return v["pixel_box"]
    x, y = zip(*pairs)
    return [min(x), min(y), max(x), max(y)]


def _center(t):
    x, y, u, v = t["box"]
    return (x + u) / 2, (y + v) / 2


def _overall(mark, bounds):
    x, y = _center(mark)
    a, b, c, d = bounds
    if abs((a + c) / 2 - x) < 0.18 * (c - a) and (y < b or y > d):
        return "x"
    if abs((b + d) / 2 - y) < 0.18 * (d - b) and (x < a or x > c):
        return "y"


def _perimeter(word, circles, gray):
    """Prefer a leader arriving at a circle over text proximity. Reject near ties."""
    x, y = _center(word)
    left, top, right, bottom = word["box"]
    h = bottom - top
    choices = []
    for c in circles:
        u, v = c["pixel_center"]
        r = c["pixel_radius"]
        distance = math.hypot(x - u, y - v)
        if not r * 0.5 < distance < r * 2.25 + 3.25 * h:
            continue
        best = 0
        for px, py in ((left, bottom), (left, top), (right, bottom), (right, top), (x, y)):
            angle = math.atan2(py - v, px - u)
            for a in np.linspace(angle - 0.28, angle + 0.28, 11):
                ts = np.linspace(r + 3, r + max(h * 0.52, 9), 20)
                xs = np.clip(np.rint(u + np.cos(a) * ts).astype(int), 0, gray.shape[1] - 1)
                ys = np.clip(np.rint(v + np.sin(a) * ts).astype(int), 0, gray.shape[0] - 1)
                best = max(best, float((gray[ys, xs] < 145).mean()))
        choices.append(((distance - r) / h - best * 0.85, c, best))
    choices.sort(key=lambda row: row[0])
    if not choices or (len(choices) > 1 and choices[1][0] - choices[0][0] < 0.36):
        return
    return choices[0][1:]


def _axis_ratio(gray, v):
    """Estimate residual camera stretch from multiple inked circles, independently of labels."""
    ratios = []
    for c in v["circles"]:
        x, y = c["pixel_center"]
        r = c["pixel_radius"]
        if r < 15:
            continue
        a = max(0, round(x - r * 1.2))
        b = max(0, round(y - r * 1.2))
        yy, xx = np.where(gray[b : round(y + r * 1.2), a : round(x + r * 1.2)] < 140)
        xx = xx + a - x
        yy = yy + b - y
        mask = np.abs(np.hypot(xx, yy) - r) < max(r * 0.09, 4)
        xx, yy = xx[mask], yy[mask]
        if len(xx) < 40:
            continue
        # Least squares on the quadratic form of the ring around its fitted center.
        coeff = np.linalg.lstsq(np.stack((xx**2, yy**2), axis=1), np.ones_like(xx), rcond=None)[0]
        if min(coeff) > 0:
            ratios.append(math.sqrt(coeff[1] / coeff[0]))
    if len(ratios) > 1 and max(ratios) - min(ratios) < 0.035:
        return median(ratios)
    return 1.0


def _scale(options, v, marks, bounds, gray):
    a, b, c, d = bounds
    obs = {}
    for w in marks:
        item = _parse(w)
        if not item or item["kind"] != "linear" or item["confidence"] < 0.80:
            continue
        axis = _overall(w, bounds)
        if axis:
            span = c - a if axis == "x" else d - b
            obs.setdefault(axis, []).append([span / item["value"], w["id"]])
    if "px_per_mm" in options:
        s = float(options["px_per_mm"])
        if not math.isfinite(s) or not 0.001 <= s <= 100000:
            raise ValueError("比例应为正数。")
        return s, s, "manual", []
    if options.get("width_mm") is not None and c > a:
        width = float(options["width_mm"])
        if not math.isfinite(width) or width <= 0 or width > 1e6:
            raise ValueError("请输入轮廓实际宽度。")
        s = (c - a) / width
        return s, s / _axis_ratio(gray, v), "width", []
    if len(obs) == 2 and all(len(k) == 1 for k in obs.values()):
        sx, sy = obs["x"][0][0], obs["y"][0][0]
        if min(sx, sy) > 0 and (
            abs(1 - sx / sy) < 0.04
            or (abs(1 - sx / sy) < 0.15 and abs(sx / sy - _axis_ratio(gray, v)) < 0.025)
        ):
            return sx, sy, "overall_xy", [v[0][1] for v in obs.values()]
    return None


def reconstruct(image, words, layout=None):
    cfg = layout or {}
    options = {k: cfg[k] for k in ["views", "projection"] if k in cfg}
    drawing = vectorize(image, texts=words, layout=options)
    src = drawing["source"]
    if cfg.get("coverage") == "checked":
        src["coverage"] = "checked"
    drawing["warnings"] = [w for w in drawing["warnings"] if "尚未标定" not in w]
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    prepared = []
    for v in drawing["views"]:
        x, y, u, t = v["pixel_box"]
        marks = [w for w in words if x <= _center(w)[0] < u and y <= _center(w)[1] < t and w["text"]]
        bounds = _bounds(v)
        prepared.append((v, marks, bounds, _scale(cfg, v, marks, bounds, gray)))
    scales = [s for _, _, _, s in prepared if s]
    calibrated = bool(scales)
    if calibrated and max(s[0] for s in scales) > 1.05 * min(s[0] for s in scales):
        calibrated = False
    if not calibrated:
        drawing.update(units="px", geometry_readable=False)
        drawing["warnings"].append("缺少相互吻合的长宽尺寸。输入外轮廓实际宽度后可按毫米批改。")
    sx, sy, method, ids = scales[0] if calibrated else (1, 1, "unscaled", [])
    src.update(
        calibrated=calibrated,
        px_per_mm=round(math.sqrt(sx * sy), 6) if calibrated else None,
        calibration=dict(method=method, x=sx, y=sy, marks=ids),
    )
    H, W = image.shape[:2]
    drawing["sheet"].update(width=W / sx, height=H / sy)
    for v, marks, (a, b, c, d), _ in prepared:
        v["ink_box"] = [a, b, c, d]
        v["box"] = [a / sx, (H - d) / sy, max(a + 1, c) / sx, (H - min(d - 1, b)) / sy]

        def local(p):
            return [round((p[0] - a) / sx, 5), round((d - p[1]) / sy, 5)]

        for line in v["curves"]:
            line["points"] = [local(p) for p in line["pixel_points"]]
        for hole in v["circles"]:
            hole.update(
                center=local(hole["pixel_center"]),
                diameter=round(2 * hole["pixel_radius"] / math.sqrt(sx * sy), 5),
            )
        v["notes"] = []
        for w in marks:
            z = _parse(w)
            if not z or not calibrated:
                continue
            x, y = _center(w)
            if z["kind"] != "linear":
                hit = _perimeter(w, v["circles"], gray)
                if hit is None:
                    continue
                hole, leader = hit
                z.update(
                    target=hole["id"],
                    targets=[hole["id"]],
                    anchor=hole["center"],
                    leader_support=round(leader, 3),
                    measured=hole["diameter"] / (2 if z["kind"] == "radius" else 1),
                )
                ratio = z["value"] / max(0.0001, z["measured"])
                if not 0.5 < ratio < 2 and w["method"] != "manual":
                    z["confidence"] = min(z["confidence"], 0.70)
                    w["confidence"] = z["confidence"]
                    w["check"] = "与纸面实测相差超过一倍"
                if z["quantity"] > 1:
                    similar = [
                        o["id"] for o in v["circles"] if abs(o["diameter"] - hole["diameter"]) < 0.4
                    ]
                    if len(similar) == z["quantity"]:
                        z["targets"] = similar
                    else:
                        z["uncertain"] = ["quantity"]
            else:
                axis = _overall(w, (a, b, c, d))
                if not axis:
                    continue
                if axis == "x":
                    py = b if y < b else d
                    pts = [[a, py], [c, py]]
                else:
                    px = a if x < a else c
                    pts = [[px, d], [px, b]]
                axis_idx = int(axis == "y")
                targets = [
                    e["id"]
                    for e in v["curves"]
                    if any(
                        all(abs(p[axis_idx] - q[axis_idx]) <= v["stroke_px"] for p in e["pixel_points"])
                        for q in pts
                    )
                ]
                z.update(
                    points=list(map(local, pts)),
                    axis=axis,
                    targets=targets,
                    measured=math.dist(*map(local, pts)),
                    calibration=w["id"] in ids,
                )
            z.update(id=v["id"] + "-" + w["id"], text_position=local((x, y)), pixel_box=w["box"])
            w.update(view=v["id"], dimension=z["id"], targets=z["targets"])
            v["dimensions"].append(z)
        for w in marks:
            if w.get("dimension") or parse(w["text"])["kind"] == "note":
                continue
            left, top, right, bottom = w["box"]
            v["notes"].append(
                dict(
                    id=v["id"] + "-note-" + w["id"],
                    ocr_id=w["id"],
                    text=w["text"],
                    position=local((left, bottom)),
                    height=round(min(right - left, bottom - top) * 0.76 / sy, 5),
                    rotation=w.get("angle", 0),
                    reading=parse(w["text"]),
                    confidence=w["confidence"],
                )
            )
    drawing["dimensions_readable"] = any(v["dimensions"] for v in drawing["views"])
    src["unbound_marks"] = [w["id"] for w in words if w.get("text") and not w.get("dimension")]
    if src["unbound_marks"] and calibrated:
        drawing["warnings"].append(
            "以下读数未能确定尺寸对象，点开原图核对引线。" + "、".join(src["unbound_marks"])
        )
    if drawing["units"] == "px":
        drawing["source"]["px_per_mm"] = None
    src["needs_review"] = bool(drawing["warnings"])
    return drawing


def scan(path, output, *, layout=None, edits=None):
    folder = Path(output)
    image, meta = open_photo(path, layout)
    mode = (layout or {}).get("ocr_mode", "auto")
    words = recognize(image, mode=mode)
    meta.update(
        ocr_mode=mode,
        engineering_available=model_path().is_file(),
        engineering_reads=sum("engineering" in w for w in words),
    )
    edits = edits or {}
    if not isinstance(edits, dict) or set(edits) - {w["id"] for w in words}:
        raise ValueError("待修正的标注编号不存在。")
    preview = image.copy()
    for row in words:
        key = row["id"]
        if key in edits:
            value = edits[key]
            if (
                not isinstance(value, str)
                or len(value) > 40
                or (value and parse(value)["kind"] == "note")
            ):
                raise ValueError(f"{key}只能输入可识别的尺寸或清空。")
            row.update(
                original=row["text"],
                initial_confidence=row["confidence"],
                text=value,
                method="manual",
                confidence=1.0,
            )
        row["reading"] = parse(row["text"])
        x, y, u, v = row["box"]
        cv2.rectangle(preview, (x, y), (u, v), (77, 90, 213), 2)
        cv2.putText(preview, key, (x, max(15, y - 5)), 0, 0.60, (77, 75, 197), 2, cv2.LINE_AA)
    drawing = reconstruct(image, words, layout)
    drawing["id"] = Path(path).stem
    drawing["source"].update(sha256=digest(Path(path)), photo=meta)
    folder.mkdir(parents=True, exist_ok=True)
    drawing["source"]["cad_entities"] = export_dxf(drawing, folder / "drawing.dxf")
    drawing["source"]["cad_sha256"] = digest(folder / "drawing.dxf")
    for name, obj in [
        ("drawing", drawing),
        ("ocr", dict(meta=meta, words=words)),
        ("constraints", from_drawing(drawing)),
    ]:
        atomic_json(folder / (name + ".json"), obj)
    (folder / "preview.jpg").write_bytes(
        cv2.imencode(".jpg", preview, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()
    )
    return drawing
