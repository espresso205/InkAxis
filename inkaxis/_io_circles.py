"""Conservative recognition of disjoint, nearly circular stroke loops."""

from __future__ import annotations

from collections import defaultdict
from math import atan2, dist, pi, radians, tau


def _fit(points):
    # A polygon through four equidistant vertices is not a circle. Require
    # dense coverage and a single monotone sweep as well as a small residual.
    if len(points) < 17:
        return None
    xy = points[:-1]
    xs, ys = zip(*xy)
    x0, y0 = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    cx, cy = max(xs) - x0, max(ys) - y0
    if min(cx, cy) < 1e-6 or abs(cx - cy) > max(cx, cy) * 0.04:
        return None

    # Least squares, translated before fitting for large page offsets.
    import numpy as np

    uv = np.asarray(xy) - [x0, y0]
    matrix = np.column_stack((2 * uv, np.ones(len(uv))))
    abc, _, rank, _ = np.linalg.lstsq(matrix, np.sum(uv**2, axis=1), rcond=None)
    if rank != 3:
        return None
    center = [float(x0 + abc[0]), float(y0 + abc[1])]
    radii = [dist(center, point) for point in xy]
    radius = sum(radii) / len(radii)
    residual = max(abs(r - radius) for r in radii)
    if residual > 0.0035 * radius:
        return None
    angles = [atan2(y - center[1], x - center[0]) for x, y in xy]
    steps = [(b - a + pi) % tau - pi for a, b in zip(angles, angles[1:] + angles[:1])]
    if max(abs(step) for step in steps) > radians(24):
        return None
    if abs(abs(sum(steps)) - tau) > 1e-4 or sum(map(abs, steps)) > tau + 1e-4:
        return None
    return center, 2 * radius, residual


def recover_circles(view):
    """Replace only whole closed loops. Keep fragment IDs for feedback."""
    curves = view["curves"]
    adjacency = defaultdict(list)
    ends = {}
    scale = view.get("scale", 1.0)
    for i, curve in enumerate(curves):
        if curve["layer"] in {"hatch", "center"}:
            continue
        style = (curve["layer"], curve.get("source_layer"), curve.get("width_mm"))
        p = curve["points"]
        # Snap only endpoints. The fit below still uses original coordinates.
        ends[i] = tuple((style, round(x * scale, 3), round(y * scale, 3)) for x, y in (p[0], p[-1]))
        for key in ends[i]:
            adjacency[key].append(i)

    seen, removed = set(), set()
    for i, (start, end) in ends.items():
        if i in seen:
            continue
        seen.add(i)
        chain = [i]
        pts = list(curves[i]["points"])
        while end != start and len(adjacency[end]) == 2:
            a, b = adjacency[end]
            next_id = b if a == chain[-1] else a
            if next_id in seen:
                break
            seen.add(next_id)
            chain.append(next_id)
            first, last = ends[next_id]
            other = curves[next_id]["points"]
            if first == end:
                end = last
                pts.extend(other[1:])
            else:
                end = first
                pts.extend(other[-2::-1])
        if end != start or len(pts) < 17:
            continue
        if dist(pts[0], pts[-1]) > 0.0015 / scale:
            continue
        fit = _fit(pts)
        if fit is None:
            continue
        center, diameter, residual = fit
        circle = {key: val for key, val in curves[i].items() if key != "points"}
        circle.update(
            center=center,
            diameter=diameter,
            fit_error_mm=residual,
            source_ids=[curves[j]["id"] for j in chain],
            inferred=True,
        )
        view["circles"].append(circle)
        removed.update(chain)
    if removed:
        view["curves"] = [c for i, c in enumerate(curves) if i not in removed]
    return len(removed)
