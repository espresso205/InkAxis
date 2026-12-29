"""Self-contained input tests. No NX install, workstation files or network required."""

from __future__ import annotations

import json
import math
import tempfile
import unittest
from pathlib import Path

import ezdxf
import pymupdf

from inkaxis.io2d import load_drawing

FULL = {"views": [{"id": "front", "role": "front"}], "scale": 1}
MM = 25.4 / 72


class Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name) / "试题 甲"

    def read(self, doc, layout=FULL):
        if isinstance(doc, pymupdf.Document):
            path = self.base.with_suffix(".pdf")
            doc.save(path)
            doc.close()
        elif isinstance(doc, dict):
            path = self.base.with_suffix(".JSON")
            path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8-sig")
        else:
            path = self.base.with_suffix(".dxf")
            doc.saveas(path)
        return load_drawing(path, layout=layout)


class JsonTests(Files):
    def test_normalized_coordinates_survive(self):
        data = {
            "id": "a",
            "units": "mm",
            "warnings": [],
            "views": [
                {
                    "id": "f",
                    "scale": 0.5,
                    "dimensions": [],
                    "curves": [{"id": "s", "points": [[0, 0], [40, 0]], "layer": "hidden"}],
                }
            ],
        }
        self.assertEqual(self.read(data, None), data)

    def test_missing_evidence(self):
        data = self.read({"views": [{"id": "v"}]}, None)
        self.assertFalse(data["dimensions_readable"])
        self.assertTrue(data["warnings"])

    def test_invalid_values_and_duplicates(self):
        for view in (
            {"id": "v", "curves": [{"id": "a", "points": [[1, 2], [math.inf, 3]]}]},
            {"id": "v", "circles": [{"id": "b", "center": [0, 0], "diameter": -1}]},
            {"id": "v", "dimensions": [{"id": "d", "value": math.nan}]},
            {"id": "v", "dimensions": [{"id": "d"}, {"id": "d"}]},
            {"id": "v", "box": [2, 1, 0, 3]},
            {"id": "v", "scale": False},
        ):
            with self.subTest(view=view), self.assertRaises(ValueError):
                self.read({"views": [view]}, None)
        with self.assertRaises(ValueError):
            self.read({"views": [{"id": "f"}, {"id": "f"}]}, None)
        with self.assertRaises(ValueError):
            self.read({"views": [{"id": "v"}], "units": "inch"}, None)

    def test_reject_second_scale_and_unhandled_format(self):
        with self.assertRaises(ValueError):
            self.read({"views": [{"id": "v"}]})
        with self.assertRaises(ValueError):
            load_drawing(self.base.with_suffix(".png"))


