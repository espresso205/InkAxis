"""Deterministic comparison of normalized engineering views. See docs/geometry.md."""

from __future__ import annotations

import math

import numpy as np
from scipy.optimize import linear_sum_assignment
from scipy.spatial.distance import cdist

from ._geometry_align import Shape, register
from ._geometry_lines import NAMES, compare_lines, harmonic, layer, quality
from ._geometry_projection import check_layout


def _pairs(cost, limit):
    """One-to-one partial assignment with an independent reject option for each row."""
    n, m = cost.shape
    dummy = np.full((n, n), limit)
    left, right = linear_sum_assignment(np.hstack([cost, dummy]))
    return {int(i): int(j) for i, j in zip(left, right) if j < m and cost[i, j] < limit}


def disk_iou(r, s, d):
    """Area overlap of two filled circles. Concentric steps are scored separately."""
    if d >= r + s:
        return 0.0
    if d <= abs(r - s):
        return (min(r, s) / max(r, s)) ** 2

    def segment(a, b):
        phi = math.acos(max(-1, min(1, (d * d + a * a - b * b) / (2 * d * a))))
        return a * a * (phi - math.sin(phi) * math.cos(phi))

    overlap = segment(r, s) + segment(s, r)
    return min(1.0, max(0.0, overlap / (math.pi * (r * r + s * s) - overlap)))


def _circles(r, c, pose, tol):
    rows, issues = [], []
    n, m = len(r.circles), len(c.circles)
    if not n + m:
        return [], None, {}, []
    candidate = pose.transform(c.centers)
    center = cdist(r.centers, candidate)
    diameter = np.abs(r.diam[:, None] - c.diam)
    gate = np.maximum(8 * tol, 0.65 * np.maximum(r.diam[:, None], c.diam))
    cost = center / gate + 0.65 * diameter / np.maximum(8 * tol, np.maximum(r.diam[:, None], c.diam))
    # Reject implausibly distant pairs, so a stray circle cannot cancel a missing one.
    cost[center > gate] = 2
    paired = _pairs(cost, 1.1)
    used = set(paired.values())
    credit = 0.0
    correct = 0
    for i, a in enumerate(r.circles):
        if i not in paired:
            issues.append(
                {
                    "code": "missing_circle",
                    "severity": "error",
                    "ref_id": a["id"],
                    "expected": {"center": r.centers[i].tolist(), "diameter": float(r.diam[i])},
                    "message": f"参考图的直径 {r.diam[i]:g} mm 圆未匹配，请检查是否漏画。",
                }
            )
            rows.append({"ref": a["id"], "cand": None, "center_error": None, "diameter_error": None})
            continue
        j = paired[i]
        b = c.circles[j]
        ids = {"ref_id": a["id"], "cand_id": b["id"]}
        de, ce = float(diameter[i, j]), float(center[i, j])
        style_ok = None if "unknown" in {layer(a), layer(b)} else layer(a) == layer(b)
        if ce > tol + 1e-9:
            issues.append(
                dict(
                    code="circle_center_error",
                    severity="error",
                    **ids,
                    expected=r.centers[i].tolist(),
                    actual=candidate[j].round(8).tolist(),
                    error_mm=round(ce, 8),
                    message=f"圆心偏移 {ce:.3f} mm，请核对定位基准。",
                )
            )
        if de > tol + 1e-9:
            issues.append(
                dict(
                    code="circle_diameter_error",
                    severity="error",
                    **ids,
                    expected=float(r.diam[i]),
                    actual=float(c.diam[j]),
                    error_mm=round(de, 8),
                    message=f"直径相差 {de:.3f} mm，请核对圆的大小。",
                )
            )
        if style_ok is False:
            issues.append(
                dict(
                    code="wrong_line_type",
                    severity="error",
                    **ids,
                    expected=layer(a),
                    actual=layer(b),
                    message=f"请把圆的{NAMES[layer(b)]}改为{NAMES[layer(a)]}，核查孔的开口面。",
                )
            )
        q = float(0.5 * (quality(ce, tol) + quality(de, tol)))
        if style_ok is not None:
            q = 0.8 * q + 0.2 * style_ok
        credit += q
        good = max(de, ce) <= tol + 1e-9 and style_ok is not False
        correct += int(good)
        rows.append(
            {
                "ref": a["id"],
                "cand": b["id"],
                "center_error": round(ce, 8),
                "diameter_error": round(de, 8),
                "layer_match": style_ok,
                "disk_iou": round(disk_iou(float(r.diam[i]) / 2, float(c.diam[j]) / 2, ce), 8),
                "ref_diameter": float(r.diam[i]),
                "cand_diameter": float(c.diam[j]),
                "ref_center": r.centers[i].round(7).tolist(),
                "cand_center": candidate[j].round(7).tolist(),
                "score": round(100 * q, 6),
            }
        )
    for j, b in enumerate(c.circles):
        if j not in used:
            issues.append(
                {
                    "code": "extra_circle",
                    "severity": "error",
                    "cand_id": b["id"],
                    "actual": {
                        "center": candidate[j].round(8).tolist(),
                        "diameter": float(c.diam[j]),
                    },
                    "message": f"直径 {c.diam[j]:g} mm 的圆未在参考图中匹配，请核对多画的圆。",
                }
            )
            rows.append({"ref": None, "cand": b["id"], "center_error": None, "diameter_error": None})
    p, rec = correct / m if m else None, correct / n if n else None
    stats = {
        "ref_count": n,
        "cand_count": m,
        "paired": len(paired),
        "in_tolerance": correct,
        "precision": p,
        "recall": rec,
        "f1": harmonic(p, rec),
    }
    return rows, credit / (n + m - len(paired)), stats, issues


