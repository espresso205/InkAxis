"""Bidirectional point-to-segment evidence with a finite tolerance band."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import shapely

LAYERS = ("visible", "hidden", "center", "hatch", "unknown")
WEIGHT = {"visible": 1, "hidden": 1, "center": 0.5, "hatch": 0.5, "unknown": 0.5}
NAMES = {
    "visible": "实线",
    "hidden": "虚线",
    "center": "中心线",
    "hatch": "剖面线",
    "unknown": "未识别图线",
}


def layer(item):
    name = item.get("layer")
    return name if name in LAYERS else "unknown"


def harmonic(a, b):
    return 2 * a * b / (a + b) if a and b else 0.0


def quality(distance, tolerance):
    """Full credit up to tolerance, zero at three tolerances and beyond."""
    return np.clip(1.5 - 0.5 * np.asarray(distance) / tolerance, 0, 1)


@dataclass
class Segments:
    shape: object
    start: np.ndarray
    delta: np.ndarray
    length: np.ndarray
    owner: np.ndarray
    styles: np.ndarray
    tree: object

    @classmethod
    def build(cls, shape, pose=None):
        a = np.vstack([p[:-1] for p in shape.points]) if shape.points else np.empty((0, 2))
        b = np.vstack([p[1:] for p in shape.points]) if shape.points else np.empty((0, 2))
        if pose is not None:
            a, b = pose.transform(a), pose.transform(b)
        owner = np.repeat(np.arange(len(shape.points)), [len(p) - 1 for p in shape.points])
        styles = np.array([LAYERS.index(layer(c)) for c in shape.curves], int)[owner]
        lines = shapely.linestrings(np.stack((a, b), axis=1))
        return cls(shape, a, b - a, np.linalg.norm(b - a, axis=1), owner, styles, shapely.STRtree(lines))


def _sample(src, tol):
    # Stratified midpoints ensure split/merged straight strokes compare identically.
    step = max(tol * 0.8, src.length.sum() / 150_000)
    n = np.clip(np.ceil(src.length / step), 2, 4096).astype(int)
    seg = np.repeat(np.arange(len(n)), n)
    t = (np.arange(len(seg)) + 0.5 - np.repeat(n.cumsum() - n, n)) / n[seg]
    xy = src.start[seg] + t[:, None] * src.delta[seg]
    return xy, seg, src.length[seg] / n[seg]


def _nearest(src, dst, xy, seg, tol):
    # Distances saturate at 3*tolerance. Query segments within this support, then
    # require compatible tangents so an intersecting edge cannot fill a missing wall.
    d = np.full(len(seg), 3 * tol, dtype=float)
    same = np.full(len(seg), -1, int)
    other = same.copy()
    if not len(dst.owner):
        return d, same, other
    for first in range(0, len(seg), 8192):
        i, j = dst.tree.query(
            shapely.points(xy[first : first + 8192]), predicate="dwithin", distance=3 * tol
        )
        i += first
        tangent = np.einsum("ij,ij->i", src.delta[seg[i]], dst.delta[j])
        ok = np.abs(tangent) >= 0.94 * src.length[seg[i]] * dst.length[j]
        i, j = i[ok], j[ok]
        if not len(i):
            continue
        rel = xy[i] - dst.start[j]
        v = dst.delta[j]
        t = np.clip(np.einsum("ij,ij->i", rel, v) / dst.length[j] ** 2, 0, 1)
        distance = np.linalg.norm(rel - t[:, None] * v, axis=1)
        a, b = src.styles[seg[i]], dst.styles[j]
        compatible = (a == b) | (a == 4) | (b == 4)
        for mask, out in [(compatible, same), (~compatible & (distance <= tol + 1e-9), other)]:
            if not mask.any():
                continue
            k = np.flatnonzero(mask)
            k = k[np.lexsort((j[k], distance[k], i[k]))]
            k = k[np.r_[True, np.diff(i[k]) != 0]]
            out[i[k]] = dst.owner[j[k]]
            if out is same:
                d[i[k]] = distance[k]
    return d, same, other


def _dominant(owners):
    present = owners[owners >= 0]
    if not len(present):
        return None
    ids, counts = np.unique(present, return_counts=True)
    return int(ids[counts.argmax()])


def _gap(xy, missing, weights):
    """Return the longest continuous out-of-band interval in reference coordinates."""
    boundaries = np.diff(np.r_[False, missing, False].astype(int))
    starts, ends = np.flatnonzero(boundaries == 1), np.flatnonzero(boundaries == -1)
    prefix = np.r_[0, weights.cumsum()]
    k = np.argmax(prefix[ends] - prefix[starts])
    return xy[[starts[k], ends[k] - 1]].round(5).tolist()


def _direction(src, dst, tol, reverse):
    summaries, defects = {}, []
    if not len(src.owner):
        return summaries, defects
    xy, seg, weights = _sample(src, tol)
    d, same, other = _nearest(src, dst, xy, seg, tol)
    owners = src.owner[seg]
    hit = d <= tol + 1e-9
    coverage = np.bincount(owners, weights=weights * hit)
    total = np.bincount(owners, weights=weights)
    q = np.bincount(owners, weights=weights * quality(d, tol)) / total
    offsets = np.r_[0, np.bincount(owners).cumsum()]
    for i, stroke in enumerate(src.shape.curves):
        name = layer(stroke)
        stats = summaries.setdefault(name, {"length": 0.0, "covered": 0.0, "credit": 0.0, "count": 0})
        stats["length"] += float(total[i])
        stats["covered"] += float(coverage[i])
        stats["credit"] += float(q[i])
        stats["count"] += 1
        if total[i] - coverage[i] < 1e-8:
            continue
        sl = slice(offsets[i], offsets[i + 1])
        ratio = float(coverage[i] / total[i])
        alt = float(weights[sl][other[sl] >= 0].sum() / total[i])
        wrong = ratio < 0.35 and alt >= 0.65
        j = _dominant(other[sl] if wrong else same[sl][hit[sl]])
        match = dst.shape.curves[j] if j is not None else None
        ref, cand = (match, stroke) if reverse else (stroke, match)
        key = {"ref_id": ref and ref["id"], "cand_id": cand and cand["id"]}
        if wrong:
            code = "wrong_line_type"
            msg = f"请把{NAMES[layer(cand)]}改为{NAMES[layer(ref)]}，并核对遮挡关系。"
        elif ratio < 0.35:
            code = "extra_line" if reverse else "missing_line"
            msg = f"请核对多出的{NAMES[name]}。" if reverse else f"请补画缺失的{NAMES[name]}。"
        else:
            code = "long_line" if reverse else "short_line"
            msg = (
                f"{NAMES[name]}有多画的部分，请缩短或检查位置。"
                if reverse
                else (f"{NAMES[name]}未覆盖参考线全长，请核对端点和中间缺口。")
            )
        defects.append(
            dict(
                code=code,
                severity="error",
                message=msg,
                **key,
                expected=layer(ref) if ref else None,
                actual=layer(cand) if cand else None,
                side="candidate" if reverse else "reference",
                span=_gap(xy[sl], ~hit[sl], weights[sl]),
                coverage=round(ratio, 6),
                cross_coverage=round(alt, 6),
                uncovered_mm=round(float(total[i] - coverage[i]), 5),
            )
        )
    return summaries, defects


def compare_lines(r, c, pose, tol):
    a, b = Segments.build(r), Segments.build(c, pose)
    recalls, missing = _direction(a, b, tol, False)
    precisions, extra = _direction(b, a, tol, True)
    # Merge split candidate strokes under the same incorrect reference stroke.
    # If the reference already has a correct match, the second stroke is extra.
    classified = {i["ref_id"]: i for i in missing if i["code"] == "wrong_line_type"}
    issues = list(missing)
    for issue in extra:
        if issue["code"] == "wrong_line_type":
            reference = classified.get(issue["ref_id"])
            if reference:
                ids = reference.setdefault("cand_ids", [reference["cand_id"]])
                if issue["cand_id"] not in ids:
                    ids.append(issue["cand_id"])
                continue
            issue.update(code="extra_line", message="多余笔画与另一线型重合，请核对是否重复描绘。")
        issues.append(issue)
    layers, credit, weight = {}, 0.0, 0.0
    for name in LAYERS:
        m, n = recalls.get(name), precisions.get(name)
        if not m and not n:
            continue
        recall = m["covered"] / m["length"] if m else None
        precision = n["covered"] / n["length"] if n else None
        qr = m["credit"] / m["count"] if m else None
        qp = n["credit"] / n["count"] if n else None
        # A missing side has zero score, while an unlabeled stroke may be a
        # geometric match on a known layer. Its style must be reviewed separately.
        scores = [q for q in (qr, qp) if q is not None]
        score = sum(scores) / len(scores)
        layers[name] = {
            "recall": recall,
            "precision": precision,
            "f1": harmonic(precision, recall),
            "ref_count": m["count"] if m else 0,
            "cand_count": n["count"] if n else 0,
            "ref_length_mm": m["length"] if m else 0.0,
            "cand_length_mm": n["length"] if n else 0.0,
            "recall_credit": qr,
            "precision_credit": qp,
            "score": round(100 * score, 6),
        }
        credit += WEIGHT[name] * score
        weight += WEIGHT[name]
    return layers, credit / weight if weight else None, issues