class DxfTests(Files):
    def setUp(self):
        super().setUp()
        self.doc = ezdxf.new(units=4)
        self.m = self.doc.modelspace()

    def test_multiple_views_local_origin_and_scale(self):
        self.m.add_circle((40, 30), 10)
        self.m.add_line((100, 80), (115, 76))
        self.m.add_line((80, 75), (105, 80))
        self.m.add_circle((150, 160), 5)
        layout = {
            "sheet": {"scale": 2},
            "projection": "first",
            "views": [
                {"id": "a", "role": "top", "box": [10, 10, 60, 70]},
                {"id": "b", "role": "front", "scale": 0.5, "bounds_mm": [90, 70, 120, 100]},
            ],
        }
        data = self.read(self.doc, layout)
        a, b = data["views"]
        self.assertEqual(a["circles"][0]["center"], [15, 10])
        self.assertEqual(a["circles"][0]["diameter"], 10)
        self.assertEqual(b["curves"][0]["points"], [[20, 20], [50, 12]])
        self.assertEqual(len(b["curves"]), 1)
        self.assertEqual(data["projection"], "first")
        self.assertEqual(data["source"]["counts"]["outside"], 1)
        self.assertEqual(data["source"]["counts"]["partial"], 1)

    def test_overlapping_views_do_not_duplicate_geometry(self):
        self.m.add_circle((5, 5), 1)
        data = self.read(
            self.doc,
            {"views": [{"id": "a", "box": [0, 0, 9, 9]}, {"id": "b", "box": [1, 1, 12, 12]}]},
        )
        self.assertFalse(data["geometry_readable"])
        self.assertEqual(data["source"]["counts"]["ambiguous"], 1)

    def test_crossing_with_both_endpoints_outside(self):
        self.m.add_line((0, 0), (100, 100))
        self.m.add_line((0, 50), (100, 60))
        data = self.read(self.doc, {"views": [{"box": [10, 10, 20, 20]}], "scale": 1})
        self.assertEqual(data["source"]["counts"]["partial"], 1)
        self.assertEqual(data["source"]["counts"]["outside"], 1)
        self.assertFalse(data["geometry_readable"])

    def test_unreadable_scale_and_unit(self):
        self.doc.units = 0
        self.m.add_linear_dim((0, 8), (0, 0), (5, 0)).render()
        self.m.add_circle((10, 12), 2)
        data = self.read(self.doc, None)
        self.assertFalse(data["dimensions_readable"])
        self.assertNotIn("measured", data["views"][0]["dimensions"][0])
        self.assertNotIn("scale", data["views"][0])
        self.assertTrue(any("比例" in w for w in data["warnings"]))
        converted = self.read(self.doc, {"units": "in", "scale": 1})
        self.assertAlmostEqual(converted["views"][0]["circles"][0]["diameter"], 101.6)

    def test_nested_blocks_rotation_mirroring_and_bylayer(self):
        self.doc.linetypes.add("HIDDEN", pattern=[0.4, 0.2, -0.2])
        self.doc.layers.add("behind", linetype="HIDDEN", lineweight=25)
        block = self.doc.blocks.new("bolt")
        block.add_circle((2, 0), 1, dxfattribs={"linetype": "BYBLOCK"})
        middle = self.doc.blocks.new("carrier")
        middle.add_blockref("bolt", (0, 1))
        for x in [18, 32]:
            self.m.add_blockref("carrier", (x, 5), dxfattribs={"layer": "behind", "rotation": 90})
        self.m.add_blockref("bolt", (-20, 1), dxfattribs={"xscale": -1})
        circles = self.read(self.doc)["views"][0]["circles"]
        self.assertEqual(len(circles), 3)
        self.assertEqual(len({c["id"] for c in circles}), 3)
        self.assertAlmostEqual(circles[0]["center"][0], 17)
        self.assertAlmostEqual(circles[0]["center"][1], 7)
        self.assertEqual(circles[0]["layer"], "hidden")
        self.assertAlmostEqual(circles[2]["center"][0], -22)

    def test_arc_spline_closed_polyline_and_concentric_circles(self):
        self.m.add_circle((0, 0), 5)
        self.m.add_circle((0, 0), 3)
        self.m.add_arc((30, 40), 7, 0, 180)
        self.m.add_spline(fit_points=[(0, 0), (1, 2), (3, 0)])
        self.m.add_lwpolyline([(0, 0), (0, 4), (5, 2)], close=True)
        v = self.read(self.doc)["views"][0]
        self.assertEqual(len(v["circles"]), 2)
        self.assertEqual(len(v["curves"]), 3)
        arc, spline, poly = [c["points"] for c in v["curves"]]
        self.assertGreater(len(arc), 10)
        self.assertAlmostEqual(arc[0][0], 37)
        self.assertAlmostEqual(arc[-1][0], 23)
        self.assertGreater(len(spline), 4)
        self.assertEqual(poly[0], poly[-1])

    def test_unsorted_arc_quadrants_and_nearby_partial_arc(self):
        for start in (0, 180, 270, 90):
            self.m.add_arc((7, 5), 3, start, start + 90)
        self.m.add_arc((15, 12), 4, 0, 340)
        v = self.read(self.doc)["views"][0]
        self.assertEqual(len(v["circles"]), 1)
        self.assertEqual(len(v["curves"]), 1)
        c = v["circles"][0]
        self.assertEqual(len(c["source_ids"]), 4)
        self.assertAlmostEqual(c["diameter"], 6, delta=0.006)
        self.assertTrue(c["inferred"])

    def test_layer_map_filter_and_nonprinting(self):
        self.doc.layers.add("ROUGH", lineweight=50)
        self.doc.layers.add("aux", lineweight=25)
        self.doc.layers.add("frozen").freeze()
        for name in ("ROUGH", "aux", "frozen"):
            self.m.add_line((2, 2), (3, 3), dxfattribs={"layer": name})
        x = self.read(self.doc, {**FULL, "layer_map": {"rough": "center"}, "min_width_mm": 0.45})
        curves = x["views"][0]["curves"]
        self.assertEqual(len(curves), 1)
        self.assertEqual(curves[0]["layer"], "center")
        self.assertEqual(curves[0]["width_mm"], 0.5)
        self.assertEqual(x["source"]["counts"]["filtered"], 1)
        self.assertEqual(x["source"]["counts"]["nonprinting"], 1)

    def test_hatching_is_deterministic(self):
        hatch = self.m.add_hatch()
        hatch.paths.add_polyline_path([(0, 0), (30, 0), (30, 30), (0, 30)], is_closed=True)
        hatch.set_pattern_fill("ANSI31", scale=1)
        data = self.read(self.doc)
        curves = data["views"][0]["curves"]
        self.assertGreater(len(curves), 3)
        self.assertTrue(all(c["layer"] == "hatch" for c in curves))
        self.assertEqual(load_drawing(self.base.with_suffix(".dxf"), layout=FULL), data)

    def test_dimension_override_and_target_not_text(self):
        self.m.add_line((0, 0), (40, 0))
        self.m.add_linear_dim((0, 15), (0, 0), (40, 0), text="19.1").render()
        self.m.add_circle((30, 30), 5)
        self.m.add_circle((30, 30), 9)
        self.m.add_diameter_dim((30, 30), radius=5, angle=45, text="2x %%c5").render()
        self.m.add_radius_dim((30, 30), radius=9, angle=45, text="R4.5").render()
        data = self.read(self.doc, {**FULL, "scale": 2})
        self.assertTrue(data["dimensions_readable"])
        view = data["views"][0]
        self.assertEqual(len(view["curves"]), 1)
        linear, diameter, radius = view["dimensions"]
        self.assertEqual(linear["value"], 19.1)
        self.assertEqual(linear["measured"], 20)
        self.assertEqual(linear["points"], [[0, 0], [20, 0]])
        self.assertEqual(linear["axis"], "x")
        self.assertNotEqual(linear["anchor"], linear["text_position"])
        self.assertEqual(diameter["quantity"], 2)
        self.assertEqual(diameter["value"], 5)
        self.assertAlmostEqual(diameter["measured"], 5)
        self.assertEqual(diameter["target"], view["circles"][0]["id"])
        self.assertEqual(radius["target"], view["circles"][1]["id"])
        self.assertAlmostEqual(radius["measured"], 4.5)

    def test_text_never_forges_dimension_anchor(self):
        self.m.add_text("2x %%c7,5").set_placement((5, 3))
        self.m.add_mtext("DP7", dxfattribs={"insert": (5, 10)})
        self.m.add_text("Part 27").set_placement((6, 4))
        data = self.read(self.doc)
        self.assertFalse(data["dimensions_readable"])
        self.assertEqual(data["views"][0]["dimensions"], [])
        self.assertEqual(len(data["texts"]), 3)
        a, b = data["annotation_candidates"]
        self.assertEqual(a["value"], 7.5)
        self.assertEqual(a["quantity"], 2)
        self.assertEqual(b["kind"], "depth")
        self.assertNotIn("anchor", b)
        self.assertTrue(b["uncertain"])

    def test_angle_scale_and_ambiguous_sector(self):
        self.m.add_angular_dim_3p((8, 3), (3, 1), (8, 1), (3, 9)).render()
        self.m.add_angular_dim_2l((8, 3), ((3, 1), (8, 1)), ((3, 1), (3, 9))).render()
        data = self.read(self.doc, {**FULL, "scale": 2})
        three, two = data["views"][0]["dimensions"]
        self.assertEqual(three["value"], 90)
        self.assertEqual(three["measured"], 90)
        self.assertEqual(three["anchor"], [1.5, 0.5])
        self.assertTrue(two["uncertain"])

    def test_bad_page_scale_boxes(self):
        for layout in (
            {"scale": 0},
            {"views": [{"page": 2}]},
            {"views": [{}, {}]},
            {"views": [{"box": [1, 2, 3]}]},
            {"layer_map": {"x": "bogus"}},
            {"dxf_layout": "missing"},
            {"units": "bogus"},
        ):
            with self.subTest(layout=layout), self.assertRaises(ValueError):
                self.read(self.doc, layout)


