"""DXF import. Do not explode a DIMENSION into anonymous drafting lines."""

from __future__ import annotations

import math
import re

import ezdxf
from ezdxf.math import Vec3
from ezdxf.path import make_path
from ezdxf.render.hatching import hatch_entity
from ezdxf.tools.text import plain_mtext
from ezdxf.units import conversion_factor

_FACTORS = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "ft": 304.8}


def _factor(doc, drawing):
    if "units" in drawing.layout:
        units = drawing.layout["units"]
        if units not in _FACTORS:
            raise ValueError("DXF 单位仅支持 mm、cm、m、in、ft")
        return _FACTORS[units]
    if doc.units:
        try:
            return conversion_factor(doc.units, 4)
        except (IndexError, TypeError, ValueError):
            pass
    drawing.warn("DXF 长度单位未知，暂按毫米显示，请显式指定 units。")
    drawing.has_unreadable_dims = True
    return 1.0


def _layer(name, linetype):
    if re.search("CENTER|CENTRE|DASHDOT|点画|轴线|中心", linetype, re.IGNORECASE):
        return "center"
    if re.search("HIDDEN|DASHED|虚线", linetype, re.IGNORECASE):
        return "hidden"
    if re.search("HATCH|剖面", name, re.IGNORECASE):
        return "hatch"
    if re.search("CENTER|CENTRE|点画|轴线|中心", name, re.IGNORECASE):
        return "center"
    if re.search("HIDDEN|DASHED|不可见|虚线", name, re.IGNORECASE):
        return "hidden"
    if linetype.upper() != "CONTINUOUS":
        return "unknown"
    if name.casefold() == "nx_25" or re.search(
        "DIMENSION|ANNOTATION|标注|图框", name, re.IGNORECASE
    ):
        return "unknown"
    return "visible"


def _display(entity, measured):
    """Keep the actual override and the dimension picture distinct."""
    raw = entity.dxf.get("text", "<>")
    block = entity.get_geometry_block()
    lines = (
        []
        if block is None
        else [e.plain_text().strip() for e in block if e.dxftype() in ("TEXT", "MTEXT")]
    )
    picture = " ".join(lines).strip()
    if raw and not raw.strip():
        return "", picture
    if raw in ("", "<>") and picture:
        return picture, picture
    scale = 1.0 if entity.dimtype in (2, 5) else abs(entity.override().get("dimlfac", 1.0))
    numeric = f"{measured * scale:.12g}"
    if raw in ("", "<>"):
        raw = {3: "Ø<>", 4: "R<>", 2: "<>°", 5: "<>°"}.get(entity.dimtype, "<>")
    return plain_mtext(raw).replace("<>", numeric), picture


