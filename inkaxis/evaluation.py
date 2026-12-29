"""Grade evidence separately from source verification and teaching policy."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from .io2d import load_drawing
from .geometry import compare_geometry
from .dimensions import compare_dimensions


def read(path, layout=None):
    if Path(path).is_dir():
        import json
        from .pipeline import HLR, verify
        from .nx75.reader import read_package

        manifest = Path(path) / "manifest.json"
        if not manifest.exists():
            return load_drawing(Path(path) / "drawing.json")
        if json.loads(manifest.read_bytes()).get("schema") == HLR:
            verify(path)
            return load_drawing(Path(path) / "drawing.json")

        return read_package(path, layout=layout)
    return load_drawing(path, layout=layout)


def _ratio(n, d):
    return n / d if d else None


def _format(c, ref):
    issues = []
    evidence = []

    def rule(code, ok, message, expected=None, actual=None):
        status = "review" if ok is None else "pass" if ok else "warning"
        evidence.append(dict(code=code, status=status, expected=expected, actual=actual))
        if status != "pass":
            issues.append(
                dict(code=code, message=message, severity=status, expected=expected, actual=actual)
            )

    sheet = c.get("sheet", {})
    w, h = sheet.get("width"), sheet.get("height")
    fmt = sheet.get("format")
    sizes = {"A0": [841, 1189], "A1": [594, 841], "A2": [420, 594], "A3": [297, 420], "A4": [210, 297]}
    if w and h and fmt in sizes:
        rule(
            "sheet_format",
            all(abs(a - b) < 1 for a, b in zip(sorted([w, h]), sizes[fmt])),
            "图幅标称与纸张尺寸有差异，核对打印设置。",
            sizes[fmt],
            sorted([w, h]),
        )
    if c.get("nx"):
        for p in c["nx"]["pages"]:
            widths = [float(x) for x in p.get("stroke_widths_mm", {}) if float(x) > 0]
            if widths:
                ratio = max(widths) / min(widths)
                rule(
                    "stroke_ratio",
                    1.9 <= ratio <= 2.1,
                    "检查粗细笔画的宽度比，本课按约2比1筛查。",
                    2,
                    round(ratio, 3),
                )
            rule(
                "vector_page",
                not p.get("images") and bool(widths),
                "存在位图或缺少矢量线宽，请检查原始导出。",
            )
        native = c["nx"]
        if native.get("total_features"):
            coverage = native["verified_features"] / native["total_features"]
            rule(
                "native_coverage",
                coverage >= 0.95,
                "可追溯特征低于课程预警线，请查特征表。",
                0.95,
                round(coverage, 5),
            )
        if len(native.get("pages", [])) == 1:
            page = native["pages"][0]
            if page.get("actual_frame_clearance_mm") is not None:
                gap = page["actual_frame_clearance_mm"]
                rule("frame_clearance", gap >= 0, "发现图元越过边框，请核查原始页面。", 0, round(gap, 3))
            boxes = [x["box"] for x in native.get("all_views", [])]
            if boxes and w and h:
                dx = max(x[2] for x in boxes) - min(x[0] for x in boxes)
                dy = max(x[3] for x in boxes) - min(x[1] for x in boxes)
                fill = dx * dy / (w * h)
                rule(
                    "view_fill",
                    0.32 <= fill <= 0.65,
                    "全部视图外接矩形占纸面面积的比例超出本课建议范围，请复核留白。",
                    [0.32, 0.65],
                    round(fill, 4),
                )
        for entry in native.get("rules", []):
            if entry["status"] not in {"passed", "not_applicable"}:
                issues.append(
                    dict(
                        code="native_" + entry["id"],
                        severity="review",
                        message=entry["label"] + "需要结合图纸复核。",
                    )
                )
        if c["nx"]["status"] != "mechanical_checks_passed":
            for i in c["nx"]["issues"]:
                issues.append(dict(code="nx_" + i["code"], severity="review", message=i["message"]))
            if not c["nx"]["issues"]:
                issues.append(
                    dict(code="nx_review", severity="review", message="出图记录要求继续人工复核。")
                )
    for v in c["views"]:
        if v.get("role") == "section":
            sec = v.get("section_evidence")
            hatch = any(x.get("layer") == "hatch" for x in v.get("curves", []))
            ok = (
                bool(
                    sec.get("section_hatches")
                    and sec.get("has_view_label")
                    and sec.get("section_status") == "ValidSxline"
                )
                if sec
                else None
            )
            rule(
                "section_evidence",
                ok,
                "检查剖切符号、方向、剖面线和标识。",
                True,
                True if ok else ("有剖面线" if hatch else None),
            )
        if w and h and v.get("box"):
            x, y, u, z = v["box"]
            rule(
                "view_bounds",
                0 <= x < u <= w and 0 <= y < z <= h,
                "视图超出纸张，请检查比例和图框。",
                None,
                v["id"],
            )
    for k in ("format", "title_block", "scale"):
        expected = ref.get("requirements", {}).get(k)
        if expected is not None:
            a = sheet.get(k)
            rule(
                "required_" + k,
                None if a is None else a == expected,
                "核对题设要求的图幅、比例或标题栏。",
                expected,
                a,
            )
    return evidence, issues


def _rubric(g, d, c):
    """Evidence interval. No automatic credit for unavailable criteria."""
    gm, dm = g["metrics"], d["metrics"]
    matches = [v for v in g["matches"] if v.get("matrix")]
    suspect = any(m.get("ambiguous") for m in matches)
    valid = bool(matches) and not suspect

    def layer_score(name):
        v = [m["layers"][name]["score"] / 100 for m in matches if name in m["layers"]]
        if not valid or not v or any("unknown" in m["layers"] for m in matches):
            return None
        if name == "hidden" and c.get("nx"):
            return None
        return sum(v) / len(v)

    vis = layer_score("visible")
    hole = [m["circle_score"] / 100 for m in matches if m.get("circle_score") is not None]
    if hole and valid:
        vis = 0.6 * vis + 0.4 * sum(hole) / len(hole) if vis is not None else sum(hole) / len(hole)
    proj = gm["projection"]
    comparable = dm["comparable"]
    reliable = bool(comparable) and not dm["pending"] and valid
    records = []

    def put(name, max_points, factor):
        score = None if factor is None else round(max_points * min(1, max(0, factor)), 2)
        records.append(dict(label=name, weight=max_points, points=score))

    put("视图齐全", 8, gm["view_recall"] if valid else None)
    put(
        "投影关系",
        7,
        proj["score"] / 100
        if (proj["placement"] or proj["alignment_mm"])
        and not any(i["code"] == "projection_unavailable" for i in g["issues"])
        else None,
    )
    put("可见线与圆", 10, vis)
    put("虚线", 10, layer_score("hidden"))
    put("标注覆盖", 12, _ratio(comparable - dm["missing"], comparable) if reliable else None)
    present = comparable - dm["missing"]
    put("注值与实测", 10, _ratio(dm["correct"], present) if reliable else None)
    put(
        "重复与闭链",
        8,
        1 - _ratio(dm["duplicates"] + dm["closed_chains"], dm["candidate_count"])
        if reliable
        and dm["candidate_count"]
        and any(x.get("axis") and x.get("points") for v in c["views"] for x in v.get("dimensions", []))
        else None,
    )
    put("剖切与符号", 20, None)
    put("布局和图面质量", 15, None)
    confirmed = round(sum(r["points"] or 0 for r in records), 2)
    pending = sum(r["weight"] for r in records if r["points"] is None)
    return dict(
        items=records,
        earned=confirmed,
        pending=pending,
        range=[confirmed, round(confirmed + pending, 2)],
        final=None,
    )


def clean(s):
    return re.sub(r"(?<=[\u3400-\u9fffA-Za-z0-9])\s+(?=[\u3400-\u9fffA-Za-z0-9])", "", str(s))


def evaluate(
    reference, candidate, *, tolerance=0.25, dim_tolerance=0.05, angle_step=90, allow_mirror=False
):
    g = compare_geometry(
        reference, candidate, tolerance=tolerance, angle_step=angle_step, allow_mirror=allow_mirror
    )
    if not g["metrics"]:
        g["metrics"] = dict(
            reference_views=len(reference["views"]),
            candidate_views=len(candidate["views"]),
            view_precision=None,
            view_recall=None,
            matched_views=0,
            projection=dict(placement={}, alignment_mm={}, score=None),
        )
    d = compare_dimensions(reference, candidate, g, tolerance=dim_tolerance)
    checks, issues = _format(candidate, reference)
    issues = g["issues"] + d["issues"] + issues
    for source, obj in (("参考图", reference), ("待评图", candidate)):
        issues.extend(
            dict(code="input_review", severity="review", message=source + "｜" + str(w))
            for w in obj.get("warnings", [])
        )
    if allow_mirror:
        issues.append(
            dict(
                code="mirror_allowed",
                severity="review",
                message="本次显式允许镜像，仅适用于题目允许的表达。",
            )
        )
    if reference is candidate:
        issues.append(dict(code="self_check", severity="review", message="同一对象仅用于读取自检。"))
    circles = [r for m in g["matches"] for r in m["circles"]]
    nr = sum(len(v.get("circles", [])) for v in reference["views"])
    nc = sum(len(v.get("circles", [])) for v in candidate["views"])
    ok = sum(m.get("circle_metrics", {}).get("in_tolerance", 0) for m in g["matches"])
    union = nr + nc - sum("disk_iou" in r for r in circles)
    holes = dict(
        reference=nr,
        candidate=nc,
        in_tolerance=ok,
        precision=_ratio(ok, nc),
        recall=_ratio(ok, nr),
        f1=_ratio(2 * ok, nr + nc),
        mean_iou=_ratio(sum(r.get("disk_iou", 0.0) for r in circles), union),
    )
    if g["score"] is None:
        for name in ("f1", "precision", "recall", "mean_iou", "in_tolerance"):
            holes[name] = None
    counts = Counter(i["severity"] for i in issues)
    status = (
        "unscorable"
        if g["score"] is None
        else "differences"
        if counts["error"]
        else "review"
        if issues
        else "consistent"
    )
    issues = [dict(i, message=clean(i["message"])) for i in issues]
    result = dict(
        schema="inkaxis/review-1",
        status=status,
        reference=reference.get("id"),
        candidate=candidate.get("id"),
        settings=dict(
            geometry_mm=tolerance,
            dimension_mm=dim_tolerance,
            angle_step=angle_step,
            allow_mirror=allow_mirror,
        ),
        geometry=g,
        dimensions=d,
        circles=holes,
        rules=checks,
        nx=candidate.get("nx"),
        rubric=_rubric(g, d, candidate),
        issues=issues,
        counts=dict(counts),
        requires_teacher=True,
        manufacturing_release=False,
    )

    from .grading import grade

    rated = grade(reference, candidate, result)
    rated["summary"] = clean(rated["summary"])
    for row in rated["deductions"] + rated["review_items"]:
        row["feedback"] = clean(row["feedback"])
    if rated["status"] == "unscorable" and candidate.get("source", {}).get("calibrated") is False:
        rated["summary"] = "请在比例设置中填写外轮廓实际宽度，再重新批改。"
    if (
        rated["status"] == "graded"
        and candidate.get("source", {}).get("kind") == "scan"
        and rated["deductions"]
    ):
        rated["summary"] = (
            f"本题{rated['score']:g}分，共{len(rated['deductions'])}处扣分。先改{rated['deductions'][0]['title']}。"
        )
    result.update(grade=rated, score=rated["score"])
    return result
