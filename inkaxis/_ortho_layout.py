"""First-angle A3 layout. Annotation plans share the same paper coordinates in PDF and DXF."""

from __future__ import annotations

import math
from collections import defaultdict

from shapely.geometry import LineString, Point, box
from shapely.strtree import STRtree


def number(x):
    return f"{x:.6f}".rstrip("0").rstrip(".") or "0"


def fit_scale(size):
    x, y, z = size
    limit = min(320 / max(x + y, 1e-8), 165 / max(y + z, 1e-8))
    power = 10.0 ** math.floor(math.log10(limit))
    return max(p * power for p in (1, 1.5, 2, 2.5, 4, 5, 8) if p * power <= limit + 1e-9)


def paper(view, p):
    return tuple(round(view["box"][k] + p[k] * view["scale"], 7) for k in (0, 1))


def _local(view, p):
    return [round((p[k] - view["box"][k]) / view["scale"], 8) for k in (0, 1)]


def _circle_groups(view):
    groups = defaultdict(list)
    centers = defaultdict(list)
    for c in view["circles"]:
        if c["layer"] == "visible" and not c.get("inferred"):
            groups[c["diameter"]].append(c)
            centers[tuple(c["center"])].append(c)
    for (x, y), stack in sorted(centers.items()):
        r = max(c["diameter"] for c in stack) / 2 + 2.5 / view["scale"]
        for pts in ([[x - r, y], [x + r, y]], [[x, y - r], [x, y + r]]):
            view["curves"].append(
                {
                    "id": f"{view['id']}-M{len(view['curves']) + 1:03d}",
                    "points": pts,
                    "layer": "center",
                    "width_mm": 0.25,
                    "targets": [c["id"] for c in stack],
                }
            )
    return groups, centers


def _linear(view, p, q, axis, offset, meta):
    i = 0 if axis == "x" else 1
    j = 1 - i
    value = round(q[i] - p[i], 6)
    if value <= 1e-7:
        return
    a, b = paper(view, p), paper(view, q)
    level = view["box"][j + (2 if offset > 0 else 0)] + offset
    base = list(a)
    base[j] = level
    marker = list(base)
    marker[i] = (a[i] + b[i]) / 2
    marker[j] += 2.3 if i == 0 else -2.3
    if b[i] - a[i] < max(8, 2.4 * len(number(value)) + 3):
        # A short first interval has room on the datum side of the chain.
        outside = -1 if meta["type"] == "center_location" and p[i] == 0 else 1
        marker[i] = (a[i] if outside < 0 else b[i]) + outside * (5 + len(number(value)))
    d = {
        "kind": "linear",
        "axis": axis,
        "quantity": 1,
        "text": number(value),
        "value": value,
        "measured": value,
        "points": [list(p), list(q)],
        "anchor": [(p[k] + q[k]) / 2 for k in (0, 1)],
        "base_mm": base,
        "text_position": _local(view, marker),
        "binding": meta,
    }
    view["dimensions"].append(d)


def _locate(view, centers, warnings):
    # A minimal dimension chain starts at the datum. Omit a chain if adjacent
    # positions leave insufficient text space or too many witness lines.
    for i, axis in enumerate(("x", "y")):
        sign = 1 if i else -1
        if i and view["role"] == "left":
            sign = -1
        bound = view["size_mm"][1 - i] if sign > 0 else 0
        points = {}
        for p in sorted(centers, key=lambda p: abs(p[1 - i] - bound)):
            if 1e-6 < p[i] < view["size_mm"][i] - 1e-6:
                points.setdefault(p[i], p)
        if not points:
            continue
        ordered = sorted(points)
        # Keep the reliable part of a dense chain. Never infer a position
        # from the most common pattern or merge two distinct centre positions.
        skipped = 0
        start = [0.0, 0.0]
        start[1 - i] = bound
        for index, key in enumerate(ordered):
            end = points[key]
            delta = end[i] - start[i]
            if index >= 7 or (
                index > 0 and delta * view["scale"] < max(8, 2.4 * len(number(delta)) + 3)
            ):
                skipped += 1
                continue
            _linear(
                view,
                start,
                end,
                axis,
                sign * 12,
                {"type": "center_location", "axis": axis, "ids": [c["id"] for c in centers[end]]},
            )
            start = end
        if skipped:
            warnings.append(
                f"{view['id']} 的 {axis.upper()} 向有 {skipped} 处圆心位置过密，定位尺寸待补。"
            )