def _dimension(entity, key, xy, factor, drawing):
    t = entity.dimtype
    kind = {0: "linear", 1: "linear", 2: "angle", 3: "diameter", 4: "radius", 5: "angle"}.get(t)
    if kind is None:
        drawing.warn("存在未支持的 DXF 尺寸类型，需核对原图。")
        drawing.has_unreadable_dims = True
        return
    dxf = entity.dxf
    amount = float(entity.get_measurement())
    text, picture = _display(entity, amount)
    unit = 1.0 if kind == "angle" else factor
    item = {"id": key, "kind": kind, "text": text, "measured": abs(amount) * unit}
    if not picture:
        drawing.warn("部分 DIMENSION 未保存可见文字图块，请核查实际显示。")
        if dxf.get("text", "<>") in ("", "<>"):
            item["uncertain"] = True
    elif text != picture and "<>" not in dxf.text:
        item["picture_text"] = picture
        item["uncertain"] = True
        drawing.warn("DIMENSION 显示图块与文字字段不一致，请核查是否被覆盖。")
    match = re.match(
        r"^\s*(?:(\d+)\s*[xX×*-]\s*)?(?:[ØøΦφ⌀∅Rr]|深)?\s*([+-]?\d+(?:[.,]\d+)?)", text
    )
    if match and (not match[1] or int(match[1]) > 0):
        item["value"] = float(match[2].replace(",", ".")) * unit
        item["quantity"] = int(match[1] or 1)
        if kind == "angle" and (t == 2 or "°" not in text or re.search(r"°\s*\d", text)):
            # Two directed lines admit complementary sectors. ezdxf's computed
            # sector may differ from the one used in a rendered dimension.
            item["uncertain"] = True
            drawing.warn("两直线角度尺寸或非十进制度数需要核对选定角域和单位。")
    else:
        item["uncertain"] = ["value"]
        drawing.warn("部分尺寸文字隐藏或无法可靠解析，须人工核对。")
    if unit != 1:
        # The downstream text parser treats all unqualified numbers as mm.
        item["source_text"] = text
        item["text"] = ""
        item["uncertain"] = True
        drawing.warn("非毫米 DXF 的尺寸显示单位可能与模型单位不同，请复核。")
    if dxf.hasattr("text_midpoint"):
        item["text_position"] = xy(entity.ocs().to_wcs(dxf.text_midpoint))
    if t in (0, 1):
        a, b = dxf.defpoint2, dxf.defpoint3
        item["points"] = [xy(a), xy(b)]
        item["anchor"] = xy(a.lerp(b))
        angle = math.radians(dxf.angle) if t == 0 else math.atan2(b.y - a.y, b.x - a.x)
        if abs(math.sin(angle)) < 1e-8:
            item["axis"] = "x"
        elif abs(math.cos(angle)) < 1e-8:
            item["axis"] = "y"
        elif t == 0:
            item["axis_angle"] = math.degrees(angle)
    elif t in (3, 4):
        a, b = dxf.defpoint, dxf.defpoint4
        item["points"] = [xy(a), xy(b)]
        item["anchor"] = xy(a.lerp(b) if t == 3 else a)
    elif t == 5:
        item["anchor"] = xy(dxf.defpoint4)
    else:
        a, b, c, d = dxf.defpoint2, dxf.defpoint3, dxf.defpoint4, dxf.defpoint
        ab, cd = b - a, d - c
        denom = ab.x * cd.y - ab.y * cd.x
        if abs(denom) < 1e-12:
            drawing.warn("角度尺寸的两条边无法确定交点。")
            drawing.has_unreadable_dims = True
            return
        item["anchor"] = xy(a + ab * (((c.x - a.x) * cd.y - (c.y - a.y) * cd.x) / denom))
    drawing.dimension(1, item)


