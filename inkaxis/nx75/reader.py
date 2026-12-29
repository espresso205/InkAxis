"""Read actual plotted geometry, and native witnesses only after a package audit."""

import json
import math
import re
from collections import Counter
from pathlib import Path

from .api import verify
from ..io2d import load_drawing


def _project(p, matrix):
    return [sum(p[k] * matrix[3 * j + k] for k in range(3)) for j in (0, 1)]


def _point(p, view, bounds):
    # Native view bounds include a 1/4 inch border on each side. Project the
    # model centre to the view centre. Never take a centre from the answer.
    box, matrix = view["bounds_mm"], view["matrix"]
    c = [(a + b) / 2 for a, b in zip(bounds[:3], bounds[3:])]
    offset = _project([v - w for v, w in zip(p, c)], matrix)
    return [offset[j] + (box[j + 2] - box[j]) / (2 * view["paper_scale"]) for j in (0, 1)]


def _dimension(d, v, meta, bounds, default_thru):
    picks = d.get("association_witnesses", [])
    pts = [_point(a["pick_mm"], meta, bounds) for a in picks if a.get("pick_mm") is not None]
    val = d.get("actual_mm")
    if val is None or not pts:
        return None
    kind = d.get("dimension_type")
    item = dict(
        id=d["id"], value=val, reference=d.get("reference", False), native_type=kind, measured=val
    )
    if kind in ("VerticalDimension", "HorizontalDimension") and len(pts) == 2:
        item.update(
            kind="linear", axis="x" if kind.startswith("H") else "y", points=pts, text=f"{val:g}"
        )
    elif kind in ("HoleDimension", "DiameterDimension", "RadiusDimension") and len(pts) == 1:
        radius = kind == "RadiusDimension"
        head = "".join(d.get("before_text", []))
        tail = "".join(d.get("after_text", []))
        text = head + ("R" if radius else "⌀") + f"{val:g}" + tail
        item.update(kind="radius" if radius else "diameter", anchor=pts[0], text=text)
        if default_thru and not tail.strip() and not radius:
            item["through"] = True
        # An inlet on the far face may only have its smaller through-circle
        # visible. Never equate a counterbore diameter to the pilot diameter.
        nearby = [c for c in v["circles"] if math.dist(c["center"], pts[0]) < 0.08]
        pilot = re.search(r"<O>([\d.]+)", tail)
        main = [c for c in nearby if abs(c["diameter"] - val * (2 if radius else 1)) < 0.08]
        if len(main) == 1:
            item["target"] = main[0]["id"]
        elif (
            pilot
            and "REV" in tail
            and len(nearby) == 1
            and abs(nearby[0]["diameter"] - float(pilot[1])) < 0.08
        ):
            item["pilot_target"] = nearby[0]["id"]
        elif len(nearby) != 1:
            item["uncertain"] = ["target"]
    else:
        return None
    return item


