"""Read normalized drawings and convert DXF or vector PDF to the same contract."""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from itertools import pairwise
from pathlib import Path

from ._io_circles import recover_circles

_LAYERS = {"visible", "hidden", "center", "hatch", "unknown"}
_ROLES = {"front", "top", "left", "right", "back", "bottom", "section", "detail", "unknown"}
_LABEL = re.compile(
    r"^\s*(?:(?P<q>[1-9]\d*)\s*[-×x*]\s*)?"
    r"(?P<symbol>[⌀ØΦ∅RC↧]|DP|深)?\s*(?P<value>\d+(?:[.,]\d+)?)"
    r"\s*(?P<suffix>°|THRU|通孔)?\s*$",
    re.IGNORECASE,
)


class DrawingFormatError(ValueError):
    """A persisted JSON object or view configuration violates the drawing contract."""


def _number(x, label, *, positive=False):
    if type(x) not in (float, int) or not math.isfinite(x) or (positive and x <= 0):
        raise DrawingFormatError(f"{label} 必须是有限{'正' if positive else ''}数")
    return float(x)


def _coords(values, n=2):
    if not isinstance(values, (list, tuple)) or len(values) != n:
        raise DrawingFormatError(f"坐标须为 {n} 个数")
    result = [_number(x, "坐标") for x in values]
    if n == 4 and (result[0] >= result[2] or result[1] >= result[3]):
        raise DrawingFormatError("视图框的宽高必须大于零")
    return result


def _validate_drawing(data):
    if not isinstance(data, dict) or not isinstance(data.get("views"), list):
        raise DrawingFormatError("图纸须为含 views 数组的对象")
    if data.get("units", "mm") != "mm":
        raise DrawingFormatError("统一图纸 JSON 仅接受零件毫米坐标")
    if data.get("projection") not in (None, "first", "third"):
        raise DrawingFormatError("projection 仅允许 first、third 或缺省")
    if not isinstance(data.get("warnings", []), list):
        raise DrawingFormatError("warnings 必须是数组")
    if "dimensions_readable" in data and type(data["dimensions_readable"]) is not bool:
        raise DrawingFormatError("dimensions_readable 须为布尔值")
    if not isinstance(data.get("sheet", {}), dict):
        raise DrawingFormatError("sheet 必须是字典")
    for key in ("scale", "width", "height"):
        if key in data.get("sheet", {}):
            _number(data["sheet"][key], key, positive=True)

    def unique(item, ids):
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("id"), str)
            or not item["id"].strip()
        ):
            raise DrawingFormatError("视图与图元均须带有非空字符串 id")
        if item["id"] in ids:
            raise DrawingFormatError(f"重复 id {item['id']}")
        ids.add(item["id"])

    seen = set()
    for v in data["views"]:
        unique(v, seen)
        if v.get("role", "unknown") not in _ROLES:
            raise DrawingFormatError(f"不支持的视图角色 {v['role']}")
        if type(v.get("page", 1)) is not int or v.get("page", 1) <= 0:
            raise DrawingFormatError("页码须为正整数")
        if "box" in v:
            _coords(v["box"], 4)
        if "scale" in v:
            _number(v["scale"], "scale", positive=True)
        ids = set()
        for group in ("curves", "circles", "dimensions"):
            if not isinstance(v.get(group, []), list):
                raise DrawingFormatError(f"{group} 必须是数组")
            for item in v.get(group, []):
                unique(item, ids)
                if group == "dimensions":
                    _validate_dimension(item)
                    continue
                if item.get("layer", "unknown") not in _LAYERS:
                    raise DrawingFormatError(f"未知图元类别 {item['layer']}")
                if group == "curves":
                    pts = item.get("points")
                    if not isinstance(pts, list) or len(pts) < 2:
                        raise DrawingFormatError("曲线至少需要两个点")
                    for pt in pts:
                        _coords(pt)
                else:
                    _coords(item.get("center"))
                    _number(item.get("diameter"), "diameter", positive=True)
    ids = set()
    if not isinstance(data.get("dimensions", []), list):
        raise DrawingFormatError("dimensions 必须是数组")
    for item in data.get("dimensions", []):
        unique(item, ids)
        _validate_dimension(item)
    json.dumps(data, allow_nan=False)


