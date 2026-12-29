"""Write editable CAD geometry, read back true DIMENSIONs and retain OCR provenance."""

import ezdxf
from ezdxf import zoom


def export_dxf(drawing, path):
    doc = ezdxf.new("R2013", setup=True)
    doc.units = 4 if drawing.get("units") == "mm" else 0
    doc.appids.add("INKAXIS")
    for name, color, width, style in [
        ("visible", 7, 50, "Continuous"),
        ("hidden", 2, 25, "DASHED"),
        ("center", 4, 25, "CENTER"),
        ("dimensions", 3, 25, "Continuous"),
        ("ocr_notes", 5, 25, "Continuous"),
    ]:
        doc.layers.add(name, color=color, lineweight=width, linetype=style)
    msp = doc.modelspace()
    witness = {}
    for v in drawing["views"]:
        ox, oy = v.get("box", [0, 0])[:2]

        def xy(p):
            return (p[0] + ox, p[1] + oy)

        def bind(e, obj):
            tags = [v["id"], obj["id"], obj.get("ocr_id", ""), *obj.get("targets", [])]
            e.set_xdata("INKAXIS", [(1000, t) for t in tags])
            witness[e.dxf.handle] = (obj, v)

        for line in v["curves"]:
            bind(
                msp.add_lwpolyline([xy(p) for p in line["points"]], dxfattribs={"layer": line["layer"]}),
                line,
            )
        circles = {c["id"]: c for c in v["circles"]}
        for c in circles.values():
            bind(msp.add_circle(xy(c["center"]), c["diameter"] / 2, dxfattribs={"layer": c["layer"]}), c)
        for note in v.get("notes", []):
            entity = msp.add_text(
                note["text"],
                dxfattribs=dict(
                    layer="ocr_notes", height=max(0.01, note["height"]), rotation=note["rotation"]
                ),
            )
            entity.set_placement(xy(note["position"]))
            bind(entity, note)
        for d in v["dimensions"]:
            anchor = xy(d["text_position"])
            options = dict(
                text=d["text"],
                dxfattribs={"layer": "dimensions"},
                override={"dimtxt": 2.5, "dimasz": 2, "dimgap": 0.8, "dimlfac": 1, "dimdec": 2},
            )
            if d["kind"] == "linear":
                points = list(map(xy, d["points"]))
                picture = msp.add_linear_dim(
                    anchor, *points, angle=90 if d["axis"] == "y" else 0, **options
                )
            else:
                c = circles[d["target"]]
                fn = msp.add_diameter_dim if d["kind"] == "diameter" else msp.add_radius_dim
                picture = fn(xy(c["center"]), radius=c["diameter"] / 2, location=anchor, **options)
            picture.render()
            bind(picture.dimension, d)
    zoom.extents(msp)
    doc.saveas(path)
    reopened = ezdxf.readfile(path)
    if reopened.audit().has_errors:
        raise ValueError("DXF图元校验失败。")
    count = 0
    for entity in reopened.modelspace():
        item, v = witness[entity.dxf.handle]
        tags = entity.get_xdata("INKAXIS")
        if tags[0].value != v["id"] or tags[1].value != item["id"]:
            raise ValueError("DXF关联失效。")
        x, y = v.get("box", [0, 0])[:2]

        def local(p):
            return [round(p[0] - x, 6), round(p[1] - y, 6)]

        if entity.dxftype() == "DIMENSION":
            amount = abs(entity.get_measurement())
            if entity.dxf.text != item["text"] or abs(amount - item["measured"]) > 0.001:
                raise ValueError(f"尺寸{item['id']}导出前后不一致。")
            item.update(measured=round(amount, 6), text=entity.dxf.text)
        elif entity.dxftype() == "TEXT":
            if item["text"] != entity.dxf.text:
                raise ValueError("未绑定尺寸的文字回读不一致。")
        elif entity.dxftype() == "CIRCLE":
            item.update(center=local(entity.dxf.center), diameter=round(entity.dxf.radius * 2, 6))
        else:
            item["points"] = [local(p) for p in entity.get_points("xy")]
        item["cad_handle"] = entity.dxf.handle
        count += 1
    if count != len(witness):
        raise ValueError("DXF导出缺少图元。")
    return count
