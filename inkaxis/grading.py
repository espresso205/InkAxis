"""Evidence-based teaching grade. Input is the report returned by evaluate()."""

from __future__ import annotations

import math
from collections import Counter

from ._grade_feedback import TITLES, VIEWS, feedback, location

# Redistribute only where the answer provides an observable criterion.
RUBRIC = {
    "views": ("视图与方向", 12),
    "projection": ("投影关系", 8),
    "visible": ("可见轮廓", 14),
    "hidden": ("不可见轮廓", 10),
    "circles": ("圆与孔位", 14),
    "dimensions": ("尺寸与引注", 24),
    "controls": ("重复与闭链", 6),
    "center": ("中心线", 4),
    "hatch": ("剖面表达", 4),
    "sheet": ("图幅与图框", 4),
}
OCR_MIN = 0.80
SHAPE_MIN = 0.55
CIRCLES = {"missing_circle", "extra_circle", "circle_center_error", "circle_diameter_error"}
LINES = {"missing_line", "extra_line", "wrong_line_type", "short_line", "long_line"}
PROJECTION = {"projection_mismatch", "view_placement", "projection_alignment"}
CONTROLS = {"duplicate_dimension", "closed_dimension_chain"}
SHEET = {
    "sheet_format",
    "view_bounds",
    "frame_clearance",
    "required_title_block",
    "required_scale",
    "required_format",
}
FORMAT = {"dimension_symbol", "decimal_comma"}


def _probability(value):
    if isinstance(value, (float, int)) and math.isfinite(value) and 0 <= value <= 1:
        return value
    return 0.0


def _split(total, values):
    """Largest remainders, in cents. This preserves all three displayed sums exactly."""
    if not values or not sum(values):
        return [0] * len(values)
    scale = total / sum(values)
    exact = [v * scale for v in values]
    base = [int(x) for x in exact]
    left = total - sum(base)
    order = sorted(range(len(values)), key=lambda j: base[j] - exact[j])
    for j in order[:left]:
        base[j] += 1
    return base


def _charge(groups, counts):
    active = [k for k in RUBRIC if counts[k] > 0]
    # A missing view takes its portion of the drawing, and never also loses
    # individual lines, holes or dependent controls inside that view.
    missing_weight = round(
        10000 * sum(g["loss"] for g in groups if g["key"] == "views") / counts["views"]
    )
    weights = _split(10000 - missing_weight, [RUBRIC[k][1] for k in active])
    weights[active.index("views")] += missing_weight
    breakdown = []
    for key, weight in zip(active, weights):
        rows = [g for g in groups if g["key"] == key]
        losses = [g["loss"] for g in rows]
        rounded = missing_weight if key == "views" else round(weight * min(1, sum(losses) / counts[key]))
        spent = min(weight, max(rounded, len(rows)))
        for row, cents in zip(rows, _split(spent, losses)):
            row["cents"] = cents
        breakdown.append(
            {
                "key": key,
                "label": RUBRIC[key][0],
                "weight": weight / 100,
                "earned": (weight - spent) / 100,
            }
        )
    return breakdown


def _link(group, index):
    if index not in group["indices"]:
        group["indices"].append(index)


def _loss(index, category, amount):
    return {"key": category, "indices": [index], "loss": amount, "cents": 0}


def _object_key(issue):
    return (issue.get("ref_view"), issue.get("cand_view"), issue.get("ref_id"), issue.get("cand_id"))


def _connected(issue, root):
    """Only a demonstrated dependency can merge controls into a geometry error."""
    if issue.get("ref_view") != root.get("ref_view"):
        return False
    ref = root.get("ref_id")
    target = ref in (issue.get("ref_targets") or [])
    if root["code"] == "missing_circle":
        pt = root.get("expected", {}).get("center")
        return bool(
            target or (pt and any(math.dist(pt, p) <= 1e-5 for p in issue.get("ref_points", [])))
        )
    if not target:
        return False
    if issue["code"] == "dimension_quantity_mismatch":
        return (
            root["code"] == "circle_diameter_error"
            and issue.get("expected") == len(issue.get("ref_targets", []))
            and issue.get("actual") == issue.get("expected") - 1
        )
    if root["code"] != "circle_diameter_error" or issue.get("field") != "value":
        return False
    expected = issue.get("expected")
    measured = issue.get("measured", issue.get("actual"))
    return (
        isinstance(measured, (int, float))
        and expected == root["expected"]
        and abs(measured - root["actual"]) <= 0.05
        and any(abs(issue["actual"] - n) <= 0.05 for n in (root["expected"], root["actual"]))
    )


