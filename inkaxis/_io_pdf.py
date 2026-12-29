"""Read vector strokes in displayed (rotated) PDF page coordinates."""

from __future__ import annotations

import math
import re

import pymupdf
from ezdxf.math import Bezier4P, Vec2

_MM = 25.4 / 72.0


def _layer(name, dashes, width):
    if re.search("center|centre|轴线|中心|点画", name, re.IGNORECASE):
        return "center"
    if re.search("hidden|不可见|虚线", name, re.IGNORECASE):
        return "hidden"
    if re.search("hatch|剖面", name, re.IGNORECASE):
        return "hatch"
    array = re.search(r"\[([^\]]*)\]", dashes)
    if array and array[1].strip():
        pattern = [float(x) for x in array[1].split()]
        if len(pattern) % 2:
            pattern *= 2
        marks = pattern[::2]
        if len(marks) >= 2 and min(marks) < 0.45 * max(marks):
            return "center"
        return "hidden" if min(marks) > 0 else "unknown"
    if name.casefold() in {"visible", "outline", "轮廓"}:
        return "visible"
    # Flat exports often draw dimension lines, text and dashes as thin solids.
    return "visible" if width >= 0.35 else "unknown"


def _points(item, xy, tol):
    kind = item[0]
    if kind == "l":
        return [xy(item[1]), xy(item[2])]
    if kind == "c":
        cubic = Bezier4P([Vec2(xy(p)) for p in item[1:]])
        return [[p.x, p.y] for p in cubic.flattening(tol, segments=8)]
    if kind in ("re", "qu"):
        box = item[1]
        corners = (
            (box.tl, box.tr, box.br, box.bl, box.tl)
            if kind == "re"
            else (box.ul, box.ur, box.lr, box.ll, box.ul)
        )
        return [xy(pt) for pt in corners]
    return []


def _read_page(page, number, drawing):
    rotation, height = page.rotation_matrix, page.rect.height

    def xy(point):
        p = pymupdf.Point(point) * rotation
        return [float(p.x * _MM), float((height - p.y) * _MM)]

    if page.get_image_info():
        drawing.warn("PDF 含位图，图像内容未矢量化，扫描图请人工复核。")
    for block in page.get_text(
        "dict", flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    )["blocks"]:
        for i, line in enumerate(block.get("lines", [])):
            text = "".join(span["text"] for span in line["spans"]).strip()
            if not text:
                continue
            rect = pymupdf.Rect(line["bbox"])
            a, b = xy(rect.tl), xy(rect.br)
            entry = {
                "id": f"p{number}-t{block['number']}-{i}",
                "text": text,
                "position_mm": [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2],
                "box_mm": [min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])],
            }
            if any(span.get("alpha") == 0 for span in line["spans"]):
                entry["invisible"] = True
                drawing.warn("PDF 含透明文本层，其内容与可见笔画可能不一致。")
            drawing.text(number, entry)

    for index, path in enumerate(page.get_drawings()):
        if "s" not in path["type"] or not path.get("stroke_opacity", 1):
            drawing.stats["skipped_paths"] += 1
            drawing.warn("PDF 含纯填充或透明路径，未用于线条比较。")
            continue
        width = float(path["width"] or 0) * _MM
        name = path.get("layer") or ""
        dashes = path.get("dashes") or ""
        layer = drawing.layer_map.get(name.casefold()) or _layer(name, dashes, width)
        style = {"layer": layer, "width_mm": width, "source_layer": name, "linetype": dashes}
        last, first = None, None
        for k, item in enumerate(path["items"]):
            points = _points(item, xy, drawing.tol)
            if not points:
                drawing.warn("PDF 含未支持的路径操作，部分图元未转换。")
                continue
            if last is None or math.dist(last, points[0]) > 0.0005:
                first = points[0]
            last = points[-1]
            style["id"] = f"p{number}-{index}-{k}"
            drawing.stroke(number, style, points=points)
        # A single PDF stroke can contain many unrelated subpaths. Close only
        # the final connected subpath when the drawing API reports closePath.
        if path.get("closePath") and first is not None and math.dist(last, first) > 0.0005:
            style["id"] = f"p{number}-{index}-close"
            drawing.stroke(number, style, points=[last, first])


def read_pdf(path, drawing):
    with pymupdf.open(path) as doc:
        if not doc.is_pdf:
            raise ValueError("文件不是有效的 PDF")
        if doc.needs_pass:
            raise ValueError("PDF 被加密，请使用可读取的文件")
        pages = [
            {
                "page": i,
                "width": p.rect.width * _MM,
                "height": p.rect.height * _MM,
                "rotation": int(p.rotation),
            }
            for i, p in enumerate(doc, 1)
        ]
        drawing.start_pages(pages)
        drawing.warn("PDF 线型由描边、虚线节距和图层推断，文字轮廓或辅助线可能混入，请复核。")
        for n in drawing.pages:
            _read_page(doc[n - 1], n, drawing)
        if not drawing.data.get("texts"):
            drawing.warn("PDF 未提取到文本，可能为扫描件或文字已转曲。")
