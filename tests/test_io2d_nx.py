"""Optional real export tests. Set INKAXIS_R10 to the local, verified R10 archive."""

from __future__ import annotations

import json
import math
import os
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from inkaxis.io2d import load_drawing


@unittest.skipUnless(os.environ.get("INKAXIS_R10"), "set INKAXIS_R10 to the R10 zip")
class R10ExportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.zip = ZipFile(os.environ["INKAXIS_R10"])
        self.addCleanup(self.zip.close)

    def pair(self, folder, layout=None):
        for ext in ("dxf", "pdf"):
            path = self.root / f"drawing.{ext}"
            path.write_bytes(self.zip.read(f"{folder}/drawing.{ext}"))
            data = load_drawing(path, layout=layout)
            json.dumps(data, allow_nan=False)
            self.assertTrue(data["geometry_readable"])
            self.assertFalse(data["dimensions_readable"])
            self.assertTrue(data["source"]["needs_review"])
            yield data

    def test_verified_part_16_four_views(self):
        nx = json.loads(self.zip.read("verified/part_16/nx-check.json"))
        # The title block ratio is 2:1. NX's internal camera scale is unrelated.
        specs = [
            {"id": v["id"], "box": v["bounds_mm"], "role": role}
            for v, role in zip(nx["views"], ("front", "top", "left", "section"), strict=True)
        ]
        dxf, pdf = self.pair("verified/part_16", {"views": specs, "scale": 2})
        self.assertAlmostEqual(pdf["sheet"]["width"], 841, delta=0.02)
        self.assertEqual(dxf["source"]["counts"]["texts"], 0)
        self.assertTrue(any(t.get("invisible") for t in pdf["texts"]))
        self.assertTrue(any(t["text"] == "DP7" for t in pdf["annotation_candidates"]))
        for data in (dxf, pdf):
            self.assertEqual([len(v["circles"]) for v in data["views"]], [3, 11, 0, 0])
            self.assertEqual([len(v["curves"]) for v in data["views"]], [360, 941, 685, 235])
            self.assertEqual(data["source"]["counts"]["fitted_fragments"], 56)
            self.assertGreater(data["source"]["counts"]["unknown_layer"], 0)
            self.assertEqual(
                sorted(round(h["diameter"], 1) for h in data["views"][1]["circles"]),
                [4.0, 6.5, 6.5, 6.8, 8.2, 8.2, 8.2, 8.2, 11, 11, 29],
            )
        for a, b in zip(dxf["views"], pdf["views"], strict=True):
            for c in a["circles"]:
                paired = [
                    h
                    for h in b["circles"]
                    if math.dist(h["center"], c["center"]) <= 0.01
                    and abs(h["diameter"] - c["diameter"]) <= 0.01
                ]
                self.assertEqual(len(paired), 1)

    def test_whole_figure_smoke_check(self):
        # Includes title, symbols and annotation strokes. These counts must not
        # be used as a measured hole-count benchmark.
        folders = sorted(
            name.removesuffix("/drawing.dxf")
            for name in self.zip.namelist()
            if name.startswith("verified/") and name.endswith("/drawing.dxf")
        )
        self.assertGreaterEqual(len(folders), 15)
        for folder in folders:
            with self.subTest(case=folder):
                a, b = self.pair(folder)
                self.assertEqual(a["source"]["counts"]["circles"], b["source"]["counts"]["circles"])