def _circle_loss(issue, tolerance):
    if issue["code"] in {"missing_circle", "extra_circle"}:
        return 1
    if issue["code"] == "wrong_line_type":
        return 0.25
    deviation = issue["error_mm"] / max(tolerance, 1e-8)
    return 0.5 * min(1, max(0.10, (deviation - 1) / 2))


def _review(issue, index, explanation=None):
    return {
        "code": issue["code"],
        "feedback": explanation or issue["message"],
        "issue_indices": [index] if index is not None else [],
        **location(issue),
    }


def _unavailable(review):
    return {
        "status": "unscorable",
        "confidence": 0,
        "score": None,
        "deductions": [],
        "breakdown": [],
        "review_items": review,
        "summary": "视图无法可靠配准，请核对原图、比例和视图区后重新评测。",
    }


def _conflict(d):
    """Only the leading diameter glyph may be confused with a zero or an eight."""
    text = str(d.get("text") or "").strip()
    other = str(d.get("alternative") or "").strip()
    if not other or text == other:
        return False
    return not (
        text.startswith(("⌀", "Ø", "Φ")) and other.startswith(("0", "8")) and text[1:] == other[1:]
    )


def _scan_data(candidate):
    scan = candidate.get("source", {}).get("kind") == "scan"
    low = {}
    weak_shapes = set()
    weak_views = set()
    quality = _probability(candidate.get("source", {}).get("confidence", 1))
    for v in candidate.get("views", []):
        if scan and _probability(v.get("confidence", quality)) < SHAPE_MIN:
            weak_views.add(v["id"])
        if scan:
            for entity in v.get("curves", []) + v.get("circles", []):
                if _probability(entity.get("confidence", 1)) < SHAPE_MIN:
                    weak_shapes.add((v["id"], entity["id"]))
        for d in v.get("dimensions", []):
            confidence = _probability(d.get("confidence", 0 if scan else 1))
            if confidence < OCR_MIN or (scan and _conflict(d)):
                low[(v["id"], d["id"])] = d
    return scan, low, weak_shapes, weak_views, quality


def _weak_text(obj, low):
    targets = [
        obj.get("cand_id"),
        obj.get("original_id"),
        *obj.get("cand_ids", []),
        *obj.get("chain_ids", []),
    ]
    return [(obj.get("cand_view"), k) for k in targets if (obj.get("cand_view"), k) in low]


def _ocr_review(view, dim_id, dim):
    confidence = _probability(dim.get("confidence"))
    reason = f"尺寸识别置信度为{confidence:.0%}。"
    if _conflict(dim):
        reason = f"尺寸识别结果有分歧，分别读到“{dim.get('text', '')}”和“{dim['alternative']}”。"
    return _review(
        {
            "code": "uncertain_ocr",
            "cand_id": dim_id,
            "cand_view": view,
            "message": reason + "请核对原稿，暂不扣分。",
        },
        None,
    )


def _criteria(reference, report, reliable, low, unchecked):
    geo = report["geometry"]
    by_ref = {m["ref"]: m for m in geo["matches"] if m.get("matrix") and m["ref"] in reliable}
    counts = Counter()
    counts["views"] = len(reference["views"])
    counts["projection"] = geo["metrics"].get("projection", {}).get("checks", 0)
    for v in reference["views"]:
        if v["id"] not in by_ref:
            continue
        counts["circles"] += len(v.get("circles", []))
        for curve in v.get("curves", []):
            layer = curve.get("layer", "unknown")
            counts[layer if layer in RUBRIC else "visible"] += 1
    for rule in report["rules"]:
        if rule["status"] == "review":
            continue
        if rule["code"] in SHEET:
            counts["sheet"] += 1
        if rule["code"] == "section_evidence":
            counts["hatch"] += 1
    for m in report["dimensions"].get("matches", []):
        if m.get("ref_view") not in reliable:
            continue
        fields = m.get("fields", [])
        weak = _weak_text(m, low)
        if not fields and not weak:
            counts["dimensions"] += 1
        for field in fields:
            if field["status"] == "review" or (unchecked and field.get("actual") is None):
                continue
            # A separate depth callout may come from another OCR box.
            source = field.get("source_ids")
            unclear = (m["cand_view"], source[1]) in low if source else weak
            if unclear:
                continue
            counts["dimensions"] += 1
        if not weak and m.get("kind") == "linear" and (m.get("cand_points") or m.get("chain_ids")):
            counts["controls"] += 1
    return counts


