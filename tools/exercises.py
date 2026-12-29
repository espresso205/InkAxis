"""Independent 2D solutions and intentionally wrong submissions. No STEP/NX imports."""

from copy import deepcopy
import json
from pathlib import Path
import ezdxf


def write(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf8"
    )


def planar(folder):
    """Dimensioned answer from the drawing brief, drafted in model millimetres."""
    for error in (False, True):
        doc = ezdxf.new("R2010", setup=True, units=4)
        doc.dimstyles.get("EZDXF").dxf.dimlfac = 1
        m = doc.modelspace()
        m.add_lwpolyline(
            [(0, 0), (100, 0), (100, 60), (0, 60)], close=True, dxfattribs={"lineweight": 50}
        )
        for x, y, d in [(12, 10, 8), (12, 46, 8), (85, 10, 8), (85, 46, 8), (42, 30, 22), (66, 22, 6)]:
            m.add_circle((x, y), d / 2, dxfattribs={"lineweight": 50})
        # Outer size, datum offsets, then adjacent centre distances.
        for j, (a, b) in enumerate(zip([0, 12, 42, 66], [12, 42, 66, 85])):
            if error and j == 2:
                continue
            m.add_linear_dim(
                (a, 69), (a, 60 if not j else [0, 46, 30, 22][j]), (b, [46, 30, 22, 46][j])
            ).render()
        for j, (a, b) in enumerate(zip([0, 10, 22, 30], [10, 22, 30, 46])):
            m.add_linear_dim(
                (-9, a), ([0, 12, 66, 42][j], a), ([12, 66, 42, 12][j], b), angle=90
            ).render()
        m.add_linear_dim((0, 78), (0, 60), (100, 60), text="98" if error else "<>").render()
        m.add_linear_dim((-18, 0), (0, 0), (0, 60), angle=90).render()
        for x, y, d, angle, label in [
            (12, 10, 8, 40, "3-Ø8" if error else "4-Ø8"),
            (66, 22, 6, 30, "Ø6"),
            (42, 30, 22, 45, "Ø22"),
        ]:
            m.add_diameter_dim(center=(x, y), radius=d / 2, angle=angle, text=label).render()
        doc.saveas(folder / ("labels.dxf" if error else "answer.dxf"))
    write(folder / "drawing.json", dict(scale=1, views=[dict(id="face", role="unknown")]))
    for key, role in [("good", "FRONT"), ("bad", "TOP")]:
        write(folder / (key + ".json"), dict(views=[dict(id="IX75_" + role, role="unknown")]))


def line(key, points, layer="visible"):
    return dict(id=key, points=points, layer=layer)


def hole(key, x, y, d, layer="visible"):
    return dict(id=key, center=[x, y], diameter=d, layer=layer)


def span(key, ax, a, b):
    return dict(
        id=key,
        kind="linear",
        axis=ax,
        points=[[a, 0], [b, 0]] if ax == "x" else [[0, a], [0, b]],
        value=b - a,
        text=f"{b - a:g}",
    )


def make_bracket():
    # Top: stepped shoulder with two counterbores and a small indexing bore.
    top = dict(
        id="plan",
        role="top",
        box=[40, 45, 136, 101],
        scale=1,
        curves=[
            line("outline", [[0, 0], [96, 0], [96, 40], [80, 56], [0, 56], [0, 0]]),
            line("axis", [[2, 24], [90, 24]], "center"),
        ],
        circles=[
            hole("rimA", 20, 24, 18),
            hole("boreA", 20, 24, 10),
            hole("rimB", 68, 24, 18),
            hole("boreB", 68, 24, 10),
            hole("pin", 42, 45, 6),
        ],
        dimensions=[
            dict(id="cb", kind="diameter", text="2-Ø18深7 Ø10通", targets=["rimA", "rimB"]),
            dict(id="key", kind="diameter", text="Ø6通", target="pin"),
            span("origin", "x", 0, 20),
            span("pitch", "x", 20, 68),
            span("width", "y", 0, 56),
        ],
    )
    front = dict(
        id="main",
        role="front",
        box=[40, 134, 136, 152],
        scale=1,
        curves=[
            line("frame", [[0, 0], [96, 0], [96, 18], [0, 18], [0, 0]]),
            line("edge", [[80, 0], [80, 18]]),
        ],
        circles=[],
        dimensions=[span("length", "x", 0, 96), span("thick", "y", 0, 18)],
    )
    for i, x in enumerate((20, 68)):
        front["curves"] += [
            line(f"cb{i}", [[x - 9, 18], [x - 9, 11], [x - 5, 11], [x - 5, 0]], "hidden"),
            line(f"cbR{i}", [[x + 9, 18], [x + 9, 11], [x + 5, 11], [x + 5, 0]], "hidden"),
            line(f"axis{i}", [[x, -2], [x, 20]], "center"),
        ]
    for x in [39, 45]:
        front["curves"].append(line("pin" + str(x), [[x, 0], [x, 18]], "hidden"))
    left = dict(
        id="side",
        role="left",
        box=[180, 134, 236, 152],
        scale=1,
        curves=[
            line("frame", [[0, 0], [56, 0], [56, 18], [0, 18], [0, 0]]),
            line("wall", [[23, 18], [23, 11], [27, 11], [27, 0]], "hidden"),
            line("wall2", [[41, 18], [41, 11], [37, 11], [37, 0]], "hidden"),
            line("axis", [[32, -2], [32, 20]], "center"),
            line("pin1", [[8, 0], [8, 18]], "hidden"),
            line("pin2", [[14, 0], [14, 18]], "hidden"),
        ],
        dimensions=[],
        circles=[],
    )
    return dict(
        id="counterbore",
        units="mm",
        projection="first",
        sheet=dict(width=297, height=210, format="A4", scale=1),
        views=[front, top, left],
        warnings=[],
    )


def rotated(item, mirror=False):
    for v in item["views"]:

        def turn(p):
            return [135 - p[0], p[1] + 8] if mirror else [115 - p[1], p[0] + 8]

        for s in v["curves"] + v["dimensions"]:
            if s.get("points"):
                s["points"] = [turn(p) for p in s["points"]]
            if s.get("axis") and not mirror:
                s["axis"] = "y" if s["axis"] == "x" else "x"
        for h in v["circles"]:
            h["center"] = turn(h["center"])
    item["views"].reverse()
    return item


def challenges(folder):
    ref = make_bracket()
    write(folder / "bracket.json", ref)
    write(folder / "rotated.json", rotated(deepcopy(ref)))
    write(folder / "mirror.json", rotated(deepcopy(ref), True))
    student = deepcopy(ref)
    f, t, l = student["views"]
    f["curves"][2]["layer"] = "visible"
    f["curves"].pop(-1)
    l["box"] = [180, 137, 236, 155]
    t["dimensions"][0]["text"] = "2-Ø18深9 Ø10通"
    t["dimensions"].pop(1)
    t["dimensions"].append(span("redundant", "x", 0, 68))
    t["dimensions"].append(dict(span("copy", "x", 0, 20)))
    write(folder / "homework.json", student)
    blank = deepcopy(ref)
    blank["dimensions_readable"] = False
    for v in blank["views"]:
        v["dimensions"] = []
    blank["warnings"] = ["仅能读取轮廓，图纸未提供可验证的尺寸关联。"]
    write(folder / "unreadable.json", blank)


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    out = p.parse_args().folder
    out.mkdir(exist_ok=True, parents=True)
    planar(out)
    challenges(out)