def _matched(r, c, pose, reflected, tol):
    circles, cq, circle_stats, ci = _circles(r, c, pose, tol)
    layers, lq, li = compare_lines(r, c, pose, tol)
    issues = ci + li
    if any(layer(i) == "unknown" for i in r.curves + r.circles + c.curves + c.circles):
        issues.append(
            {
                "code": "unknown_line_type",
                "severity": "review",
                "message": "存在未识别线型，只按可见位置比较，请复核原图线型。",
            }
        )
    if reflected is not None:
        issues.append(
            {
                "code": "mirrored_view",
                "severity": "error",
                "message": "左右翻转后吻合度显著提高，请检查投影方向。评分保持原方向。",
                "expected": "direct",
                "actual": "mirror",
                "mirror_fit": round(reflected.score, 5),
            }
        )
    if pose.score < 0.25:
        issues.append(
            {
                "code": "alignment_uncertain",
                "severity": "review",
                "message": "配准依据较少，请核对视图归属、比例和方向后再确认差异。",
            }
        )
    if lq is None:
        q = cq
    elif cq is None:
        q = lq
    else:
        q = 0.6 * lq + 0.4 * cq
    return (
        {
            "ref": r.id,
            "cand": c.id,
            "matrix": pose.matrix(),
            "rotation_deg": pose.angle,
            "ambiguous": pose.score < 0.25 or reflected is not None,
            "mirrored": pose.mirror,
            "fit": round(pose.score, 6),
            "score": round(100 * q, 6),
            "circles": circles,
            "circle_metrics": circle_stats,
            "layers": layers,
            "line_score": round(100 * lq, 6) if lq is not None else None,
            "circle_score": round(100 * cq, 6) if cq is not None else None,
        },
        [dict(i, ref_view=r.id, cand_view=c.id) for i in issues],
    )


def _associate(refs, cands, tol, step, allow_mirror):
    costs = np.full((len(refs), len(cands)), 2.0)
    poses = {}
    for i, r in enumerate(refs):
        for j, c in enumerate(cands):
            if r.role != c.role and "unknown" not in (r.role, c.role):
                continue
            direct, mirror = register(r, c, tol, step)
            pose = mirror if allow_mirror and mirror.score > direct.score + 1e-8 else direct
            diagnostic = None
            if not allow_mirror and (
                mirror.score > max(0.80, direct.score + 0.04)
                or mirror.score > 0.999999
                and direct.score < 0.999
            ):
                diagnostic = mirror
            poses[i, j] = pose, diagnostic
            costs[i, j] = 1 - pose.score + (0.06 if r.role != c.role else 0)
    pairs = _pairs(costs, 1.1)
    # A second assignment can have identical total cost even when no row
    # individually has a tie. Suppress dimensional conclusions on those views.
    ambiguous = set()

    def loss(mapping):
        return sum(costs[i, j] for i, j in mapping.items()) + 1.1 * (len(refs) - len(mapping))

    best = loss(pairs)
    for i, j in pairs.items():
        if i in ambiguous or (len(cands) == len(refs) == 1):
            continue
        excluded = costs.copy()
        excluded[i, j] = 2.0
        alternate = _pairs(excluded, 1.1)
        if abs(loss(alternate) - best) <= 1e-7:
            ambiguous.update(k for k, v in pairs.items() if alternate.get(k) != v)
    return pairs, poses, ambiguous


