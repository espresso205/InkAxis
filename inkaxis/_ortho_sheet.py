"""One paper-space drawing plan for native DXF dimensions and a layered vector PDF."""

from __future__ import annotations

import math

import ezdxf
import pymupdf
from ezdxf.enums import TextEntityAlignment

from ._ortho_layout import number, paper

MM = 72 / 25.4
STYLES = {
    "visible": (0.5, None),
    "hidden": (0.25, (3, 1.5)),
    "center": (0.25, (7, 1.5, 1, 1.5)),
    "frame": (0.5, None),
    "legend": (0.25, None),
    "annotation": (0.25, None),
    "dimension": (0.25, None),
}


def _pdf(point):
    return pymupdf.Point(point[0] * MM, (297 - point[1]) * MM)


class Sheet:
    def __init__(self, title):
        self.dxf = ezdxf.new("R2013", setup=True, units=4)
        self.dxf.styles.new("INKAXIS", dxfattribs={"font": "simhei.ttf"})
        self.dxf.appids.add("INKAXIS")
        self.doc = pymupdf.open()
        self.doc.set_metadata({"title": title, "creator": "InkAxis / Open CASCADE"})
        self.page = self.doc.new_page(width=420 * MM, height=297 * MM)
        self.cjk = pymupdf.Font("cjk")
        self.page.insert_font(fontname="iaCJK", fontbuffer=self.cjk.buffer)
        self.groups = {}
        for label, (width, pattern) in STYLES.items():
            linetype = "CONTINUOUS"
            if pattern:
                linetype = "IA_" + label.upper()
                self.dxf.linetypes.add(
                    linetype, pattern=[sum(pattern), *[v * (-1) ** i for i, v in enumerate(pattern)]]
                )
            self.dxf.layers.add(label, linetype=linetype, lineweight=round(100 * width), color=7)
            self.groups[label] = self.doc.add_ocg(label)
        self.space = self.dxf.modelspace()
        self.space.dxf.extmin = (0, 0, 0)
        self.space.dxf.extmax = (420, 297, 0)
        self.dxf.set_modelspace_vport(310, center=(210, 148.5))

    def style(self, label):
        width, pattern = STYLES[label]
        dash = "[" + " ".join(str(p * MM) for p in pattern) + "] 0" if pattern else None
        return {"color": (0, 0, 0), "width": width * MM, "dashes": dash, "oc": self.groups[label]}

    def stroke(self, points, label="legend", *, arc=None):
        attr = {"layer": label}
        if arc:
            obj = self.space.add_arc(
                arc["center"], arc["radius"], arc["start_deg"], arc["end_deg"], dxfattribs=attr
            )
        elif len(points) == 2:
            obj = self.space.add_line(*points, dxfattribs=attr)
        else:
            obj = self.space.add_lwpolyline(points, dxfattribs=attr)
        self.page.draw_polyline([_pdf(p) for p in points], **self.style(label))
        return obj

    def string(self, pt, text, h=3.4, label="annotation", rot=0, width=100, bold=False):
        # For CJK text use the embedded Droid Sans Fallback shipped with MuPDF.
        chinese = not text.isascii() and any(ord(c) > 255 for c in text)
        font = "iaCJK" if chinese else ("hebo" if bold else "helv")
        advance = (
            self.cjk.text_length(text, fontsize=1)
            if chinese
            else pymupdf.get_text_length(text, fontname=font, fontsize=1)
        )
        h = min(h, width / max(advance, 0.1))
        p = _pdf(pt)
        dx, dy = advance * h * MM / 2, h * MM * (0.36 if chinese else 0.34)
        origin = (p.x + dy, p.y + dx) if rot else (p.x - dx, p.y + dy)
        self.page.insert_text(
            origin, text, fontsize=h * MM, fontname=font, rotate=rot, oc=self.groups[label]
        )
        attrs = {"layer": label, "rotation": rot, "style": "INKAXIS" if chinese else "OpenSans"}
        self.space.add_text(
            text, height=h * (0.85 if chinese else 0.73), dxfattribs=attrs
        ).set_placement(pt, align=TextEntityAlignment.MIDDLE_CENTER)

    def frame(self, title, scale, digest):
        self.stroke([(25, 10), (410, 10), (410, 287), (25, 287), (25, 10)], "frame")
        # Teaching release title block inside the frame, with a model identifier.
        self.stroke([(230, 10), (230, 42), (410, 42)], "frame")
        for x in (276, 371):
            self.stroke([(x, 10), (x, 42)])
        self.stroke([(230, 21), (410, 21)])
        self.stroke([(371, 31.5), (410, 31.5)])
        self.string((253, 33.9), "墨衡工坊", 5.8)
        self.string((253, 26.2), "I N K A X I S", 3.3, bold=True)
        self.string((253, 15.5), "工程制图  /  教学用图", 3.3, width=42)
        self.string((323.5, 31.5), title, 6, width=86, bold=True)
        self.string((323.5, 15.5), f"IA   /   {digest[:12].upper()}     ·     STEP", 3.6, width=88)
        ratio = f"{number(scale)}:1" if scale >= 1 else f"1:{number(1 / scale)}"
        self.string((390.5, 36.8), f"比例   {ratio}", 3.6, width=34)
        self.string((390.5, 26.2), "第一角投影", 3.5)
        self.string((390.5, 15.5), "A3   /   1   OF   1", 3.6, bold=True, width=34)
        self.string((106, 33.5), "图线说明", 3.7)
        for x, layer, caption in (
            (39, "visible", "可见轮廓"),
            (85, "hidden", "不可见轮廓"),
            (136, "center", "中心线"),
        ):
            # Keep the legend off the geometry layers in both file formats.
            self.space.add_line(
                (x, 24),
                (x + 18, 24),
                dxfattribs={
                    "layer": "legend",
                    "linetype": self.dxf.layers.get(layer).dxf.linetype,
                    "lineweight": round(100 * STYLES[layer][0]),
                },
            )
            style = self.style(layer)
            style["oc"] = self.groups["legend"]
            self.page.draw_line(_pdf((x, 24)), _pdf((x + 18, 24)), **style)
            self.string((x + 30, 24), caption, 3.2)
        self.string(
            (110, 15.8),
            "尺寸单位为毫米。图示为自动投影，制造前应复核尺寸、基准与技术要求。",
            3.3,
            width=163,
        )

    def arrow(self, tip, tail):
        length = math.dist(tip, tail)
        if length < 1e-8:
            return
        u, v = ((tail[i] - tip[i]) / length for i in (0, 1))
        a = (tip[0] + u * 2.5 - v * 0.42, tip[1] + v * 2.5 + u * 0.42)
        b = (tip[0] + u * 2.5 + v * 0.42, tip[1] + v * 2.5 - u * 0.42)
        self.space.add_solid([tip, a, b], dxfattribs={"layer": "dimension"})
        self.page.draw_polyline(
            [_pdf(p) for p in (tip, a, b, tip)], color=None, fill=(0, 0, 0), oc=self.groups["dimension"]
        )

    def _linear_picture(self, a, b, d, marker):
        i = 0 if d["axis"] == "x" else 1
        j = 1 - i
        level = d["base_mm"][j]
        ends = []
        for point in (a, b):
            sign = 1 if level > point[j] else -1
            start = list(point)
            start[j] += sign * 0.9
            stop = list(point)
            stop[j] = level + sign * 2
            self.stroke([start, stop], "dimension")
            stop[j] = level
            ends.append(stop)
        p, q = ends
        self.stroke([p, q], "dimension")
        if p[i] <= marker[i] <= q[i]:
            self.arrow(p, q)
            self.arrow(q, p)
        else:
            for point, sign in ((p, -1), (q, 1)):
                tail = list(point)
                tail[i] += sign * 3
                if (marker[i] - point[i]) * sign > 0:
                    tail[i] = marker[i] + sign * (len(d["text"]) + 1)
                self.stroke([point, tail], "dimension")
                self.arrow(point, tail)

    def dimension(self, view, d):
        a, b = [paper(view, p) for p in d["points"]]
        marker = paper(view, d["text_position"])
        kwargs = {
            "text": d["text"],
            "override": {"dimlfac": 1 / view["scale"], "dimtxt": 2.5, "dimasz": 2.5, "dimdec": 6},
            "dxfattribs": {"layer": "dimension"},
        }
        if d["kind"] == "linear":
            dim = self.space.add_linear_dim(
                d["base_mm"], a, b, angle=90 if d["axis"] == "y" else 0, **kwargs
            )
        else:
            dim = self.space.add_diameter_dim(paper(view, d["anchor"]), mpoint=a, **kwargs)
        dim.render()
        entity = dim.dimension
        if abs(entity.get_measurement() / view["scale"] - d["value"]) > 1e-5:
            raise ValueError(f"尺寸实测值回读失败 {d['id']}")
        entity.dxf.text_midpoint = marker
        self.bind(entity, d)
        # The anonymous block contains the exact arrows, witness lines and text
        # shown in the PDF. Keep the DIMENSION definition points independently editable.
        block = entity.get_geometry_block()
        block.delete_all_entities()
        model = self.space
        self.space = block
        if d["kind"] == "linear":
            self._linear_picture(a, b, d, marker)
        else:
            self.stroke(d["leader_mm"], "dimension")
            self.arrow(*d["leader_mm"][:2])
        self.string(marker, d["text"], 3.5, label="dimension", rot=90 if d.get("axis") == "y" else 0)
        self.space = model

    def bind(self, obj, row):
        row["dxf_handle"] = obj.dxf.handle
        targets = row.get("targets", row.get("binding", {}).get("ids", []))
        obj.set_xdata(
            "INKAXIS",
            [(1000, self.view_id), (1000, row["id"]), (1000, "")] + [(1000, t) for t in targets],
        )

    def view(self, view):
        self.view_id = view["id"]
        for layer in ("center", "hidden", "visible"):
            for curve in view["curves"]:
                if curve["layer"] != layer:
                    continue
                arc = curve.get("arc")
                if arc:
                    arc = {
                        **arc,
                        "center": paper(view, arc["center"]),
                        "radius": arc["radius"] * view["scale"],
                    }
                obj = self.stroke([paper(view, p) for p in curve["points"]], layer, arc=arc)
                self.bind(obj, curve)
            for circle in view["circles"]:
                if circle["layer"] != layer:
                    continue
                center = paper(view, circle["center"])
                radius = circle["diameter"] * view["scale"] / 2
                obj = self.space.add_circle(center, radius, dxfattribs={"layer": layer})
                self.bind(obj, circle)
                self.page.draw_circle(_pdf(center), radius * MM, **self.style(layer))
        for dim in view["dimensions"]:
            self.dimension(view, dim)


