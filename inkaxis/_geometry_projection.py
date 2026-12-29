"""Paper-space orthographic checks, separate from local rigid registration."""

from __future__ import annotations

from collections import Counter
from math import isclose


def check_layout(reference, candidate, tol):
    """Use actual view envelopes in paper mm, never the registered bounding boxes."""
    required = reference.get("projection")
    declared = candidate.get("projection")
    expectation = required or declared
    issues = []
    result = {"required": required, "declared": declared, "alignment_mm": {}, "placement": {}}
    if declared and required and declared != required:
        issues.append(
            {
                "code": "projection_mismatch",
                "severity": "error",
                "expected": required,
                "actual": declared,
                "message": "图纸声明的投影法与题目不一致，请核对视图方向。",
            }
        )
    views = candidate.get("views", [])
    counts = Counter(v.get("role") for v in views)
    by_role = {v.get("role"): v for v in views if counts[v.get("role")] == 1}
    alternate = False
    unverified = False
    for a, b, key, axis, sign in [
        ("front", "top", "front_top_x", 0, -1),
        ("front", "bottom", "front_bottom_x", 0, 1),
        ("front", "left", "front_left_y", 1, 1),
        ("front", "right", "front_right_y", 1, -1),
        ("top", "left", "top_left_depth", None, 0),
        ("top", "right", "top_right_depth", None, 0),
    ]:
        if not counts[a] or not counts[b]:
            continue
        p, q = by_role.get(a), by_role.get(b)
        if (
            not p
            or not q
            or not p.get("box")
            or not q.get("box")
            or p.get("page", 1) != q.get("page", 1)
        ):
            unverified = True
            continue
        u, v = p["box"], q["box"]
        if axis is not None and expectation:
            k = 1 - axis
            direction = (v[k] + v[k + 2]) - (u[k] + u[k + 2])
            ok = direction * sign * (1 if expectation == "first" else -1) > 0
            result["placement"][b] = ok
            if not ok:
                issues.append(
                    {
                        "code": "view_placement",
                        "severity": "error",
                        "cand_view": q["id"],
                        "other_view": p["id"],
                        "expected": expectation,
                        "actual": b,
                        "message": "视图相对主视图的方位不符，请检查投影法及移出视图标注。",
                    }
                )
        sheet_scale = candidate.get("sheet", {}).get("scale")
        sp, sq = p.get("scale", sheet_scale), q.get("scale", sheet_scale)
        if sp is None or sq is None or not isclose(sp, sq):
            alternate = True
            continue
        if axis is None:
            error = abs((u[3] - u[1]) - (v[2] - v[0]))
            rule = "宽相等"
        else:
            error = max(abs(u[i] - v[i]) for i in (axis, axis + 2))
            rule = "长对正" if axis == 0 else "高平齐"
        result["alignment_mm"][key] = round(error, 6)
        if error > tol + 1e-8:
            issues.append(
                {
                    "code": "projection_alignment",
                    "severity": "error",
                    "cand_view": q["id"],
                    "other_view": p["id"],
                    "axis": key,
                    "expected": tol,
                    "actual": round(error, 6),
                    "message": f"请检查{rule}，两视图的纸面包络偏差为 {error:.3f} mm。",
                }
            )
    if alternate or (unverified and (required or any(v.get("box") for v in views))):
        issues.append(
            {
                "code": "projection_unavailable",
                "severity": "review",
                "message": "请核对同页等比例视图的唯一外接框，部分投影关系无法确认。",
            }
        )
    n = len(result["placement"]) + len(result["alignment_mm"]) + int(bool(declared and required))
    errors = sum(i["severity"] == "error" for i in issues)
    result["checks"] = n
    result["score"] = round(100 * (n - errors) / n, 6) if n else None
    return result, issues