def _drawing(drawing, side, tol, issues):
    if drawing.get("units", "mm") != "mm":
        raise ValueError("图纸须先统一为毫米")
    shapes = []
    known = set()
    for v in drawing.get("views", []):
        s = Shape(v, tol)
        if s.id in known:
            raise ValueError("视图 id 重复")
        known.add(s.id)
        if not s.valid or len(s.curves) != len(v.get("curves", [])):
            issues.append(
                dict(
                    code="invalid_view_geometry",
                    severity="review",
                    **{f"{side}_view": s.id},
                    message="视图包含空白或零长度图元，请复核原图。",
                )
            )
        if s.valid:
            shapes.append(s)
    return shapes


def compare_geometry(reference, candidate, *, tolerance=0.25, angle_step=90, allow_mirror=False):
    """Match normalized views, fit a rigid candidate-to-reference matrix and report evidence.

    Distances are in part millimetres. Rotation is swept counterclockwise in degrees.
    The score describes the available 2D geometry only. Review issues must be resolved
    before a score can be used for grading. No affine scaling or shearing is fitted.
    """
    if not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError("tolerance 必须为正的有限数")
    if not math.isfinite(angle_step) or not 0.1 <= angle_step <= 360:
        raise ValueError("angle_step 需在 0.1 至 360 度之间")
    issues, matches = [], []
    for drawing in (reference, candidate):
        if drawing.get("geometry_readable") is False:
            return {
                "score": None,
                "matches": [],
                "metrics": {},
                "issues": [
                    {
                        "code": "geometry_unreadable",
                        "severity": "review",
                        "message": "图元提取不可用，请检查矢量源文件后再比对。",
                    }
                ],
            }
        if (
            drawing.get("source", {}).get("format") in ("dxf", "pdf")
            and not drawing.get("sheet", {}).get("scale")
            and any(not v.get("scale") for v in drawing.get("views", []))
        ):
            return {
                "score": None,
                "matches": [],
                "metrics": {},
                "issues": [
                    {
                        "code": "scale_unknown",
                        "severity": "review",
                        "message": "纸面比例未标定，请补充比例并重新导入。",
                    }
                ],
            }
    refs = _drawing(reference, "ref", tolerance, issues)
    cands = _drawing(candidate, "cand", tolerance, issues)
    pairs, poses, ambiguous = _associate(refs, cands, tolerance, angle_step, allow_mirror)
    used = set(pairs.values())
    for i, r in enumerate(refs):
        if i in pairs:
            j = pairs[i]
            match, defects = _matched(r, cands[j], *poses[i, j], tolerance)
            if i in ambiguous:
                match["ambiguous"] = True
                defects.append(
                    {
                        "code": "ambiguous_view_match",
                        "severity": "review",
                        "ref_view": r.id,
                        "cand_view": cands[j].id,
                        "message": "有等价的视图配对，请核对视图角色及尺寸归属。",
                    }
                )
            matches.append(match)
            issues.extend(defects)
        else:
            matches.append(
                {"ref": r.id, "cand": None, "matrix": None, "score": 0, "circles": [], "layers": {}}
            )
            issues.append(
                {
                    "code": "missing_view",
                    "severity": "error",
                    "ref_view": r.id,
                    "expected": r.role,
                    "message": f"未匹配到参考视图 {r.id}，请核对是否漏画。",
                }
            )
    for j, c in enumerate(cands):
        if j not in used:
            matches.append(
                {"ref": None, "cand": c.id, "matrix": None, "score": 0, "circles": [], "layers": {}}
            )
            issues.append(
                {
                    "code": "extra_view",
                    "severity": "warning",
                    "cand_view": c.id,
                    "actual": c.role,
                    "message": f"多出视图 {c.id}，请确认是否为允许的补充表达。",
                }
            )
    if not pairs:
        issues.append(
            {
                "code": "no_comparable_views",
                "severity": "review",
                "message": "双方缺少可配对的有效视图，无法计算几何分数。",
            }
        )
    metrics = {
        "reference_views": len(refs),
        "candidate_views": len(cands),
        "matched_views": len(pairs),
        "view_precision": len(pairs) / len(cands) if cands else None,
        "view_recall": len(pairs) / len(refs) if refs else None,
        "tolerance_mm": tolerance,
        "angle_step_deg": angle_step,
    }
    projection, layout_issues = check_layout(reference, candidate, tolerance)
    issues.extend(layout_issues)
    metrics["projection"] = projection
    score = round(sum(m["score"] for m in matches) / len(matches), 4) if pairs else None
    metrics["shape_score"] = score
    if score is not None and projection["score"] is not None:
        score = round(0.9 * score + 0.1 * min(score, projection["score"]), 4)
    if pairs and all(poses[i, j][0].score <= 1e-8 for i, j in pairs.items()):
        score = None
    return {"score": score, "matches": matches, "issues": issues, "metrics": metrics}
