"""Normalize dimension facts while keeping raw, local and registered evidence separate."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

IDENTITY = [[1, 0, 0], [0, 1, 0]]
N = r"(\d+(?:[.,]\d+)?)"
DIA = r"(?:⌀|Ø|Φ|∅|%%C|<O>|直径|孔径)"
SYMBOLS = {"diameter": "⌀", "radius": "R", "chamfer": "C", "angle": "°"}
NAMES = {
    "diameter": "直径",
    "radius": "半径",
    "chamfer": "倒角边长",
    "angle": "角度",
    "linear": "线性尺寸",
    "depth": "深度",
    "quantity": "数量",
    "through": "贯通",
    "bottom": "孔底形式",
    "through_diameter": "导孔直径",
    "side": "开口面",
    "bore_diameter": "沉孔直径",
}
ALIASES = {
    "bore_depth": "depth",
    "pilot_diameter": "through_diameter",
    "included_angle": "angle",
    "drill_angle": "angle",
    "mouth_diameter": "bore_diameter",
}
KINDS = {"linear", "radius", "diameter", "chamfer", "angle", "depth"}


def number(value):
    if isinstance(value, bool):
        return None
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return v if math.isfinite(v) else None


def point(p):
    if not isinstance(p, (list, tuple)) or len(p) != 2:
        return None
    x, y = map(number, p)
    return None if x is None or y is None else (x, y)


def transform(p, matrix):
    if p is None:
        return None
    return point([r[0] * p[0] + r[1] * p[1] + r[2] for r in matrix])


def is_rigid(matrix):
    if not isinstance(matrix, (list, tuple)) or len(matrix) != 2:
        return False
    for row in matrix:
        if not isinstance(row, (list, tuple)) or len(row) != 3:
            return False
        if any(not isinstance(x, (float, int)) or number(x) is None for x in row):
            return False
        if abs(math.hypot(*row[:2]) - 1) > 1e-5:
            return False
    (a, b, _), (c, d, _) = matrix
    return abs(a * c + b * d) < 1e-5


def _extract(pattern, text):
    found = re.search(pattern, text)
    if found:
        return number(found[1].replace(",", "."))
    return None


def _parse_text(text, kind):
    """Read only narrow, explicit callout forms. Do not mine arbitrary notes for numbers."""
    s = text.upper().strip().strip("()（）").strip()
    s = re.sub(DIA, "⌀", s).replace("%%D", "°").replace("深度", "深")
    fields = {}
    quantity = re.match(r"^(\d+)\s*(?:[-×X*]\s*)(?=[⌀RC⌴⌵]|\d+(?![^°]*°))", s)
    if quantity and not (kind == "chamfer" and re.search(r"^\d+\s*[×X]\s*45°", s)):
        fields["quantity"] = int(quantity[1])
        s = s[quantity.end() :]
    bare = re.sub(r"^(?:⌴|⌵|深|DP|↧)\s*", "", s)
    first = re.match(r"[⌀RC]?\s*" + N, bare)
    if first:
        fields["value"] = number(first[1].replace(",", "."))
        extra = bare[first.end() :]
        if kind in {"diameter", "chamfer"}:
            depth = _extract(r"(?:深|DEPTH|DP|↧)\s*" + N, extra)
            second = _extract("⌀" + r"\s*" + N, extra)
            angle = _extract(N + r"\s*(?:°|DEG)", extra)
            if depth is not None:
                fields["depth"] = depth
            if angle is not None:
                fields["angle"] = angle
            if second is not None:
                fields["bore_diameter" if re.search(r"⌴|⌵|沉孔", extra) else "through_diameter"] = second
            if re.search(r"通|THRU|THROUGH", extra):
                fields["through"] = True
            if re.search(r"平底|FLAT", extra):
                fields["bottom"] = "flat"
            if re.search(r"反面|\bREV\b", extra):
                fields["side"] = "back"
    return fields, bare


def _fields(raw, kind, text):
    fields = {}
    pending = raw.get("uncertain", False)
    uncertain = (
        {ALIASES.get(k, k) for k in pending}
        if isinstance(pending, list)
        else ({"*"} if pending else set())
    )
    if "measured" in raw and number(raw["measured"]) is None:
        uncertain.add("measured")
    for key in ("value", "depth", "through_diameter", "angle", "quantity", "bore_diameter", *ALIASES):
        if key in raw:
            name = ALIASES.get(key, key)
            fields[name] = number(raw[key])
            if fields[name] is None:
                uncertain.add(name)
    for key in ("side", "through", "bottom"):
        if key in raw:
            if (
                (key == "through" and isinstance(raw[key], bool))
                or (key == "side" and raw[key] in ("front", "back"))
                or (key == "bottom" and raw[key] in ("flat", "drill", "through"))
            ):
                fields[key] = raw[key]
            else:
                uncertain.add(key)
    syntax = []
    if text and "<>" not in text:
        found, bare = _parse_text(text, kind)
        if "value" not in found or re.search(
            r'[□�？?″"]|(?:\d\s*)(?:cm|in(?:ch)?|ft|厘米|英寸)|±|\+\s*\d|[hH]\d+', text, re.IGNORECASE
        ):
            uncertain.add("value")
        else:
            fields.update(found)  # displayed number takes precedence over a cached nominal
            symbol = SYMBOLS.get(kind)
            if symbol and not (
                bare.startswith(symbol)
                or (kind == "angle" and re.search(r"°|DEG", bare))
                or (kind == "chamfer" and re.search(r"[×X]\s*\d+°", bare))
            ):
                syntax.append(("dimension_symbol", f"请核对{NAMES[kind]}标记 {symbol}。"))
            if re.search(r"\d[,，]\d", text):
                syntax.append(("decimal_comma", "请检查小数分隔符，按本题格式使用小数点。"))
    if fields.get("value") is None:
        uncertain.add("value")
    fields.setdefault("quantity", 1)
    q = fields["quantity"]
    if not q or q < 1 or q != int(q):
        uncertain.add("quantity")
    else:
        fields["quantity"] = int(q)
    return fields, syntax, uncertain


@dataclass
class Dim:
    raw: dict
    id: str
    kind: str
    fields: dict
    syntax: list
    uncertain: set
    targets: tuple
    keys: frozenset
    anchor: tuple | None
    points: list
    axis: str | None
    measured: float | None
    text: str
    members: list = field(default_factory=list)
    invalid: str | None = None
    sources: dict = field(default_factory=dict)
    measured_target: str | None = None

    @property
    def span(self):
        if self.kind == "linear" and self.points and self.axis in ("x", "y"):
            j = "xy".index(self.axis)
            return tuple(sorted(p[j] for p in self.points))
        return None

    @property
    def deferred(self):
        return self.invalid or bool(
            self.uncertain & {"*", "target", "targets", "anchor", "points", "measured"}
        )


def _witnesses(raw, matrix):
    pts = raw.get("points") or []
    points = list(map(point, pts)) if len(pts) == 2 else []
    if None in points:
        points = []
    axis = str(raw.get("axis", "")).lower()
    measured = number(raw.get("measured"))
    if points and raw.get("kind") == "linear":
        dx, dy = (points[1][j] - points[0][j] for j in range(2))
        if not axis:
            axis = "x" if abs(dy) < 1e-8 else "y" if abs(dx) < 1e-8 else ""
        if measured is None:
            if axis in ("x", "y"):
                measured = abs(dx if axis == "x" else dy)
            elif axis == "aligned":
                measured = math.hypot(dx, dy)
    if axis in ("x", "y"):
        i = "xy".index(axis)
        axis = "x" if abs(matrix[1][i]) < 1e-6 else "y" if abs(matrix[0][i]) < 1e-6 else None
    else:
        axis = None
    reg = [transform(p, matrix) for p in points]
    return (reg if None not in reg else []), axis, number(measured)


def _same_stack(circles, target, tol):
    """Expand only an unambiguous group with matching diameter, layer and coaxial steps."""

    def stack(c):
        center = point(c.get("center"))
        if center is None:
            return []
        return sorted(
            (str(k.get("layer", "unknown")), number(k["diameter"]))
            for k in circles.values()
            if point(k.get("center")) is not None and math.dist(center, point(k["center"])) <= tol
        )

    def identical(a, b):
        return len(a) == len(b) and all(
            la == lb and da is not None and db is not None and abs(da - db) <= tol
            for (la, da), (lb, db) in zip(a, b)
        )

    source = circles[target]
    expected = stack(source)
    return tuple(
        k
        for k, c in circles.items()
        if expected
        and c.get("layer") == source.get("layer")
        and abs(c["diameter"] - source["diameter"]) <= tol
        and identical(stack(c), expected)
    )


def measure_circles(dim, circles, targets):
    """A single leader gets at most one discrepancy, located on the worst member."""
    if dim.kind not in {"diameter", "radius"} or dim.fields.get("value") is None:
        return
    value = dim.fields["value"]
    for key in targets:
        dia = number(circles.get(key, {}).get("diameter"))
        if dia is None:
            continue
        actual = dia if dim.kind == "diameter" else dia / 2
        if dim.measured is None or abs(actual - value) > abs(dim.measured - value):
            dim.measured, dim.measured_target = actual, key


def normalize(view, circle_map, matrix, tol, *, reference=False):
    """Map circle keys to the reference namespace, never trust source ID equality."""
    circles = {c["id"]: c for c in view.get("circles", [])}
    curves = {c["id"]: c for c in view.get("curves", [])}
    dims = []
    for raw in view.get("dimensions", []):
        text = str(raw.get("text") or "").strip()
        if raw.get("reference") or raw.get("is_reference") or re.fullmatch(r"[（(].*[）)]", text):
            continue
        kind = raw.get("kind")
        if kind not in KINDS:
            continue
        data, syntax, uncertain = _fields(raw, kind, text)
        if (
            raw.get("picture_text")
            and _parse_text(raw["picture_text"], kind)[0] != _parse_text(text, kind)[0]
        ):
            uncertain.add("value")
        anchor = point(raw.get("anchor"))
        pts, axis, measured = _witnesses(raw, matrix)
        targets = list(raw.get("targets") or [])
        if raw.get("target") is not None:
            targets.insert(0, raw["target"])
        targets = tuple(dict.fromkeys(targets))
        pilot = raw.get("pilot_target")
        if pilot:
            bore = circles.get(pilot)
            if (
                not bore
                or not anchor
                or not data.get("through_diameter")
                or data.get("side") != "back"
                or math.dist(anchor, bore["center"]) > tol
                or abs(data["through_diameter"] - bore["diameter"]) > tol
            ):
                uncertain.add("target")
        if not targets and not pilot and anchor and kind in {"diameter", "radius", "depth"}:
            nearby = [
                k
                for k, c in circles.items()
                if (p := point(c.get("center"))) and math.dist(anchor, p) <= tol + 1e-8
            ]
            if len(nearby) == 1:
                targets = tuple(nearby)
            elif len(nearby) > 1:
                uncertain.add("target")
        # A candidate's printed quantity must never determine the expected membership.
        if (
            reference
            and kind == "diameter"
            and len(targets) == 1
            and targets[0] in circles
            and (data["quantity"] or 0) > 1
        ):
            # Identity of repeated nominal reference features is independent of
            # the tolerance accepted on a student's sketch.
            peers = _same_stack(circles, targets[0], 1e-6)
            if len(peers) == data["quantity"]:
                targets = peers
            elif len(peers) > data["quantity"]:
                uncertain.add("target")
        keys = frozenset(circle_map[t] for t in targets if circle_map.get(t) is not None)
        dim = Dim(
            raw,
            raw["id"],
            kind,
            data,
            syntax,
            uncertain,
            targets,
            keys,
            transform(anchor, matrix),
            pts,
            axis,
            measured,
            text,
        )
        if targets and all(t in curves for t in targets):
            # Curve IDs are local. Only compare by a registered geometric witness.
            if not dim.points and not dim.anchor and len(targets) == 1:
                path = curves[targets[0]].get("points", [])
                if len(path) >= 2:
                    pair = [transform(point(p), matrix) for p in [path[0], path[-1]]]
                    if None not in pair and pair[0] != pair[1]:
                        dim.points = pair
        elif targets and len(keys) != len(targets):
            dim.invalid = "关联孔缺失或未能配对，请先核实孔和引线。"
        if not (keys or dim.anchor or dim.points):
            dim.invalid = "缺少可配准的被测对象、锚点或测量端点，请核对引线。"
        measure_circles(dim, circles, targets)
        if (
            reference
            and dim.measured is not None
            and data.get("value") is not None
            and abs(dim.measured - data["value"]) > tol + 1e-8
        ):
            dim.invalid = "参考尺寸的注值与实测不符，需先确认参考图。"
        dims.append(dim)
    return dims