def read_dxf(path, drawing):
    doc = ezdxf.readfile(path)
    factor = _factor(doc, drawing)
    drawing.source.update(mm_per_unit=factor, dxf_version=doc.dxfversion)
    name = drawing.layout.get("dxf_layout", "Model")
    try:
        space = doc.layouts.get(name)
    except KeyError as exc:
        raise ValueError(f"DXF 中不存在空间 {name}") from exc
    drawing.start_pages([{"page": 1, "layout": space.name}])
    if all(doc.layers.has_entry(s) for s in ("NX_25", "NX_50")):
        drawing.warn("NX 导出可能已将文字、尺寸线及虚线打散为普通线段，请核实线型与分区。")

    def xy(point):
        return [float(point.x * factor), float(point.y * factor)]

    def skipped(entity, reason):
        drawing.stats["unsupported"] += 1
        drawing.warn(f"部分 {entity.dxftype()} 图元未转换，需核查源文件。")

    def visit(entity, key, parent=None, stack=()):
        kind, dxf = entity.dxftype(), entity.dxf
        name = dxf.layer
        if parent and name == "0":
            name = parent["source_layer"]
        if dxf.get("invisible", 0) or name.casefold() == "defpoints":
            return
        layer = doc.layers.get(name) if doc.layers.has_entry(name) else None
        if layer is not None and (layer.is_off() or layer.is_frozen() or not layer.dxf.plot):
            drawing.stats["nonprinting"] += 1
            return
        line = dxf.linetype
        if line.upper() == "BYBLOCK":
            line = parent["linetype"] if parent else "CONTINUOUS"
        if line.upper() == "BYLAYER" and layer is not None:
            line = layer.dxf.linetype
        label = drawing.layer_map.get(name.casefold()) or _layer(name, line)
        if label == "ignore":
            drawing.stats["filtered"] += 1
            return
        style = {"id": key, "source_layer": name, "linetype": line, "layer": label}
        width = dxf.lineweight
        if width == -1 and layer is not None:
            width = layer.dxf.lineweight
        if width == -2 and parent and "width_mm" in parent:
            style["width_mm"] = parent["width_mm"]
        elif width >= 0:
            style["width_mm"] = width / 100

        if kind == "INSERT":
            if dxf.name in stack or len(stack) >= 32 or entity.block() is None:
                skipped(entity, "cyclic or missing block")
                return
            instances = entity.multi_insert() if entity.mcount > 1 else [entity]
            for j, insert in enumerate(instances):
                for k, sub in enumerate(insert.virtual_entities(skipped_entity_callback=skipped)):
                    visit(sub, f"{key}/{j}/{k}", style, (*stack, dxf.name))
                for k, attr in enumerate(insert.attribs):
                    visit(attr, f"{key}/{j}/a{k}", style, (*stack, dxf.name))
            return
        if kind == "DIMENSION":
            _dimension(entity, key, xy, factor, drawing)
            return
        if kind in ("TEXT", "MTEXT", "ATTRIB"):
            if kind == "ATTRIB" and entity.is_invisible:
                return
            point = dxf.insert if kind == "MTEXT" else entity.ocs().to_wcs(dxf.insert)
            drawing.text(
                1,
                {
                    "id": key,
                    "text": entity.plain_text(),
                    "position_mm": xy(point),
                    "source_layer": name,
                },
            )
            return
        if kind in ("ATTDEF", "POINT", "SEQEND"):
            return
        if kind == "LINE":
            if abs(dxf.start.z - dxf.end.z) > 1e-6:
                drawing.warn("存在三维线段，已投影到 XY 平面，请核对。")
            drawing.stroke(1, style, points=[xy(dxf.start), xy(dxf.end)])
        elif kind == "CIRCLE" and abs(Vec3(dxf.extrusion).normalize().z) > 1 - 1e-9:
            drawing.stroke(
                1,
                style,
                center=xy(entity.ocs().to_wcs(dxf.center)),
                diameter=2 * dxf.radius * factor,
            )
        elif kind in ("ARC", "SPLINE", "LWPOLYLINE", "POLYLINE", "ELLIPSE", "CIRCLE"):
            pts = list(make_path(entity).flattening(drawing.tol / factor, segments=8))
            if pts and any(abs(p.z - pts[0].z) > 1e-6 for p in pts[1:]):
                drawing.warn("存在非平面曲线，已投影到 XY 平面，请核对。")
            drawing.stroke(1, style, points=[xy(p) for p in pts])
        elif kind == "HATCH":
            style["layer"] = "hatch"
            if dxf.solid_fill:
                drawing.warn("DXF 中的纯色填充未转为剖面线。")
            for index, (a, b) in enumerate(hatch_entity(entity, jiggle_origin=False)):
                style["id"] = f"{key}/h{index}"
                drawing.stroke(1, style, points=[xy(a), xy(b)])
        else:
            skipped(entity, "unsupported")

    for i, entity in enumerate(space):
        key = f"dxf-{entity.dxf.handle or i}"
        try:
            visit(entity, key)
        except (
            ezdxf.DXFError,
            ArithmeticError,
            TypeError,
            ValueError,
            AttributeError,
            NotImplementedError,
        ) as exc:
            drawing.stats["invalid"] += 1
            drawing.warn(f"图元 {key} 转换失败（{type(exc).__name__}），请核对源文件。")
            if entity.dxftype() in ("DIMENSION", "INSERT"):
                drawing.has_unreadable_dims = True