class PdfTests(Files):
    def setUp(self):
        super().setUp()
        self.doc = pymupdf.open()
        self.page = self.doc.new_page(width=360, height=240)

    def test_full_circle_ellipse_rect_text_and_strokes(self):
        p = self.page
        p.draw_circle((60, 90), 20, width=1.5)
        p.draw_oval((110, 70, 130, 110))
        p.draw_rect((10, 10, 220, 200))
        p.draw_line((10, 120), (200, 120), dashes="[4 2] 0")
        p.draw_line((60, 10), (60, 200), dashes="[8 2 1 2] 0")
        p.insert_text((40, 170), "R10")
        data = self.read(self.doc, {**FULL, "scale": 2})
        self.assertFalse(data["dimensions_readable"])
        self.assertEqual(data["annotation_candidates"][0]["value"], 10)
        view = data["views"][0]
        self.assertEqual(len(view["circles"]), 1)
        c = view["circles"][0]
        self.assertAlmostEqual(c["diameter"], 20 * MM, delta=0.005)
        self.assertAlmostEqual(c["center"][0], 30 * MM, places=4)
        self.assertAlmostEqual(c["center"][1], 75 * MM, places=4)
        self.assertEqual(c["layer"], "visible")
        self.assertEqual(len(view["curves"]), 7)
        self.assertEqual([e["layer"] for e in view["curves"][-2:]], ["hidden", "center"])

    def test_rotated_pages_different_boxes(self):
        self.page.draw_line((20, 50), (70, 50))
        self.page.set_rotation(90)
        self.doc.new_page(width=180, height=280).draw_circle((20, 260), 10)
        layout = {
            "views": [{"id": "a", "page": 1}, {"id": "b", "page": 2, "box": [0, 0, 15, 15]}],
            "scale": 1,
        }
        data = self.read(self.doc, layout)
        a, b = data["views"]
        self.assertAlmostEqual(data["sheet"]["width"], 240 * MM)
        self.assertAlmostEqual(a["curves"][0]["points"][0][0], 190 * MM)
        self.assertAlmostEqual(a["curves"][0]["points"][0][1], 340 * MM)
        self.assertAlmostEqual(b["circles"][0]["center"][1], 20 * MM, delta=0.001)
        self.assertEqual(len(data["source"]["pages"]), 2)

    def test_image_only_page(self):
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 16, 16))
        pix.clear_with(200)
        self.page.insert_image(self.page.rect, pixmap=pix)
        data = self.read(self.doc)
        self.assertFalse(data["geometry_readable"])
        self.assertFalse(data["dimensions_readable"])
        self.assertTrue(data["source"]["needs_review"])
        self.assertTrue(any("位图" in w for w in data["warnings"]))

    def test_unknown_thin_line_and_filtered_width(self):
        self.page.draw_line((10, 10), (40, 10), width=0.5)
        self.page.draw_line((10, 20), (40, 20), width=2)
        data = self.read(self.doc)
        self.assertEqual(data["views"][0]["curves"][0]["layer"], "unknown")
        path = self.base.with_suffix(".pdf")
        x = load_drawing(path, layout={**FULL, "min_width_mm": 0.4})
        self.assertEqual(len(x["views"][0]["curves"]), 1)
        self.assertTrue(x["source"]["needs_review"])


if __name__ == "__main__":
    unittest.main()
