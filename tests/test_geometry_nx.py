"""Optional cross-format checks with a verified local NX 7.5 export."""

import json
import os
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from zipfile import ZipFile

from inkaxis.geometry import compare_geometry
from inkaxis.io2d import load_drawing


@unittest.skipUnless(os.environ.get("INKAXIS_R10"), "set INKAXIS_R10 to the R10 zip")
class NXGeometryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with ZipFile(os.environ["INKAXIS_R10"]) as z, tempfile.TemporaryDirectory() as temp:
            nx = json.loads(z.read("verified/part_16/nx-check.json"))
            roles = ("front", "top", "left", "section")
            layout = {
                "projection": "first",
                "scale": 2,
                "views": [
                    {"id": v["id"], "role": role, "box": v["bounds_mm"]}
                    for role, v in zip(roles, nx["views"], strict=True)
                ],
            }
            for ext in ("dxf", "pdf"):
                source = Path(temp) / ("drawing." + ext)
                source.write_bytes(z.read("verified/part_16/" + source.name))
                setattr(cls, ext, load_drawing(source, layout=layout))

    def test_cross_format_agreement_is_geometric_only(self):
        result = compare_geometry(self.dxf, self.pdf)
        json.dumps(result, allow_nan=False)
        self.assertEqual(result["metrics"]["matched_views"], 4)
        self.assertEqual(result["metrics"]["projection"]["score"], 100)
        self.assertEqual(result["metrics"]["shape_score"], 100)
        self.assertEqual({i["severity"] for i in result["issues"]}, {"review"})
        self.assertEqual(sum(i["code"] == "unknown_line_type" for i in result["issues"]), 4)
        circles = [h for m in result["matches"] for h in m["circles"]]
        self.assertEqual(len(circles), 14)
        self.assertTrue(all(max(h["center_error"], h["diameter_error"]) < 0.01 for h in circles))

    def test_one_deliberately_removed_circle_is_localized(self):
        student = deepcopy(self.pdf)
        h = student["views"][1]["circles"].pop(0)
        result = compare_geometry(self.dxf, student)
        defects = [i for i in result["issues"] if i["severity"] == "error"]
        self.assertEqual(len(defects), 1)
        self.assertEqual(defects[0]["code"], "missing_circle")
        self.assertEqual(defects[0]["ref_view"], self.dxf["views"][1]["id"])
        for actual, expected in zip(defects[0]["expected"]["center"], h["center"], strict=True):
            self.assertAlmostEqual(actual, expected, delta=0.01)
        self.assertLess(result["score"], 100)
