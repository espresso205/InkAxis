"""Short feedback tied to original evidence, suitable for a classroom review."""

from __future__ import annotations

VIEWS = {
    "front": "主视图",
    "top": "俯视图",
    "left": "左视图",
    "right": "右视图",
    "back": "后视图",
    "bottom": "仰视图",
    "section": "剖视图",
    "detail": "局部放大图",
}
LAYERS = {
    "visible": "可见轮廓",
    "hidden": "虚线",
    "center": "中心线",
    "hatch": "剖面线",
    "unknown": "图线",
}
FIELDS = {
    "value": "标注值",
    "depth": "孔深",
    "diameter": "直径",
    "radius": "半径",
    "angle": "角度",
    "through_diameter": "导孔直径",
    "bore_diameter": "沉孔直径",
    "quantity": "孔组数量",
    "side": "开口方向",
    "linear": "线性尺寸",
    "through": "贯通要求",
    "bottom": "孔底形式",
    "chamfer": "倒角",
}
TITLES = {
    "missing_view": "缺少视图",
    "mirrored_view": "视图镜像",
    "projection_mismatch": "投影法不符",
    "view_placement": "视图方位有误",
    "projection_alignment": "投影未对齐",
    "missing_circle": "缺少圆",
    "extra_circle": "多画圆",
    "circle_center_error": "圆心偏移",
    "circle_diameter_error": "直径有误",
    "wrong_line_type": "线型有误",
    "missing_line": "漏画",
    "extra_line": "多画",
    "short_line": "未画足",
    "long_line": "画得过长",
    "dimension_measurement_mismatch": "注值与实测不符",
    "dimension_value_mismatch": "尺寸数值有误",
    "dimension_quantity_mismatch": "标注数量有误",
    "dimension_target_mismatch": "引线指向有误",
    "dimension_callout_mismatch": "孔型说明有误",
    "dimension_kind_mismatch": "尺寸类型有误",
    "missing_obligation": "漏标",
    "duplicate_dimension": "重复标注",
    "closed_dimension_chain": "封闭尺寸链",
    "decimal_comma": "小数点格式有误",
    "dimension_symbol": "尺寸符号有误",
    "required_scale": "比例不符合题设",
    "required_format": "图幅不符合题设",
    "required_title_block": "标题栏不符合题设",
    "view_bounds": "视图越过纸边",
    "frame_clearance": "图元越过图框",
    "sheet_format": "图幅与纸张不符",
    "section_evidence": "剖切表达不完整",
}


def location(issue):
    return {k: issue.get(k) for k in ("ref_view", "cand_view", "ref_id", "cand_id")}


def related(issue):
    yield issue.get("ref_id")
    yield issue.get("cand_id")
    yield issue.get("original_id")
    yield issue.get("other_view")
    yield issue.get("measured_target")
    for key in ("ref_ids", "cand_ids", "ref_targets", "cand_targets", "chain_ids", "source_ids"):
        yield from issue.get(key) or []


def fmt(value):
    if isinstance(value, bool):
        return "有" if value else "无"
    if isinstance(value, (int, float)):
        return f"{value:.3f}".rstrip("0").rstrip(".")
    if isinstance(value, (list, tuple)):
        return "（" + "，".join(fmt(v) for v in value) + "）"
    return {
        "first": "第一角画法",
        "third": "第三角画法",
        "back": "反面",
        "front": "正面",
        "flat": "平底",
        "drill": "钻尖",
        "through": "贯通",
    }.get(str(value), str(value))


