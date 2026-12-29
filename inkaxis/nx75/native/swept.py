"""STEP evidence for swept profiles, without the original sheet builder."""
import numpy as np
from simplecadapi._cpp._native import _occt as occ
from simplecadapi._cpp.occt.TopExp import TopExp
from simplecadapi._cpp.occt.TopTools import TopTools_IndexedMapOfShape

def indexed(shape, kind):
    items = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, kind, items)
    return [items.FindKey(i) for i in range(1, items.Extent() + 1)]


def read_step(path):
    reader = occ.STEPControl_Reader()
    if reader.ReadFile(str(path)) != occ.IFSelect_RetDone:
        raise ValueError(f"Could not read STEP: {path}")
    roots = reader.NbRootsForTransfer()
    if roots == 0 or reader.TransferRoots() != roots:
        raise ValueError(f"Incomplete STEP transfer: {path}")
    shape = reader.OneShape()
    if shape.IsNull():
        raise ValueError(f"STEP transfer produced a null shape: {path}")
    return shape


def measure(shape):
    curves, widths = [], []
    for solid in indexed(shape, occ.TopAbs_SOLID):
        for face in indexed(solid, occ.TopAbs_FACE):
            surface = occ.BRepAdaptor_Surface(occ.TopoDS.Face_s(face))
            if surface.GetType() == occ.GeomAbs_Plane:
                continue
            if surface.GetType() != occ.GeomAbs_BSplineSurface:
                raise ValueError("夹片存在无法按直母线复建的面")
            spline = surface.BSpline()
            if spline.IsURational() or spline.IsVRational():
                raise ValueError("夹片截面出现非单位权重")
            rows = np.array(
                [
                    [spline.Pole(i, j).Coord() for j in range(1, spline.NbVPoles() + 1)]
                    for i in range(1, spline.NbUPoles() + 1)
                ]
            )
            if (
                np.abs(rows[:, :, (0, 2)] - rows[0:1, :, (0, 2)]).max() > 1e-6
                or np.ptp(rows[:, :, 1], axis=1).max() > 1e-6
            ):
                raise ValueError("夹片的换向截面不恒定")
            widths.append(float(np.ptp(rows[:, 0, 1])))
            knots = [
                spline.VKnot(i)
                for i in range(1, spline.NbVKnots() + 1)
                for _ in range(spline.VMultiplicity(i))
            ]
            curves.append(
                {
                    "degree": spline.VDegree(),
                    "knots": knots,
                    "poles": rows[0][:, [0, 2]].tolist(),
                }
            )
    if len(curves) != 4 or max(widths) - min(widths) > 1e-6:
        raise ValueError("原件没有四条等宽夹片的独立截面边")
    curves.sort(key=lambda c: c["poles"][0][1])
    for lower, upper in zip(curves[:2], reversed(curves[2:]), strict=True):
        if (
            lower["degree"] != upper["degree"]
            or not np.allclose(lower["knots"], upper["knots"], atol=1e-9, rtol=0)
            or not np.allclose(
                lower["poles"], np.array(upper["poles"]) * [1, -1], atol=1e-4, rtol=0
            )
        ):
            raise ValueError("上下夹片没有关于装配中面的镜像关系")
    first = [p["poles"][0] for p in curves]
    root = float(np.mean([p[0] for p in first]))
    for c in curves:
        c["poles"] = (np.array(c["poles"]) - [root, 0]).tolist()
    length = float(np.mean([p["poles"][-1][0] for p in curves]))
    return {
        "curves": curves,
        "start_x": root,
        "length": length,
        "width": widths[0],
        "thickness": first[-1][1] - first[-2][1],
        "gap": first[2][1] - first[1][1],
    }