def save_sheet(root, drawing):
    sheet = Sheet(drawing["title"])
    try:
        sheet.frame(drawing["title"], drawing["sheet"]["scale"], drawing["source"]["sha256"])
        for view in drawing["views"]:
            sheet.view(view)
        sheet.dxf.saveas(root / "drawing.dxf")
        sheet.doc.subset_fonts()
        sheet.doc.save(root / "drawing.pdf", garbage=4, deflate=True)
    finally:
        sheet.doc.close()
    # Reopen serialized entities rather than trusting only the in-memory objects.
    doc = ezdxf.readfile(root / "drawing.dxf")
    if doc.audit().has_errors:
        raise ValueError("DXF 结构校验失败。")
    verified = 0
    for view in drawing["views"]:
        for row in view["dimensions"]:
            entity = doc.entitydb[row["dxf_handle"]]
            ids = [item.value for item in entity.get_xdata("INKAXIS")]
            actual = abs(entity.get_measurement()) / view["scale"]
            if (
                ids[:2] != [view["id"], row["id"]]
                or entity.dxf.text != row["text"]
                or abs(actual - row["value"]) > 1e-5
            ):
                raise ValueError(f"DXF 标注回读与图元不一致 {row['id']}")
            verified += 1
    with pymupdf.open(root / "drawing.pdf") as doc:
        if len(doc) != 1 or not doc[0].get_drawings() or doc[0].get_images():
            raise ValueError("PDF 矢量图纸回读失败。")
    return verified