def _text(issue, scan=False):
    code = issue["code"]
    label = TITLES[code]
    want, got = issue.get("expected"), issue.get("actual")
    field = FIELDS.get(issue.get("field"), "尺寸")
    base = issue.get("message", "请对照参考图复核。")
    if code == "missing_view":
        role = VIEWS.get(want, "对应视图")
        return "漏画" + role, f"请补画{role}，先从已有视图引出投影线，再确定外形和孔位。"
    if code == "mirrored_view":
        return label, "核对观察方向和投影法，先把左右关系画对，再复查孔位与内部轮廓。"
    if code == "projection_mismatch":
        return label, f"题设采用{fmt(want)}，图纸声明为{fmt(got)}。请核对主视方向和其他视图方位。"
    if code == "projection_alignment":
        rule = {
            "front_left_y": "主视图和左视图应高平齐",
            "front_top_x": "主视图和俯视图应长对正",
            "top_left": "俯视图和左视图应宽相等",
        }.get(issue.get("axis"), "两视图投影应对齐")
        return label, f"{rule}。纸面错开{fmt(got)}mm，将偏差缩小到{fmt(want)}mm以内。"
    if code in {"missing_circle", "extra_circle"}:
        spec = want if code == "missing_circle" else got
        if isinstance(spec, dict):
            action = "请补画" if code == "missing_circle" else "请核对并移除多出的"
            return label, f"{action}圆心在{fmt(spec['center'])}、直径为{fmt(spec['diameter'])} mm 的圆。"
    if code == "circle_center_error":
        if isinstance(want, (list, tuple)) and isinstance(got, (list, tuple)):
            steps = []
            for v0, v1, pos, neg in zip(want, got, ("右", "上"), ("左", "下")):
                delta = round(v0 - v1, 1 if scan else 2)
                if delta:
                    steps.append(f"向{pos if delta > 0 else neg}移{fmt(abs(delta))}mm")
            if steps:
                return label, "按答案视图方向，将圆心" + "、".join(steps) + f"，定位到{fmt(want)}mm。"
        return (
            label,
            f"圆心从参考位置{fmt(want)}偏到{fmt(got)}，相差{fmt(issue['error_mm'])} mm。请从定位基准重新量取。",
        )
    if code == "circle_diameter_error":
        actual = round(got, 1 if scan else 2)
        return label, f"直径由{fmt(actual)}mm改为{fmt(want)}mm，半径取{fmt(want / 2)}mm。"
    if code in {"missing_line", "extra_line", "long_line", "short_line"}:
        layer = got if code in {"extra_line", "long_line"} else want
        name = LAYERS.get(layer, "图线")
        gap = issue.get("uncovered_mm")
        detail = f"差异段合计约{fmt(gap)} mm。" if gap is not None else ""
        title = name + label if code in {"long_line", "short_line"} else label + name
        return title, base + detail
    if code == "duplicate_dimension" and issue.get("cand_text"):
        return label, f"同一位置标了两次{issue['cand_text']}。保留原标注，删除高亮的重复尺寸。"
    if code == "dimension_value_mismatch":
        expected = issue.get("ref_text")
        if (
            expected
            and issue.get("cand_text")
            and expected != issue["cand_text"]
            and "<>" not in expected
        ):
            return label, f"把{field}从{fmt(got)}改为{fmt(want)}。按答案写作{expected}。"
        return label, f"把{field}从{fmt(got)}改为{fmt(want)}。"
    if code == "wrong_line_type" and want in LAYERS and got in LAYERS:
        return label, f"将高亮处的{LAYERS[got]}改成{LAYERS[want]}，长度和端点不变。"
    if code == "missing_obligation":
        if issue.get("ref_text") and "<>" not in issue["ref_text"]:
            return label + field, f"在高亮位置补标{issue['ref_text']}，标明{field}{fmt(want)}。"
        return label + field, f"请补标{field}，参考要求为{fmt(want)}。核对被测对象和引出位置。"
    if code == "dimension_quantity_mismatch":
        return label, f"该组有{fmt(want)}处相同特征。将数量前缀从{fmt(got)}改成{fmt(want)}。"
    if (
        code == "dimension_measurement_mismatch"
        and isinstance(want, (int, float))
        and isinstance(got, (int, float))
    ):
        unit = "Ø" if any(sym in (issue.get("ref_text") or "") for sym in ("Ø", "⌀", "Φ")) else ""
        measured = issue.get("measured")
        if measured is not None and abs(measured - want) < (0.45 if scan else 0.05) and want != got:
            return (
                label,
                f"实测约{unit}{fmt(round(measured, 1 if scan else 3))}，与参考值一致。保留轮廓，把标注{unit}{fmt(got)}改成{unit}{fmt(want)}。",
            )
        if want == got and measured is not None:
            return (
                label,
                f"标注{unit}{fmt(want)}与参考值一致，实测为{fmt(round(measured, 2))}。调整被标注的几何对象至{fmt(want)}，保留原注值。",
            )
    if scan and code == "dimension_measurement_mismatch":
        return (
            label,
            (
                f"参考值为{fmt(want)}，图上读到{fmt(got)}，按比例量得约{fmt(issue['measured'])}。"
                "请核对原稿上的数字、引线和所量部位。"
            ),
        )
    if code in {
        "dimension_value_mismatch",
        "dimension_measurement_mismatch",
        "dimension_callout_mismatch",
    }:
        return (
            label,
            base
            if code != "dimension_callout_mismatch"
            else f"{field}应为{fmt(want)}，当前为{fmt(got)}。请核对剖视和引注。",
        )
    if code == "closed_dimension_chain":
        axis = issue.get("axis", "").upper()
        if issue.get("cand_text"):
            return (
                label,
                f"{axis}向尺寸构成闭环。保留定位基准，将多余的{issue['cand_text']}标为参考尺寸或删去。",
            )
        return (
            label,
            f"{axis} 向的分段尺寸和总长重复约束了同一段。请保留定位基准，将一处非控制尺寸改为参考尺寸或移除。",
        )
    if code.startswith("required_"):
        return label, f"{label}。题设要求为{fmt(want)}，当前为{fmt(got)}。请按题设修改并核对图签。"
    return label, base


def feedback(group, issues, roles, *, scan=False):
    rows = [issues[i] for i in group["indices"]]
    main = rows[0]
    codes = list(dict.fromkeys(row["code"] for row in rows))
    title, body = _text(main, scan)
    if "circle_center_error" in codes and "circle_diameter_error" in codes:
        title = "圆心与直径有误"
    if group["key"] == "circles":
        seen = {main["code"]}
        for row in rows[1:]:
            if row["code"] in {"circle_center_error", "circle_diameter_error", "wrong_line_type"} - seen:
                body += _text(row, scan)[1]
                seen.add(row["code"])
        if set(codes) - seen:
            dim = next(
                (r for r in rows if r["code"] == "dimension_value_mismatch" and r.get("ref_text")), None
            )
            if dim:
                body += f"把引注{dim.get('cand_text') or fmt(dim.get('actual'))}同步改成{dim['ref_text']}，此处合并扣分。"
            else:
                body += "补齐孔的定位尺寸和引注，此处合并计分。"
    view = main.get("ref_view")
    if view in roles and main["code"] != "missing_view":
        title = roles[view] + " · " + title
    links = list(dict.fromkeys(k for row in rows for k in related(row) if k is not None))
    return {
        "code": main["code"],
        "codes": codes,
        "title": title,
        "feedback": body,
        "issue_indices": group["indices"],
        "related_ids": links,
        "category": group["key"],
        **location(main),
    }