def _diameters(view, groups, warnings):
    if not groups:
        return
    x0, y0, x1, y1 = view["box"]
    # The entire lower-right quadrant is free in first-angle projection.
    # Narrow top views can route their labels outside the part into this space.
    margin = 65 if view["role"] == "top" else (38 if view["role"] == "left" else 10)
    safe = box(max(29, x0 - 10), max(46, y0 - 8), min(406, x1 + margin), min(283, y1 + 9))
    obstacles = [LineString([paper(view, p) for p in c["points"]]) for c in view["curves"]]
    obstacles.extend(
        Point(paper(view, c["center"])).buffer(c["diameter"] * view["scale"] / 2)
        for c in view["circles"]
    )
    for d in view["dimensions"]:
        a, b = (paper(view, p) for p in d["points"])
        base = d["base_mm"]
        label = paper(view, d["text_position"])
        tw = 1.2 * len(d["text"]) + 1
        dx, dy = (tw, 2) if d["axis"] == "x" else (2, tw)
        obstacles.append(box(label[0] - dx, label[1] - dy, label[0] + dx, label[1] + dy))
        ends = []
        for p in (a, b):
            end = (p[0], base[1]) if d["axis"] == "x" else (base[0], p[1])
            ends.append(end)
            if p != end:
                obstacles.append(LineString([p, end]))
        obstacles.append(LineString(ends))
    occupied = []
    tree = STRtree(obstacles)
    for diameter, cs in sorted(groups.items(), reverse=True):
        text = (f"{len(cs)}×" if len(cs) > 1 else "") + "Ø" + number(diameter)
        width = max(9, len(text) * 2.25 + 1.2)
        r = diameter * view["scale"] / 2
        best = None
        for c in cs[:10]:
            x, y = paper(view, c["center"])
            for ext in (7, 12, 18, 25, 33, 45, 58):
                for angle in (45, 135, -45, -135, 30, 150, -30, -150, 60, 120, -60, -120):
                    u, v = math.cos(math.radians(angle)), math.sin(math.radians(angle))
                    sign = 1 if u > 0 else -1
                    tip = (x + u * r, y + v * r)
                    elbow = (x + u * (r + ext), y + v * (r + ext))
                    end = (elbow[0] + width * sign, elbow[1])
                    marker = ((end[0] + elbow[0]) / 2, elbow[1] + 2.4)
                    rect = box(
                        min(elbow[0], end[0]) - 0.7,
                        end[1] - 0.7,
                        max(elbow[0], end[0]) + 0.7,
                        end[1] + 5.0,
                    )
                    if not safe.covers(rect):
                        continue
                    leader = LineString([(tip[0] + u * 0.05, tip[1] + v * 0.05), elbow])
                    hits = len(tree.query(rect, predicate="intersects"))
                    clashes = sum(rect.intersects(o) or leader.intersects(o) for o in occupied)
                    cost = (
                        100 * hits
                        + 200 * clashes
                        + 3 * len(tree.query(leader, predicate="intersects"))
                        + ext / 10
                    )
                    if best is None or cost < best[0]:
                        best = (cost, c, angle, tip, elbow, end, marker, rect, leader)
                    if cost < 1:
                        break
                if best and best[0] < 1:
                    break
            if best and best[0] < 1:
                break
        if not best or best[0] >= 100:
            warnings.append(f"{view['id']} 的 {text} 无安全引注空间，待补标。")
            continue
        cost, c, angle, tip, elbow, end, marker, rect, leader = best
        occupied.extend([rect, leader])
        p = _local(view, tip)
        q = [2 * x - y for x, y in zip(c["center"], p)]
        ids = [g["id"] for g in cs]
        view["dimensions"].append(
            {
                "kind": "diameter",
                "quantity": len(cs),
                "text": text,
                "value": diameter,
                "measured": diameter,
                "points": [p, q],
                "anchor": c["center"],
                "target": c["id"],
                "targets": ids,
                "leader_mm": [list(tip), list(elbow), list(end)],
                "text_position": _local(view, marker),
                "leader_angle_deg": angle,
                "binding": {"type": "projected_circle", "ids": ids},
            }
        )


def arrange(views, model, scale, warnings):
    x, y, z = (v * scale for v in model["size_mm"])
    a = 45 + (320 - x - y) / 2
    b = 70 + (165 - y - z) / 2
    front, top, _left = views
    for view, (x0, y0) in zip(views, ((a, b + y + 25), (a, b), (a + x + 35, b + y + 25)), strict=True):
        w, h = view["size_mm"]
        view["box"] = [
            round(v, 6) for v in (x0, y0, x0 + max(0.001, w * scale), y0 + max(0.001, h * scale))
        ]
    w, h = front["size_mm"]
    # Encode support planes explicitly. These are overall extents from the 3D model.
    _linear(front, [0, h], [w, h], "x", 15, {"type": "extent", "axis": "X"})
    _linear(front, [0, 0], [0, h], "y", -15, {"type": "extent", "axis": "Z"})
    _linear(top, [0, 0], [0, top["size_mm"][1]], "y", -15, {"type": "extent", "axis": "Y"})
    for view in views:
        groups, centers = _circle_groups(view)
        _locate(view, centers, warnings)
        _diameters(view, groups, warnings)
        for i, d in enumerate(view["dimensions"], 1):
            d["id"] = f"{view['id']}-D{i:03d}"
