"""Open CASCADE hidden-line removal with metric coordinates and occlusion cleanup."""

from __future__ import annotations

import io
import itertools
import math
from collections import defaultdict

from OCP.Bnd import Bnd_Box
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepLib import BRepLib
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.GCPnts import GCPnts_QuasiUniformDeflection
from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from OCP.HLRAlgo import HLRAlgo_Projector
from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape, HLRBRep_PolyAlgo, HLRBRep_PolyHLRToShape
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_Reader
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

VIEWS = {
    "front": ((0, -1, 0), (1, 0, 0)),
    "top": ((0, 0, 1), (1, 0, 0)),
    "left": ((-1, 0, 0), (0, -1, 0)),
}
EPS = 1e-6


def _count(body, kind):
    ex = TopExp_Explorer(body, kind)
    n = 0
    while ex.More():
        n += 1
        ex.Next()
    return n


def read_step(data):
    # BytesIO avoids narrow-character path restrictions in the OCCT exchange library.
    reader = STEPControl_Reader()
    if reader.ReadStream("input.step", io.BytesIO(data)) != IFSelect_RetDone:
        raise ValueError("无法读取 STEP 文件，请核对文件内容和格式。")
    reader.SetSystemLengthUnit(1.0)
    roots = reader.TransferRoots()
    if not roots or reader.OneShape().IsNull():
        raise ValueError("STEP 中没有可转换的几何体。")
    body = reader.OneShape()
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(body, box, False, False)
    if box.IsVoid() or box.IsOpen():
        raise ValueError("STEP 模型为空或没有有限边界。")
    bounds = [round(v, 6) for v in box.Get()]
    x, y, z = (round(bounds[i + 3] - bounds[i], 6) for i in range(3))
    if not math.isfinite(x + y + z) or max(x, y, z) < EPS:
        raise ValueError("STEP 模型没有可投影的长度。")
    return body, {
        "roots": roots,
        "solids": _count(body, TopAbs_SOLID),
        "faces": _count(body, TopAbs_FACE),
        "bounds_mm": bounds,
        "size_mm": [x, y, z],
    }


def _union(spans):
    merged = []
    for a, b in sorted(spans):
        if b - a < 1e-8:
            continue
        if merged and a <= merged[-1][1] + 1e-7:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def _by_visibility(records):
    """Collect adjoining edge fragments. The nearer solid edge masks hidden portions."""
    visible = _union(records["visible"])
    for span in visible:
        yield "visible", span
    for a, b in _union(records["hidden"]):
        for lo, hi in visible:
            if lo >= b:
                break
            if hi <= a:
                continue
            if lo > a + 1e-7:
                yield "hidden", (a, lo)
            a = max(a, hi)
            if a >= b:
                break
        if a + 1e-7 < b:
            yield "hidden", (a, b)


def _pt(p):
    return [round(p[0], 6), round(p[1], 6)]


def _point_on_ring(center, radius, angle):
    return _pt((center[0] + radius * math.cos(angle), center[1] + radius * math.sin(angle)))