def read_package(folder, *, layout=None):
    """Use audited R10 frame/scale, not the NX internal rendering scale.

    Pass {"views":[{"id":"IX75_TOP","role":"unknown"}]} to select a
    view-specific exercise. Omissions are listed, never counted as a full sheet.
    """
    root = Path(folder)
    manifest = verify(root)

    def read(name):
        return json.loads((root / (name + ".json")).read_bytes())

    nx, step, review = read("nx-check"), read("step"), read("upstream-review")
    if len(nx["sheets"]) != 1:
        raise ValueError("多页装配图需按页提供分区，请逐页输入PDF或DXF。")
    notes = " ".join(" ".join(t["text"]) for t in nx.get("notes", []) if isinstance(t.get("text"), list))
    layout = layout or {}
    scale = layout.get("scale")
    m = re.search(r"比例\s*(\d+(?:\.\d+)?)\s*[:：]\s*(\d+(?:\.\d+)?)", notes)
    if m and not scale:
        scale = float(m[1]) / float(m[2])
    if not scale or scale <= 0 or not math.isfinite(scale):
        raise ValueError("无法确认纸面比例，请提供分区文件及scale。")
    sheet = nx["sheets"][0]
    size = re.search(r"\b(A[0-4])\b", notes)
    projection = "first" if "第一角" in notes else "third" if "第三角" in notes else None
    meta = {v["id"]: dict(v, paper_scale=scale) for v in nx["views"]}
    selectors = layout.get("views") or [{"id": k} for k in meta]

    def role(v):
        key = v["id"].rsplit("_", 1)[-1].lower()
        return (
            "section"
            if v["native_type"] == "SectionView"
            else key
            if key in {"front", "top", "left", "right", "back", "bottom"}
            else "unknown"
        )

    boxes = []
    for row in selectors:
        v = meta[row["id"]]
        boxes.append(dict(id=v["id"], role=row.get("role", role(v)), box=v["bounds_mm"]))
    data = load_drawing(
        root / "drawing.dxf",
        layout=dict(
            scale=scale,
            views=boxes,
            min_width_mm=layout.get("min_width_mm", 0.4),
            sheet=dict(width=sheet["width_mm"], height=sheet["height_mm"], scale=scale),
        ),
    )
    data["id"] = root.name
    data["sheet"]["format"] = size[1] if size else None
    data["projection"] = projection
    data["source"]["kind"] = "nx75"
    data["source"]["sha256"] = manifest["source_sha256"]
    data["source"]["dxf_sha256"] = manifest["files"]["drawing.dxf"]["sha256"]
    views = {v["id"]: v for v in data["views"]}
    for k, v in views.items():
        v.update(dimensions=[], dimensions_readable=True)
        if meta[k].get("native_type") == "SectionView":
            v["section_evidence"] = {
                key: meta[k].get(key)
                for key in (
                    "section_status",
                    "section_letter",
                    "has_view_label",
                    "section_hatches",
                    "section_parent",
                )
            }
    data.update(dimensions_readable=True, dimensions=[])
    data.pop("unassigned_dimensions", None)
    omitted = []
    unresolved = []
    other_controls = []
    for d in nx.get("dimensions", []):
        names = {a.get("view") for a in d.get("association_witnesses", [])}
        if len(names) != 1 or not names <= meta.keys():
            unresolved.append(d["id"])
            continue
        name = names.pop()
        if name not in views:
            omitted.append(d["id"])
            other_controls.append(
                dict(id=d["id"], value=d.get("actual_mm"), view=name, type=d.get("dimension_type"))
            )
            continue
        v = views[name]
        dim = _dimension(d, v, meta[name], step["bbox_mm"], "未注深度的圆孔贯穿板厚" in notes)
        if dim is None:
            unresolved.append(d["id"])
            v["dimensions_readable"] = False
        else:
            v["dimensions"].append(dim)
    if unresolved:
        data["unassigned_dimensions"] = unresolved
    exclude = sorted(set(meta) - set(views))
    warnings = [
        "NX展平图仅取纸面粗线，细虚线、中心线、剖面线及文字需查原图。",
        "尺寸来自NX重开记录。纸面文字遮挡、引线和通用技术说明另行复核。",
    ]
    if data["source"]["counts"].get("partial"):
        warnings.append("跨框笔画已排除，请检查视图边界。")
    if data["source"]["counts"].get("fitted_fragments"):
        warnings.append("整圆由矢量笔画拟合，请按原图确认。")
    if exclude:
        warnings.append("限定题目视图，其余视图未计入对照。" + "、".join(exclude))
    if unresolved:
        warnings.append(f"{len(unresolved)}项原生尺寸的关联需要核实。")
    for v in views.values():
        if not (v["curves"] or v["circles"]):
            warnings.append(f"{v['id']}没有可分离的粗线，转人工核对。")
    if not nx.get("dimensions"):
        data["dimensions_readable"] = False
    data["warnings"] = warnings
    counts = Counter(x.get("status") for x in review.get("feature_coverage", {}).get("features", []))
    from ..constraints import from_native

    constraints = from_native(nx, read("feature-graph"), step)
    bindings = {d["id"]: d for d in constraints["dimensions"]}
    for v in views.values():
        for d in v["dimensions"]:
            item = bindings[d["id"]]
            d.update(
                face_ids=item["face_ids"],
                hole_ids=item["hole_ids"],
                constraints=item["values"],
                sheet_marks=item["sheet_marks"],
            )
    data["nx"] = dict(
        binding_counts=constraints["counts"],
        version=nx.get("host_version"),
        total_features=review.get("feature_coverage", {}).get("total"),
        verified_features=review.get("feature_coverage", {}).get("resolved"),
        all_views=[dict(id=v["id"], box=v["bounds_mm"]) for v in nx["views"]],
        status=review["status"],
        issues=review.get("issues", []),
        rules=review.get("rule_checks", {}).get("rules", []),
        feature_status=dict(counts),
        pages=nx.get("paper_gate", {}).get("pages", []),
        excluded_views=exclude,
        excluded_dims=omitted,
        other_controls=other_controls,
        unresolved_dims=unresolved,
        native_dimensions=len(nx.get("dimensions", [])),
        section_count=sum(v.get("native_type") == "SectionView" for v in meta.values()),
        manufacturing_release=False,
    )
    return data