def _validate_dimension(item):
    if "anchor" in item:
        _coords(item["anchor"])
    if "points" in item:
        if not isinstance(item["points"], list) or len(item["points"]) != 2:
            raise DrawingFormatError("测量点必须为两个")
        for pt in item["points"]:
            _coords(pt)
    for key in ("value", "measured"):
        if item.get(key) is not None:
            _number(item[key], key)
    if "quantity" in item and (type(item["quantity"]) is not int or item["quantity"] <= 0):
        raise DrawingFormatError("quantity 必须是正整数")


def _local(v, xy):
    x, y = v.get("box", [0, 0])[:2]
    scale = v.get("scale", 1)
    return [(xy[0] - x) / scale, (xy[1] - y) / scale]


def _crosses_box(a, b, box):
    """Test a line segment with both endpoints outside an axis-aligned crop."""
    lo, hi = 0.0, 1.0
    for i in (0, 1):
        delta = b[i] - a[i]
        if delta == 0:
            if not box[i] <= a[i] <= box[i + 2]:
                return False
            continue
        start, end = (box[i] - a[i]) / delta, (box[i + 2] - a[i]) / delta
        lo, hi = max(lo, min(start, end)), min(hi, max(start, end))
        if lo > hi:
            return False
    return True


class _Drawing:
    """Build one view per explicit crop, with no inferred view associations."""

    def __init__(self, path, layout):
        self.layout = layout
        self.data = {
            "id": path.stem,
            "units": "mm",
            "views": [],
            "warnings": [],
            "source": {"format": path.suffix[1:].lower()},
        }
        self.stats = Counter()
        self.source = self.data["source"]
        self.pages = {}
        self.has_unreadable_dims = False
        self.has_native_dims = False
        if "projection" in layout:
            self.data["projection"] = layout["projection"]
        if not isinstance(layout.get("sheet", {}), dict):
            raise DrawingFormatError("layout.sheet 必须是字典")
        self.sheet = dict(layout.get("sheet", {}))
        if "scale" in layout:
            self.sheet["scale"] = layout["scale"]
        layer_map = layout.get("layer_map", {})
        if not isinstance(layer_map, dict) or not all(
            isinstance(k, str) and v in _LAYERS | {"ignore"} for k, v in layer_map.items()
        ):
            raise DrawingFormatError("layout.layer_map 需将图层名映射至标准类别或 ignore")
        self.layer_map = {k.casefold(): v for k, v in layer_map.items()}
        self.min_width = _number(layout.get("min_width_mm", 0), "min_width_mm")
        if self.min_width < 0:
            raise DrawingFormatError("min_width_mm 不可为负")
        if self.min_width:
            self.warn("已启用纸面线宽过滤，细线和线宽未知的图元未参与比较。")
        if "views" in layout and (not isinstance(layout["views"], list) or not layout["views"]):
            raise DrawingFormatError("layout.views 需为非空数组")

    def warn(self, msg):
        if msg not in self.data["warnings"]:
            self.data["warnings"].append(msg)

    def start_pages(self, pages):
        self.source["pages"] = pages
        if pages and "width" in pages[0]:
            for key in ("width", "height"):
                actual = pages[0][key]
                if key in self.sheet and abs(_number(self.sheet[key], key) - actual) > 0.2:
                    self.warn("PDF 首页实际纸幅与配置不一致，采用实际尺寸。")
                self.sheet[key] = actual
        if self.sheet:
            self.data["sheet"] = self.sheet
        specs = self.layout.get("views")
        if not specs:
            specs = [{"id": f"page-{p['page']}", "page": p["page"]} for p in pages]
            self.warn("未划分视图，按整页读取。图框、标题栏或多个视图可能混入，需人工确认分区。")
        for i, spec in enumerate(specs, 1):
            if not isinstance(spec, dict):
                raise DrawingFormatError("每个视图配置须为字典")
            page = spec.get("page", 1)
            if type(page) is not int or not 1 <= page <= len(pages):
                raise DrawingFormatError(f"视图引用的页码 {page} 不存在")
            view = {
                "id": spec.get("id", f"v{i}"),
                "role": spec.get("role", "unknown"),
                "page": page,
                "curves": [],
                "circles": [],
                "dimensions": [],
            }
            if "box" in spec or "bounds_mm" in spec:
                view["box"] = _coords(spec.get("box", spec.get("bounds_mm")), 4)
            scale = spec.get("scale", self.sheet.get("scale"))
            if scale is not None:
                view["scale"] = _number(scale, "scale", positive=True)
            else:
                self.warn("比例未知，保留纸面毫米坐标。请先标定比例再判尺寸或几何。")
            for previous in self.pages.setdefault(page, []):
                if "box" not in view or "box" not in previous:
                    raise DrawingFormatError("同页多视图必须分别给出 box")
                a, b, c, d = previous["box"]
                x, y, u, w = view["box"]
                if max(x, a) < min(c, u) and max(y, b) < min(d, w):
                    self.warn("视图框存在重叠，无法唯一归属的图元已排除，请复核。")
            self.pages[page].append(view)
            self.data["views"].append(view)
        _validate_drawing(self.data)
        if len(self.pages) < len(pages):
            self.warn("部分页面未划分视图，仅解析配置指定的页面。")
        self.tol = min(
            0.02, 0.02 * min((v.get("scale", 1) for v in self.data["views"]), default=1.0)
        )

    def locate(self, page, points):
        hits = []
        partial = False
        for v in self.pages.get(page, []):
            if "box" not in v:
                return v
            left, bottom, right, top = v["box"]
            inside = sum(
                left - 0.001 <= x <= right + 0.001 and bottom - 0.001 <= y <= top + 0.001
                for x, y in points
            )
            if inside == len(points):
                hits.append(v)
            elif inside or any(_crosses_box(a, b, v["box"]) for a, b in pairwise(points)):
                partial = True
        if len(hits) == 1:
            return hits[0]
        key = "ambiguous" if len(hits) > 1 else ("partial" if partial else "outside")
        self.stats[key] += 1
        return None

    def stroke(self, page, style, *, points=None, center=None, diameter=None):
        if style["layer"] == "ignore" or style.get("width_mm", 0) + 0.0001 < self.min_width:
            self.stats["filtered"] += 1
            return
        if center is None:
            if len(points) < 2 or all(p == points[0] for p in points[1:]):
                self.stats["degenerate"] += 1
                return
            view = self.locate(page, points)
            if view is not None:
                view["curves"].append({**style, "points": [_local(view, pt) for pt in points]})
        else:
            x, y = center
            r = diameter / 2
            view = self.locate(page, [center, (x - r, y - r), (x + r, y + r)])
            if view is not None:
                view["circles"].append(
                    {
                        **style,
                        "center": _local(view, center),
                        "diameter": diameter / view.get("scale", 1),
                    }
                )
        if view is not None and style["layer"] == "unknown":
            self.stats["unknown_layer"] += 1

    def text(self, page, entry):
        if not entry["text"].strip():
            return
        self.data.setdefault("texts", []).append(entry)
        entry["page"] = page
        v = self.locate(page, [entry["position_mm"]])
        if v is not None:
            entry["view"] = v["id"]
            entry["text_position"] = _local(v, entry["position_mm"])
        if any(c in entry["text"] for c in "\ufffd□"):
            self.warn("文字中发现缺字或解码异常，请核对原图。")
        match = _LABEL.fullmatch(entry["text"])
        if match:
            symbol = (match["symbol"] or "").upper()
            kind = {"R": "radius", "C": "chamfer", "DP": "depth", "深": "depth", "↧": "depth"}.get(
                symbol
            )
            if symbol and symbol in "⌀ØΦ∅":
                kind = "diameter"
            elif match["suffix"] == "°":
                kind = "angle"
            # A number in a title block, table or transparent text layer is
            # not automatically a dimension. Never infer an anchor from text.
            candidate = {
                **entry,
                "kind": kind or "unknown",
                "uncertain": True,
                "value": float(match["value"].replace(",", ".")),
            }
            if match["q"]:
                candidate["quantity"] = int(match["q"])
            if math.isfinite(candidate["value"]):
                self.data.setdefault("annotation_candidates", []).append(candidate)

    def dimension(self, page, item):
        v = self.locate(page, item.get("points", [item["anchor"]]))
        if v is None:
            item["page"] = page
            self.data.setdefault("unassigned_dimensions", []).append(item)
            self.warn("存在无法唯一归属的尺寸，保留原始纸面测量数据待复核。")
            self.has_unreadable_dims = True
            return
        item["anchor"] = _local(v, item["anchor"])
        if "points" in item:
            item["points"] = [_local(v, xy) for xy in item["points"]]
        if "text_position" in item:
            item["text_position"] = _local(v, item["text_position"])
        if item["kind"] != "angle":
            if "scale" in v:
                item["measured"] /= v["scale"]
            else:
                item.pop("measured", None)
                v["dimensions_readable"] = False
                self.has_unreadable_dims = True
        v["dimensions"].append(item)
        self.has_native_dims = True

    def finish(self):
        for v in self.data["views"]:
            self.stats["fitted_fragments"] += recover_circles(v)
            if not (v["curves"] or v["circles"]):
                self.warn(f"视图 {v['id']} 没有可用的矢量几何，请核查视图区和源文件。")
            for d in v["dimensions"]:
                if d["kind"] not in ("diameter", "radius") or "measured" not in d:
                    continue
                diameter = d["measured"] * (2 if d["kind"] == "radius" else 1)
                targets = [
                    c["id"]
                    for c in v["circles"]
                    if math.dist(c["center"], d["anchor"]) <= 0.03
                    and abs(c["diameter"] - diameter) <= 0.03
                ]
                if len(targets) == 1:
                    d["target"] = targets[0]
            self.stats["circles"] += len(v["circles"])
            self.stats["curves"] += len(v["curves"])
            self.stats["dimensions"] += len(v["dimensions"])
        if self.stats["partial"]:
            self.warn("有图元跨越视图边界且未完全落入框内，已排除，请复核分区。")
        if self.stats["unknown_layer"]:
            self.warn("部分线型缺乏可靠分类，已标记为 unknown。")
        if self.stats["fitted_fragments"]:
            self.warn("有闭合笔画拟合成整圆，请核对拟合误差与实际圆形特征。")
        if not self.has_native_dims:
            self.warn("缺少可验证的原生尺寸关联，普通文字仅供核对，不能自动判定尺寸完整性。")
        elif self.data.get("annotation_candidates"):
            self.warn("原生尺寸外还有疑似标注文字，需核对其是否属于补充尺寸或表格。")
        self.data["dimensions_readable"] = self.has_native_dims and not self.has_unreadable_dims
        self.stats["texts"] = len(self.data.get("texts", []))
        self.stats["annotation_candidates"] = len(self.data.get("annotation_candidates", []))
        self.source["counts"] = dict(self.stats)
        self.source["needs_review"] = bool(self.data["warnings"])
        self.data["geometry_readable"] = bool(self.stats["curves"] or self.stats["circles"])
        _validate_drawing(self.data)
        return self.data


def load_drawing(path, *, layout=None):
    """Return a normalized dictionary. See docs/io2d.md for page and scale rules."""
    path = Path(path)
    suffix = path.suffix.lower()
    if layout is not None and not isinstance(layout, dict):
        raise DrawingFormatError("layout 必须为字典")
    if suffix == ".json":
        if layout:
            raise DrawingFormatError("标准化 JSON 已按视图划分，不再应用 layout")
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        _validate_drawing(data)
        data.setdefault("id", path.stem)
        data.setdefault("units", "mm")
        data.setdefault("warnings", [])
        if not data["views"]:
            data["warnings"].append("图纸没有视图。")
        if not any("dimensions" in v for v in data["views"]) and "dimensions" not in data:
            data["dimensions_readable"] = False
            data["warnings"].append("JSON 没有尺寸字段，无法确认尺寸。")
        return data
    drawing = _Drawing(path, layout or {})
    if suffix == ".dxf":
        from ._io_dxf import read_dxf

        read_dxf(path, drawing)
    elif suffix == ".pdf":
        from ._io_pdf import read_pdf

        read_pdf(path, drawing)
    else:
        raise DrawingFormatError("仅支持标准化 JSON、DXF 和矢量 PDF")
    return drawing.finish()
