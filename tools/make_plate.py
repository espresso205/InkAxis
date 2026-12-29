"""Build an original plate and a faulty revision. No drawing code is imported."""

import argparse
from pathlib import Path

from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs


def build(folder, fault):
    body = BRepPrimAPI_MakeBox(100, 60, 12).Shape()
    holes = [(12, 10, 8), (12, 46, 8), (85, 10, 8), (85, 46, 8), (42, 30, 22), (66, 22, 6)]
    if fault:
        holes[3] = (87, 46, 9)
        holes.pop()
    for x, y, d in holes:
        axis = gp_Ax2(gp_Pnt(x, y, -1), gp_Dir(0, 0, 1))
        body = BRepAlgoAPI_Cut(body, BRepPrimAPI_MakeCylinder(axis, d / 2, 14).Shape()).Shape()
    w = STEPControl_Writer()
    if w.Transfer(body, STEPControl_AsIs) != IFSelect_RetDone:
        raise RuntimeError("STEP transfer failed")
    name = "plate-error" if fault else "plate"
    if w.Write(str(folder / (name + ".step"))) != IFSelect_RetDone:
        raise RuntimeError("STEP write failed")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    folder = p.parse_args().folder
    folder.mkdir(parents=True, exist_ok=True)
    for fault in (False, True):
        build(folder, fault)