class _Edges:
    def __init__(self, role, origin, deflection):
        self.role = role
        self.origin = origin
        self.deflection = deflection
        self.lines = defaultdict(lambda: defaultdict(list))
        self.rings = defaultdict(lambda: defaultdict(list))
        self.paths = {}
        self.skipped = 0

    def xy(self, p):
        return (p.X() - self.origin[0], p.Y() - self.origin[1])

    def segment(self, a, b, layer):
        length = math.dist(a, b)
        if length < EPS:
            return
        u, v = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        if u < -1e-9 or abs(u) <= 1e-9 and v < 0:
            u, v = -u, -v
        key = (round(u, 10), round(v, 10), round(u * a[1] - v * a[0], 6))
        self.lines[key][layer].append(tuple(sorted([u * x + v * y for x, y in (a, b)])))

    def collect(self, curve, layer):
        lo, hi = curve.FirstParameter(), curve.LastParameter()
        a = self.xy(curve.Value(lo))
        b = self.xy(curve.Value(hi))
        kind = curve.GetType()
        if kind == GeomAbs_Line:
            self.segment(a, b, layer)
            return
        if kind == GeomAbs_Circle:
            ring = curve.Circle()
            center = self.xy(ring.Location())
            r = round(ring.Radius(), 6)
            if r < EPS:
                return
            # Convert OCCT's curve-local parameter to CCW angles in the paper frame.
            start = a if ring.Axis().Direction().Z() > 0 else b
            t = math.atan2(start[1] - center[1], start[0] - center[0]) % math.tau
            end = t + abs(hi - lo)
            slots = self.rings[(*_pt(center), r)][layer]
            slots.append((t, min(end, math.tau)))
            if end > math.tau:
                slots.append((0, min(end - math.tau, math.tau)))
            return
        sample = GCPnts_QuasiUniformDeflection(curve, self.deflection)
        if not sample.IsDone() or sample.NbPoints() < 2:
            raise ValueError("投影曲线离散失败")
        points = [self.xy(sample.Value(i)) for i in range(1, sample.NbPoints() + 1)]
        length = math.dist(a, b)
        if length > EPS and all(
            abs((x - a[0]) * (b[1] - a[1]) - (y - a[1]) * (b[0] - a[0])) <= length * EPS
            for x, y in points
        ):
            for p, q in itertools.pairwise(points):
                self.segment(p, q, layer)
            return
        pts = [_pt(q) for q in points]
        key = tuple(map(tuple, pts))
        if len(set(key)) > 1:
            self.paths.setdefault(min(key, key[::-1]), {"layer": layer, "points": pts})

    def add(self, shape, layer):
        if shape.IsNull():
            return
        BRepLib.BuildCurves3d_s(shape)
        ex = TopExp_Explorer(shape, TopAbs_EDGE)
        while ex.More():
            try:
                self.collect(BRepAdaptor_Curve(TopoDS.Edge_s(ex.Current())), layer)
            except (RuntimeError, ValueError, ArithmeticError):
                self.skipped += 1
            ex.Next()

    def result(self):
        curves = list(self.paths.values())
        circles = []
        for (u, v, h), records in self.lines.items():
            for layer, (a, b) in _by_visibility(records):
                pts = [_pt((u * t - v * h, v * t + u * h)) for t in (a, b)]
                if math.dist(*pts) > EPS:
                    curves.append({"layer": layer, "points": pts})
        for (x, y, r), records in self.rings.items():
            for layer, (a, b) in _by_visibility(records):
                if (b - a) * r < EPS:
                    continue
                if b - a > math.tau - 1e-7:
                    circles.append({"layer": layer, "center": [x, y], "diameter": round(2 * r, 6)})
                    continue
                step = 2 * math.acos(max(0.9, 1 - self.deflection / r))
                count = max(2, math.ceil((b - a) / max(step, 1e-5)))
                points = [_point_on_ring((x, y), r, a + (b - a) * i / count) for i in range(count + 1)]
                curves.append(
                    {
                        "layer": layer,
                        "points": points,
                        "arc": {
                            "center": [x, y],
                            "radius": r,
                            "start_deg": math.degrees(a),
                            "end_deg": math.degrees(b),
                        },
                    }
                )
        for prefix, items in [("L", curves), ("C", circles)]:
            for k, row in enumerate(items, 1):
                row["id"] = f"{self.role}-{prefix}{k:03d}"
                row["width_mm"] = 0.5 if row["layer"] == "visible" else 0.25
        return curves, circles


def _project(body, frame, polygonal, deflection):
    direction, xaxis = frame
    projector = HLRAlgo_Projector(gp_Ax2(gp_Pnt(), gp_Dir(*direction), gp_Dir(*xaxis)))
    if polygonal:
        BRepMesh_IncrementalMesh(body, deflection, False, 0.15, False)
        algo = HLRBRep_PolyAlgo()
        algo.Load(body)
        algo.Projector(projector)
        algo.Update()
        res = HLRBRep_PolyHLRToShape()
        res.Update(algo)
        return res
    algo = HLRBRep_Algo()
    algo.Add(body)
    algo.Projector(projector)
    algo.Update()
    algo.Hide()
    return HLRBRep_HLRToShape(algo)


def views(body, model, scale, warnings):
    x, y, z = model["size_mm"]
    x0, y0, z0, _, y1, _ = model["bounds_mm"]
    origins = {"front": (x0, z0), "top": (x0, y0), "left": (-y1, z0)}
    sizes = {"front": (x, z), "top": (x, y), "left": (y, z)}
    deflection = min(max(x, y, z) * 0.001, 0.015 / scale)
    for role, frame in VIEWS.items():
        for polygonal in (False, True):
            try:
                result = _project(body, frame, polygonal, deflection)
                edges = _Edges(role, origins[role], deflection)
                for name, layer in [
                    ("VCompound", "visible"),
                    ("OutLineVCompound", "visible"),
                    ("HCompound", "hidden"),
                    ("OutLineHCompound", "hidden"),
                ]:
                    edges.add(getattr(result, name)(), layer)
                curves, circles = edges.result()
                if curves or circles or min(sizes[role]) <= EPS:
                    break
                raise ValueError("该方向没有投影边")
            except (RuntimeError, ValueError, ArithmeticError) as exc:
                if polygonal:
                    raise ValueError(f"{role} 方向无法完成消隐投影") from exc
        if polygonal:
            warnings.append(f"{role} 使用三角网格消隐，请复核曲面轮廓和圆弧。")
        if edges.skipped:
            warnings.append(f"{role} 有 {edges.skipped} 条投影边无法离散，请核查原件。")
        if not curves and not circles:
            warnings.append(f"{role} 投影为空，请核对退化方向。")
        yield {
            "id": role,
            "role": role,
            "page": 1,
            "scale": scale,
            "size_mm": list(sizes[role]),
            "origin_mm": list(origins[role]),
            "camera": list(frame[0]),
            "x_direction": list(frame[1]),
            "hlr": "polygonal" if polygonal else "exact",
            "curves": curves,
            "circles": circles,
            "dimensions": [],
        }
