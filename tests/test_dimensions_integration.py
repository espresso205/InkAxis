"""Small deterministic integrations with the geometry engine and optional native data."""

import json
import os
import unittest
from copy import deepcopy
from pathlib import Path
from zipfile import ZipFile

from inkaxis.dimensions import compare_dimensions
from inkaxis.geometry import compare_geometry


def compare(ref, cad):
    report = compare_dimensions(ref, cad, compare_geometry(ref, cad))
    json.dumps(report, allow_nan=False)
    return report


class RegisteredDimensions(unittest.TestCase):
    def test_actual_rigid_registration(self):
        ref = {
            "views": [
                {
                    "id": "a",
                    "role": "front",
                    "circles": [{"id": "hole", "center": [9, 5], "diameter": 4, "layer": "visible"}],
                    "curves": [
                        {
                            "id": "outline",
                            "points": [[0, 0], [80, 0], [80, 40], [0, 40], [0, 0]],
                            "layer": "visible",
                        }
                    ],
                    "dimensions": [
                        {
                            "id": "l",
                            "kind": "linear",
                            "axis": "x",
                            "points": [[0, 4], [80, 12]],
                            "value": 80,
                        },
                        {"id": "h", "kind": "diameter", "target": "hole", "text": "⌀4", "value": 4},
                    ],
                }
            ]
        }
        cad = deepcopy(ref)
        c = cad["views"][0]
        c["curves"][0]["points"] = [[100 - y, x + 4] for x, y in c["curves"][0]["points"]]
        c["circles"][0].update(center=[95, 13], id="A")
        c["dimensions"][0].update(points=[[88, 84], [96, 4]], axis="y")
        c["dimensions"][1].update(target="A", id="e")
        self.assertEqual(compare(ref, cad)["score"], 100)
        c["dimensions"][1].update(text="Ø8")
        out = compare(ref, cad)
        self.assertEqual(out["score"], 50)
        self.assertEqual(out["issues"][0]["cand_id"], "e")
        self.assertEqual(out["issues"][0]["measured"], 4)

    @unittest.skipUnless(os.environ.get("INKAXIS_R10"), "set INKAXIS_R10 to the R10 zip")
    def test_verified_r10_dia_3_against_synthetic_edit(self):
        with ZipFile(Path(os.environ["INKAXIS_R10"])) as archive:
            nx = json.loads(archive.read("verified/part_16/nx-check.json"))
            graph = json.loads(archive.read("verified/part_16/feature-graph.json"))
        linked = [h for h in graph["reverse"]["holes"] if "DIA_3" in h["annotations"]]
        self.assertEqual(len(linked), 4)
        self.assertTrue(all(h["status"] == "checked" for h in linked))
        d = next(d for d in nx["dimensions"] if d["id"] == "DIA_3")
        circles, targets = [], []
        for i, hole in enumerate(nx["reconstruction"]["displayed"]["holes"]):
            if hole["axis"] not in {"+Z", "-Z"}:
                continue
            for j, (dia, _) in enumerate(hole["stages"]):
                key = f"hole{i}.{j}"
                outer = hole["axis"] == "+Z" and j == 0
                circles.append(
                    {
                        "id": key,
                        "center": hole["start"][:2],
                        "diameter": dia,
                        "layer": "hidden" if outer else "visible",
                    }
                )
                if outer:
                    targets.append(key)
        self.assertEqual(len(circles), 15)
        self.assertEqual(len(targets), 4)
        text = "".join(d["before_text"]) + "⌀" + str(d["actual_mm"]) + "".join(d["after_text"])
        dim = {
            "id": "DIA_3",
            "kind": "diameter",
            "text": text,
            "targets": targets,
            "measured": d["actual_mm"],
        }
        ref = {"views": [{"id": "top", "role": "top", "circles": circles, "dimensions": [dim]}]}
        cad = deepcopy(ref)
        cad["views"][0]["dimensions"] = [
            {"id": "student", "kind": "diameter", "target": targets[-1], "text": "4-Ø14 反面 深7 ⌀8.2 通"}
        ]
        self.assertEqual(compare(ref, cad)["score"], 100)
        cad["views"][0]["dimensions"][0]["text"] = "4-Ø14 反面 深9 ⌀8.2 通"
        out = compare(ref, cad)
        self.assertEqual(out["score"], 83.33)
        self.assertEqual(len(out["issues"]), 1)
        self.assertEqual(out["issues"][0]["field"], "depth")
        self.assertEqual(out["issues"][0]["expected"], 7)

    def test_round_trip_dxf_override(self):
        import tempfile

        import ezdxf

        from inkaxis.io2d import load_drawing

        def write(directory, value):
            doc = ezdxf.new("R2010", setup=True, units=4)
            model = doc.modelspace()
            model.add_line((0, 0), (40, 0))
            model.add_circle((10, 8), 3)
            model.add_linear_dim((0, 15), (0, 0), (40, 0), text=str(value)).render()
            path = Path(directory) / f"linear{value}.dxf"
            doc.saveas(path)
            return load_drawing(path, layout={"views": [{"id": "front", "role": "front"}], "scale": 1})

        with tempfile.TemporaryDirectory() as tmp:
            ref = write(tmp, 40)
            cad = write(tmp, 38)
            out = compare(ref, cad)
        self.assertEqual(out["score"], 0)
        self.assertEqual(out["issues"][0]["code"], "dimension_measurement_mismatch")
        self.assertEqual(out["issues"][0]["expected"], 40)
        self.assertEqual(out["issues"][0]["actual"], 38)
        self.assertEqual(out["issues"][0]["measured"], 40)