def grade(reference, candidate, report):
    """Return a reconciled score and traceable, non-duplicated corrective feedback."""
    issues = report["issues"]
    geo = report["geometry"]
    matches = [m for m in geo["matches"] if m.get("matrix")]
    requires_dims = any(v.get("dimensions") for v in reference["views"])
    scan, low, weak_shapes, weak_views, quality = _scan_data(candidate)
    unchecked = scan and candidate["source"].get("coverage") != "checked"
    reliable = {m["ref"] for m in matches if not m.get("ambiguous") and m["cand"] not in weak_views}
    mirrored = {
        i.get("ref_view")
        for i in issues
        if i["code"] == "mirrored_view" and i.get("cand_view") not in weak_views
    }
    review = []
    for i, item in enumerate(issues):
        code = item["code"]
        if code == "dimension_review" and not requires_dims:
            continue
        if item["severity"] == "review" or code not in TITLES:
            review.append(_review(item, i))
    if scan and candidate["source"].get("calibrated") is False:
        review.append(
            _review({"code": "scale_unverified", "message": "请先标定扫描件的实际比例。"}, None)
        )
        return _unavailable(review)
    for v in sorted(weak_views):
        review.append(
            _review(
                {
                    "code": "weak_view",
                    "cand_view": v,
                    "message": "轮廓识别依据不足，请核对原图或重新扫描。",
                },
                None,
            )
        )
    if geo["score"] is None or not matches or not (reliable or mirrored):
        return _unavailable(review)
    uncertain = {key: _ocr_review(*key, dim) for key, dim in low.items()}
    review.extend(uncertain.values())
    counts = _criteria(reference, report, reliable, low, unchecked)
    roles = {
        v["id"]: VIEWS.get(v.get("role"), "当前视图" if len(reference["views"]) == 1 else v["id"])
        for v in reference["views"]
    }
    circles = {(v["id"], c["id"]) for v in reference["views"] for c in v.get("circles", [])}
    tol = report["settings"]["geometry_mm"]
    groups = []
    seen = set()
    root_circles = {}
    root_lines = {}
    pending = []
    misplaced = []
    projection_group = None
    for index, issue in enumerate(issues):
        code = issue["code"]
        if issue["severity"] == "review" or code not in TITLES:
            continue
        rv, cv, rid, cid = _object_key(issue)
        signature = (
            code,
            rv,
            cv,
            rid,
            cid,
            issue.get("field"),
            issue.get("axis"),
            issue.get("other_view"),
        )
        if signature in seen:
            continue
        seen.add(signature)
        if cv in weak_views:
            continue
        if unchecked and code in {"missing_circle", "missing_line", "missing_view"}:
            review.append(_review(issue, index, "请核对原稿是否漏画，当前无法排除扫描漏检。"))
            continue
        if (cv, cid) in weak_shapes or any(
            (cv, t) in weak_shapes for t in issue.get("cand_targets", [])
        ):
            review.append(_review(issue, index, "图元识别依据不足，需先核对原稿。"))
            continue
        if code in {"mirrored_view", "missing_view"}:
            groups.append(_loss(index, "views", 0.85 if code == "mirrored_view" else 1))
            continue
        if rv is not None and rv not in reliable:
            continue
        if code in CIRCLES or (code == "wrong_line_type" and (rv, rid) in circles):
            key = _object_key(issue)
            if key not in root_circles:
                root_circles[key] = _loss(index, "circles", 0)
                groups.append(root_circles[key])
            group = root_circles[key]
            group["loss"] = min(1, group["loss"] + _circle_loss(issue, tol))
            _link(group, index)
        elif code in LINES:
            layer = issue.get("actual") if code in {"long_line", "extra_line"} else issue.get("expected")
            key = _object_key(issue)
            weight = 1 if code == "wrong_line_type" else min(1, max(0.1, 1 - issue.get("coverage", 0)))
            if key not in root_lines or not (rid and cid):
                root_lines[key] = _loss(index, layer if layer in RUBRIC else "visible", weight)
                groups.append(root_lines[key])
            else:
                root_lines[key]["loss"] = max(root_lines[key]["loss"], weight)
                _link(root_lines[key], index)
        elif code in PROJECTION:
            if code == "view_placement":
                misplaced.append(index)
                continue
            if code == "projection_mismatch":
                projection_group = _loss(index, "projection", 1)
                groups.append(projection_group)
            else:
                groups.append(_loss(index, "projection", 1))
        elif code in SHEET or code == "section_evidence":
            groups.append(_loss(index, "hatch" if code == "section_evidence" else "sheet", 1))
        else:
            pending.append(index)
    for index in misplaced:
        if projection_group:
            _link(projection_group, index)
        else:
            groups.append(_loss(index, "projection", 1))
    for index in sorted(pending, key=lambda i: issues[i]["code"] in FORMAT):
        issue = issues[index]
        code = issue["code"]
        weak = _weak_text(issue, low)
        if weak:
            for key in set(weak):
                uncertain[key]["issue_indices"].append(index)
            continue
        if unchecked and code == "missing_obligation":
            review.append(
                _review(issue, index, "请核对扫描原图中的尺寸和引线，识别结果不足以确认该错误。")
            )
            continue
        if (
            scan
            and code == "dimension_measurement_mismatch"
            and issue["measurement_error"] <= tol
            and issue["error"] <= report["settings"]["dimension_mm"]
        ):
            # Raster fitting has geometric tolerance. A correctly read nominal
            # must not be treated as a CAD text override for sub-tolerance noise.
            continue
        parent = next(
            (
                g
                for g in root_circles.values()
                if any(
                    _connected(issue, issues[i]) for i in g["indices"] if issues[i]["code"] in CIRCLES
                )
            ),
            None,
        )
        if parent:
            _link(parent, index)
            continue
        if (code == "missing_obligation" and not issue.get("cand_id")) or code in {
            "dimension_kind_mismatch",
            "dimension_target_mismatch",
        }:
            counts["dimensions"] += 1
        if code in FORMAT:
            same = next(
                (
                    g
                    for g in groups
                    if g["key"] == "dimensions"
                    and _object_key(issues[g["indices"][0]]) == _object_key(issue)
                ),
                None,
            )
            if same:
                _link(same, index)
                continue
        key = "controls" if code in CONTROLS else "dimensions"
        groups.append(_loss(index, key, 0.25 if code in FORMAT else 1))
    for group in groups:
        counts[group["key"]] = max(counts[group["key"]], 1)
    breakdown = _charge(groups, counts)
    deductions = []
    ocr = {
        (v["id"], d["id"]): d["ocr_id"]
        for v in candidate["views"]
        for d in v.get("dimensions", [])
        if d.get("ocr_id")
    }
    for group in groups:
        if group["cents"] > 0:
            row = {**feedback(group, issues, roles, scan=scan), "points": group["cents"] / 100}
            for index in group["indices"]:
                issue = issues[index]
                mark = ocr.get((issue.get("cand_view"), issue.get("cand_id")))
                if mark and mark not in row["related_ids"]:
                    row["related_ids"].append(mark)
            ref_view = next((v for v in reference["views"] if v["id"] == row["ref_view"]), {})
            rings = ref_view.get("circles", [])
            ring = next((c for c in rings if c["id"] in row["related_ids"]), None)
            if (
                ring
                and len(rings) > 1
                and not any(len(issues[i].get("ref_targets", [])) > 1 for i in group["indices"])
            ):
                pts = [p for line in ref_view.get("curves", []) for p in line["points"]] or [
                    c["center"] for c in rings
                ]

                def side(v, coords, neg, pos):
                    span = max(coords) - min(coords)
                    if not span:
                        return ""
                    u = (v - min(coords)) / span
                    return neg if u < 0.38 else pos if u > 0.62 else ""

                x, y = ring["center"]
                pos = side(x, [p[0] for p in pts], "左", "右") + side(y, [p[1] for p in pts], "下", "上")
                row["title"] = row["title"].replace(" · ", " · " + (pos or "中间") + "圆 · ")
            deductions.append(row)
    deductions.sort(key=lambda d: -d["points"])
    score = (10000 - sum(g["cents"] for g in groups)) / 100
    status = "review" if review else "graded"
    confidence = 1.0
    if review:
        confidence -= min(0.20, 0.04 * len(review))
    if requires_dims and not counts["dimensions"]:
        confidence -= 0.25
    if scan:
        confidence -= 0.08 + 0.4 * (1 - quality)
    if low:
        confidence -= (
            0.25 * len(low) / max(1, sum(len(v.get("dimensions", [])) for v in candidate["views"]))
        )
    confidence -= 0.25 * (len(matches) - len(reliable)) / len(matches)
    summary = f"可评部分得 {score:g} 分。"
    if deductions:
        summary += f"共 {len(deductions)} 处扣分，建议先检查{deductions[0]['title']}。"
    else:
        summary += "已核对的项目均符合参考要求。"
    if review:
        summary += f"另有 {len(review)} 项需核对原图，暂未据此扣分。"
    if (
        unchecked
        and score == 100
        and any(i["code"] in {"missing_circle", "missing_view", "missing_line"} for i in review)
        and candidate.get("source", {}).get("unbound_marks")
    ):
        return _unavailable(review)
    return {
        "status": status,
        "confidence": round(max(0.05, confidence), 3),
        "score": score,
        "summary": summary,
        "breakdown": breakdown,
        "deductions": deductions,
        "review_items": review,
    }
