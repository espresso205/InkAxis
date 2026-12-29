"""Synthetic pen inputs with known centreline positions and no reference shapes at import."""

from __future__ import annotations

import importlib.util
import json
import math
import unittest

import numpy as np

from inkaxis.geometry import compare_geometry

if importlib.util.find_spec("cv2"):
    import cv2

    from inkaxis.sketch import vectorize

BLACK = (20, 20, 20)


def blank():
    return np.full((400, 600, 3), 248, np.uint8)


def plate():
    image = blank()
    cv2.rectangle(image, (90, 90), (510, 330), BLACK, 3)
    return image


def single(image, **kwargs):
    data = vectorize(image, **kwargs)
    json.dumps(data, allow_nan=False)
    return data["views"][0]


@unittest.skipUnless(importlib.util.find_spec("cv2"), "requires studio (OpenCV)")
class SketchTests(unittest.TestCase):
    def test_calibrated_multi_view_and_offset(self):
        image = blank()
        cv2.circle(image, (145, 100), 40, BLACK, 3)
        cv2.rectangle(image, (310, 140), (510, 250), BLACK, 3)
        specs = {
            "px_per_mm": 5,
            "projection": "first",
            "views": [
                {"id": "a", "role": "front", "pixel_box": [45, 30, 240, 230]},
                {"id": "b", "role": "left", "pixel_box": [300, 120, 560, 260]},
            ],
        }
        before = image.copy()
        result = vectorize(image, layout=specs)
        self.assertEqual(result, vectorize(image, layout=specs))
        self.assertTrue(np.array_equal(image, before))
        self.assertTrue(result["geometry_readable"])
        self.assertEqual(result["projection"], "first")
        a, b = result["views"]
        self.assertEqual(a["box"], [9, 34, 48, 74])
        self.assertEqual(a["pixel_box"], [45, 30, 240, 230])
        self.assertEqual(len(a["curves"]), 0)
        self.assertEqual(len(a["circles"]), 1)
        self.assertEqual(len(b["curves"]), 4)
        circle = a["circles"][0]
        self.assertLess(math.dist(circle["center"], [20, 26]), 0.1)
        self.assertAlmostEqual(circle["diameter"], 16, delta=0.2)
        self.assertLess(math.dist(circle["pixel_center"], [145, 100]), 0.5)
        self.assertEqual(b["circles"], [])
        self.assertEqual(b["id"], "b")
        json.dumps(result, allow_nan=False)

    def test_scale_unknown_explicit(self):
        data = vectorize(plate())
        self.assertFalse(data["source"]["calibrated"])
        self.assertEqual(data["source"]["kind"], "scan")
        self.assertFalse(data["dimensions_readable"])
        self.assertTrue(data["warnings"])
        lengths = sorted(math.dist(*c["points"]) for c in data["views"][0]["curves"])
        self.assertAlmostEqual(lengths[0], 240, delta=1)
        self.assertAlmostEqual(lengths[-1], 420, delta=1)

    def test_no_measurement_taken_from_label(self):
        image = plate()
        cv2.circle(image, (210, 210), 40, BLACK, 3)
        cv2.line(image, (238, 182), (265, 155), BLACK, 2)
        cv2.line(image, (265, 155), (331, 155), BLACK, 2)
        cv2.putText(image, "23", (270, 149), cv2.FONT_HERSHEY_SIMPLEX, 1.2, BLACK, 2)
        texts = [{"text": "Ø23", "confidence": 0.91, "box": [267, 117, 332, 153]}]
        v = single(image, texts=texts, layout={"px_per_mm": 4})
        self.assertEqual(len(v["curves"]), 4)
        self.assertEqual(len(v["circles"]), 1)
        self.assertAlmostEqual(v["circles"][0]["diameter"], 20, delta=0.15)
        self.assertEqual(v["dimensions"], [])

    def test_dimension_line_arrows_and_extensions(self):
        image = plate()
        for x in [90, 510]:
            cv2.line(image, (x, 22), (x, 80), BLACK, 1)
        cv2.arrowedLine(image, (300, 50), (90, 50), BLACK, 1, tipLength=0.05)
        cv2.arrowedLine(image, (300, 50), (510, 50), BLACK, 1, tipLength=0.05)
        cv2.putText(image, "42", (270, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.8, BLACK, 2)
        v = single(image, texts=[{"text": "42", "box": [265, 15, 314, 42], "confidence": 0.7}])
        self.assertEqual(len(v["curves"]), 4)
        self.assertFalse(v["circles"])
        self.assertTrue(all(y <= 311 for s in v["curves"] for x, y in s["points"]))

    def test_text_bbox_touching_part_does_not_break_edge(self):
        image = plate()
        cv2.putText(image, "8", (478, 220), cv2.FONT_HERSHEY_SIMPLEX, 1.0, BLACK, 2)
        v = single(image, texts=[{"text": "8", "box": [475, 192, 511, 226], "confidence": 0.98}])
        self.assertFalse(v["circles"])
        self.assertEqual(len(v["curves"]), 4)

    def test_dimension_extension_touches_both_corners(self):
        image = plate()
        for x in (90, 510):
            cv2.line(image, (x, 90), (x, 20), BLACK, 1)
        cv2.line(image, (90, 40), (510, 40), BLACK, 1)
        v = single(image, texts=[{"text": "42", "box": [265, 10, 315, 36], "confidence": 0.95}])
        self.assertEqual(len(v["curves"]), 4)
        self.assertTrue(all(y >= 89 for s in v["curves"] for x, y in s["pixel_points"]))

    def test_text_bbox_overlapping_arc_preserves_circle(self):
        image = plate()
        cv2.circle(image, (210, 190), 50, BLACK, 3)
        cv2.putText(image, "23", (270, 246), cv2.FONT_HERSHEY_SIMPLEX, 1.2, BLACK, 2)
        v = single(image, texts=[{"text": "23", "box": [249, 205, 330, 253], "confidence": 0.94}])
        self.assertEqual(len(v["circles"]), 1)
        self.assertAlmostEqual(v["circles"][0]["diameter"], 100, delta=1)

    def test_concentric_holes_and_hidden_line(self):
        image = plate()
        for radius in [24, 39]:
            cv2.circle(image, (200, 180), radius, BLACK, 3)
        for i in range(7):
            cv2.line(image, (150 + i * 36, 272), (170 + i * 36, 272), BLACK, 2)
        v = single(image)
        self.assertEqual(len(v["circles"]), 2)
        self.assertEqual(len(v["curves"]), 5)
        diameters = sorted(c["diameter"] for c in v["circles"])
        self.assertAlmostEqual(diameters[0], 48, delta=1)
        self.assertAlmostEqual(diameters[1], 78, delta=1)
        self.assertEqual(sum(c["layer"] == "hidden" for c in v["curves"]), 1)

    def test_hole_with_crossing_axes(self):
        image = plate()
        cv2.circle(image, (280, 190), 50, BLACK, 3)
        cv2.line(image, (210, 190), (350, 190), BLACK, 1)
        cv2.line(image, (280, 120), (280, 260), BLACK, 1)
        v = single(image)
        self.assertEqual(len(v["circles"]), 1)
        self.assertEqual(len(v["curves"]), 6)
        self.assertEqual(sum(c["layer"] == "center" for c in v["curves"]), 2)

    def test_divider_not_counted_twice(self):
        image = plate()
        cv2.line(image, (290, 90), (290, 330), BLACK, 3)
        v = single(image)
        self.assertEqual(len(v["curves"]), 5)
        self.assertEqual(len({c["id"] for c in v["curves"]}), 5)

    def test_ellipse_and_arc_are_not_full_circles(self):
        image = blank()
        cv2.ellipse(image, (300, 180), (85, 40), 0, 0, 360, BLACK, 3)
        cv2.ellipse(image, (490, 200), (50, 50), 0, 0, 280, BLACK, 3)
        v = single(image)
        self.assertFalse(v["circles"])
        self.assertTrue(v["curves"])

    def test_open_segments_stay_open(self):
        image = blank()
        cv2.polylines(image, [np.int32([(100, 80), (310, 80), (310, 280), (180, 280)])], False, BLACK, 2)
        v = single(image)
        self.assertEqual(len(v["curves"]), 3)
        self.assertFalse(v["circles"])

    def test_moved_hole_and_changed_diameter(self):
        one, two = plate(), plate()
        for p in (one, two):
            cv2.circle(p, (180, 160), 25, BLACK, 3)
        cv2.circle(one, (410, 250), 40, BLACK, 3)
        cv2.circle(two, (430, 250), 50, BLACK, 3)
        ref = vectorize(one, layout={"px_per_mm": 5})
        cand = vectorize(two, layout={"px_per_mm": 5})
        result = compare_geometry(ref, cand, tolerance=0.6)
        codes = {i["code"] for i in result["issues"]}
        self.assertTrue({"circle_center_error", "circle_diameter_error"}.issubset(codes))

    def test_empty_and_noise_handled(self):
        for image in (
            blank(),
            np.random.default_rng(42).integers(0, 256, (300, 400, 3), dtype=np.uint8),
        ):
            data = vectorize(image, layout={"px_per_mm": 10})
            self.assertFalse(data["geometry_readable"])
            self.assertEqual(data["source"]["confidence"], 0)
            self.assertTrue(data["warnings"])

    def test_invalid_dimensions_and_bounds(self):
        for layout in (
            {"px_per_mm": 0},
            {"px_per_mm": math.inf},
            {"views": []},
            {"views": [{"pixel_box": [-1, 2, 3, 4]}]},
            {"views": [{"id": "x"}, {"id": "x"}]},
            {"views": [{"id": "a"}, {"id": "b"}]},
            {"views": [{"role": "other"}]},
        ):
            with self.subTest(layout=layout), self.assertRaises(ValueError):
                vectorize(blank(), layout=layout)
        with self.assertRaises(ValueError):
            vectorize(np.zeros((240, 240), dtype=np.uint8))


if __name__ == "__main__":
    unittest.main()
