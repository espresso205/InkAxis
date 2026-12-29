"""Mechanical drawing fixtures with known transformations and independently labelled defects."""

import json
import math
import unittest
from copy import deepcopy

from inkaxis.geometry import compare_geometry


def line(key, pts, layer="visible"):
    return {"id": key, "points": pts, "layer": layer}


def hole(key, x, y, d, layer="visible"):
    return {"id": key, "center": [x, y], "diameter": d, "layer": layer}


def view(key="v", role="front"):
    return {
        "id": key,
        "role": role,
        "curves": [
            line("outline", [[0, 0], [80, 0], [80, 40], [0, 40], [0, 0]]),
            line("wall", [[20, 40], [20, 34]], "hidden"),
            line("axis", [[30, -3], [30, 43]], "center"),
        ],
        "circles": [
            hole("pilot", 20, 11, 8.2),
            hole("bore", 20, 11, 14, "hidden"),
            hole("through", 60, 28, 5),
        ],
    }


def moved(v, angle=0, dx=0, dy=0, scale=1, mirror=False):
    v = deepcopy(v)
    a, b = math.cos(math.radians(angle)), math.sin(math.radians(angle))

    def point(p):
        x, y = p
        if mirror:
            x = -x
        return [scale * (a * x - b * y) + dx, scale * (b * x + a * y) + dy]

    for l in v["curves"]:
        l["points"] = list(map(point, l["points"]))
    for h in v["circles"]:
        h.update(center=point(h["center"]), diameter=h["diameter"] * scale)
    return v


def compare(r, c, **kwargs):
    def drawing(v):
        return {"units": "mm", "views": v if isinstance(v, list) else [v]}

    result = compare_geometry(drawing(r), drawing(c), **kwargs)
    json.dumps(result, ensure_ascii=False, allow_nan=False)
    return result


def codes(r):
    return [i["code"] for i in r["issues"]]


class GeometryTest(unittest.TestCase):
    def test_rigid_inverse_recovered_even_with_reversed_vertices_and_permuted_holes(self):
        v = view()
        c = moved(view("work"), 90, 1200, -24)
        c["curves"][0]["points"].reverse()
        c["circles"].reverse()
        before = deepcopy(c)
        r = compare(v, c)
        self.assertEqual(c, before)
        self.assertEqual(r["score"], 100)
        self.assertEqual(codes(r), [])
        m = r["matches"][0]
        self.assertEqual(m["matrix"], [[0, 1, 24], [-1, 0, 1200]])
        self.assertEqual(
            {(p["ref"], p["cand"]) for p in m["circles"]},
            {("pilot", "pilot"), ("bore", "bore"), ("through", "through")},
        )

    def test_15_degree_grid(self):
        c = moved(view(), 15, 520, -202)
        self.assertLess(compare(view(), c)["score"], 90)
        m = compare(view(), c, angle_step=15)["matches"][0]
        self.assertEqual(m["score"], 100)
        self.assertEqual(m["rotation_deg"], 345)

    def test_rotation_around_an_arbitrary_origin_is_not_scaling(self):
        c = moved(view(), 90, 25, 17, scale=1.15)
        r = compare(view(), c)
        self.assertLess(r["score"], 90)
        (a, b, _), (c, d, _) = r["matches"][0]["matrix"]
        self.assertAlmostEqual(a * d - b * c, 1)

    def test_mirror_cannot_hide_in_symmetric_outline(self):
        c = moved(view(), 0, 80, 0, mirror=True)
        r = compare(view(), c)
        self.assertIn("mirrored_view", codes(r))
        self.assertLess(r["score"], 100)
        self.assertFalse(r["matches"][0]["mirrored"])
        r = compare(view(), c, allow_mirror=True)
        self.assertTrue(r["matches"][0]["mirrored"])
        self.assertEqual(r["score"], 100)
        self.assertNotIn("mirrored_view", codes(r))

    def test_axis_symmetric_ties_prefer_direct_transform(self):
        v = view()
        v["curves"] = v["curves"][:1]
        v["circles"] = [hole("one", 40, 20, 10)]
        r = compare(v, moved(v, 0, 80, 0, mirror=True), allow_mirror=True)
        self.assertFalse(r["matches"][0]["mirrored"])
        self.assertEqual(r["matches"][0]["rotation_deg"], 0)
        self.assertEqual(r["score"], 100)

    def test_missing_and_extra_views_are_not_erased(self):
        a, b, c = view("a"), view("b", "top"), view("c", "left")
        self.assertIn("missing_view", codes(compare([a, b], a)))
        self.assertIn("extra_view", codes(compare(a, [b, a])))
        r = compare([a, b], [c, a])
        self.assertLess(r["score"], 100)
        self.assertEqual(
            {(m["ref"], m["cand"]) for m in r["matches"]}, {("a", "a"), ("b", None), (None, "c")}
        )

    def test_assignment_is_global_and_role_agnostic_if_unknown(self):
        a, b = view("a", "unknown"), view("b", "unknown")
        b["circles"] = [hole("o", 45, 30, 2)]
        c, d = moved(b, 90, 10, 20), moved(a, 180)
        c["id"], d["id"] = "c", "d"
        r = compare([a, b], [c, d])
        self.assertEqual(r["score"], 100)
        self.assertEqual([(p["ref"], p["cand"]) for p in r["matches"]], [("a", "d"), ("b", "c")])

    def test_concentric_and_unrelated_holes(self):
        c = view()
        c["circles"].pop(0)
        c["circles"].append(hole("stray", 65, 9, 8.2))
        r = compare(view(), c)
        bad = {(i["code"], i.get("ref_id"), i.get("cand_id")) for i in r["issues"]}
        self.assertEqual(bad, {("missing_circle", "pilot", None), ("extra_circle", None, "stray")})
        self.assertLess(r["score"], 94)
        self.assertEqual(r["matches"][0]["circles"][1]["cand"], "bore")

    def test_one_circle_cannot_explain_two(self):
        c = view()
        c["circles"].append(hole("dup", 60, 28, 5))
        r = compare(view(), c)
        self.assertEqual(codes(r), ["extra_circle"])
        self.assertLess(r["score"], 100)

    def test_independent_center_and_diameter_measurements(self):
        c = view()
        c["circles"][0].update(center=[21, 11], diameter=9.2)
        r = compare(view(), c)
        m = r["matches"][0]["circles"][0]
        self.assertAlmostEqual(m["center_error"], 1)
        self.assertAlmostEqual(m["diameter_error"], 1)
        self.assertCountEqual(codes(r), ["circle_center_error", "circle_diameter_error"])
        self.assertLess(r["score"], 100)
        self.assertEqual(compare(view(), c, tolerance=1)["score"], 100)

    def test_one_wrong_layer_is_one_error(self):
        c = view()
        c["curves"][1]["layer"] = "visible"
        r = compare(view(), c)
        self.assertEqual(codes(r), ["wrong_line_type"])
        self.assertEqual((r["issues"][0]["ref_id"], r["issues"][0]["cand_id"]), ("wall", "wall"))
        self.assertEqual(r["matches"][0]["layers"]["hidden"]["recall"], 0)
        c = view()
        c["circles"][1]["layer"] = "visible"
        self.assertEqual(codes(compare(view(), c)), ["wrong_line_type"])

    def test_split_wrong_layer_produces_one_issue(self):
        c = view()
        c["curves"][1:2] = [line("a", [[20, 40], [20, 37]]), line("b", [[20, 37], [20, 34]])]
        result = compare(view(), c)
        self.assertEqual(codes(result), ["wrong_line_type"])
        self.assertCountEqual(result["issues"][0]["cand_ids"], ["a", "b"])

    def test_extra_line_over_correct_line_does_not_replace_it(self):
        c = view()
        c["curves"].append(line("extra", [[20, 40], [20, 34]]))
        result = compare(view(), c)
        self.assertEqual(codes(result), ["extra_line"])

    def test_geometrically_identical_views_mark_association_uncertain(self):
        a, b = view("a", "unknown"), view("b", "unknown")
        r = compare([a, b], [b, a])
        self.assertIn("ambiguous_view_match", codes(r))
        self.assertTrue(all(m["ambiguous"] for m in r["matches"]))

    def test_no_reliable_alignment_keeps_diagnostics_only(self):
        a, b = view("a"), view("b")
        a["circles"] = []
        b["curves"] = []
        r = compare(a, b)
        self.assertIn("alignment_uncertain", codes(r))
        self.assertIsNone(r["score"])
        self.assertTrue(r["matches"][0]["ambiguous"])

    def test_lost_small_hidden_wall_is_not_swamped_by_outline(self):
        c = view()
        c["curves"].pop(1)
        r = compare(view(), c)
        self.assertLess(r["score"], 96)
        self.assertEqual(codes(r), ["missing_line"])
        self.assertEqual(r["issues"][0]["ref_id"], "wall")
        self.assertEqual(codes(compare(c, view())), ["extra_line"])

    def test_outlier_does_not_move_all_geometry(self):
        c = moved(view(), 90, 101, 202)
        c["curves"].append(line("extra", [[400, 0], [400, 250]]))
        r = compare(view(), c)
        self.assertEqual(codes(r), ["extra_line"])
        self.assertEqual(r["issues"][0]["cand_id"], "extra")

    def test_wall_extension_is_localised(self):
        c = view()
        c["curves"][1]["points"][1][1] = 30
        r = compare(view(), c)
        self.assertEqual(codes(r), ["long_line"])
        self.assertEqual(r["issues"][0]["cand_id"], "wall")
        self.assertLess(r["issues"][0]["span"][0][1], 34.01)
        self.assertAlmostEqual(r["issues"][0]["span"][1][1], 30, delta=0.25)
        self.assertEqual(codes(compare(c, view())), ["short_line"])

    def test_collinear_subdivision_does_not_penalise(self):
        c = view()
        c["curves"][0:1] = [
            line(str(i), [a, b])
            for i, (a, b) in enumerate(zip(c["curves"][0]["points"], c["curves"][0]["points"][1:]))
        ]
        self.assertEqual(compare(view(), c)["score"], 100)

    def test_unknown_linework_goes_to_review(self):
        c = view()
        del c["curves"][1]["layer"]
        r = compare(view(), c)
        self.assertTrue(any(i["severity"] == "review" for i in r["issues"]))
        self.assertNotIn("wrong_line_type", codes(r))
        self.assertNotIn("missing_line", codes(r))

    def test_empty_drawings_do_not_receive_credit(self):
        for ref, cand in (([], []), (view(), []), ([], view()), ({"id": "v"}, view())):
            r = compare(ref, cand)
            self.assertIsNone(r["score"])
            self.assertTrue(any(i["severity"] == "review" for i in r["issues"]))

    def test_invalid_options(self):
        for opts in [
            {"tolerance": 0},
            {"angle_step": 0},
            {"tolerance": float("nan")},
            {"angle_step": float("inf")},
        ]:
            with self.assertRaises(ValueError):
                compare(view(), view(), **opts)

    def test_uncalibrated_import_does_not_generate_a_grade(self):
        source = {"views": [view()], "source": {"format": "dxf", "needs_review": True}}
        r = compare_geometry({"views": [view()]}, source)
        self.assertIsNone(r["score"])
        self.assertIn("scale_unknown", codes(r))
        self.assertEqual(r["matches"], [])
        source["geometry_readable"] = False
        self.assertIn("geometry_unreadable", codes(compare_geometry(source, source)))

    def test_all_circle_errors_are_found_when_reference_has_more(self):
        r = view()
        c = view()
        c["circles"] = []
        result = compare(r, c)
        self.assertEqual(codes(result).count("missing_circle"), 3)
        self.assertEqual(result["matches"][0]["circle_metrics"]["recall"], 0)

    def test_concentric_stack_only(self):
        r = view()
        r["curves"] = []
        c = moved(r, 90, 200, 10)
        c["circles"].reverse()
        result = compare(r, c)
        self.assertEqual(result["score"], 100)
        self.assertIsNone(result["matches"][0]["line_score"])

    def test_layers_disambiguate_rotationally_symmetric_view(self):
        r = {
            "id": "c",
            "curves": [],
            "circles": [hole("one", 0, 0, 5), hole("two", 20, 0, 5, "hidden")],
        }
        c = moved(r, 180, 20)
        result = compare(r, c)
        self.assertEqual(result["score"], 100)
        self.assertEqual(result["matches"][0]["rotation_deg"], 180)
        self.assertEqual(codes(result), [])

    def test_layers_disambiguate_rotationally_symmetric_lines(self):
        r = {
            "id": "c",
            "curves": [line("a", [[0, 0], [0, 8]]), line("b", [[10, 0], [10, 8]], "hidden")],
            "circles": [],
        }
        result = compare(r, moved(r, 180))
        self.assertEqual(result["score"], 100)
        self.assertEqual(result["matches"][0]["rotation_deg"], 180)

    def test_reflected_single_short_wall(self):
        r = view()
        r["circles"] = []
        self.assertIn("mirrored_view", codes(compare(r, moved(r, mirror=True))))

    def test_longer_perpendicular_crossing_does_not_explain_missing_line(self):
        c = view()
        c["curves"][1]["points"] = [[10, 37], [30, 37]]
        result = compare(view(), c)
        self.assertEqual(set(codes(result)), {"missing_line", "extra_line"})
        self.assertEqual(result["matches"][0]["layers"]["hidden"]["precision"], 0)

    def test_saturation_is_independent_of_large_displacement(self):
        def shift_by(amount):
            c = view()
            c["curves"][1]["points"] = [[20 + amount, 40], [20 + amount, 34]]
            return compare(view(), c)["score"]

        self.assertEqual(shift_by(0.1), 100)
        self.assertGreater(shift_by(0.5), shift_by(2))
        self.assertEqual(shift_by(2), shift_by(12))

    def test_integer_tolerance_preserves_submillimetre_evidence(self):
        c = view()
        c["curves"][1]["points"] = [[21.5, 40], [21.5, 34]]
        self.assertLess(compare(view(), c, tolerance=1)["score"], 100)
        self.assertEqual(compare(view(), c, tolerance=1), compare(view(), c, tolerance=1.0))


class LayoutTest(unittest.TestCase):
    def setUp(self):
        boxes = [
            ("front", [10, 60, 90, 100]),
            ("top", [10, 5, 90, 35]),
            ("left", [120, 60, 150, 100]),
        ]
        self.ref = {
            "projection": "first",
            "views": [dict(view(role, role), box=box, scale=1, page=1) for role, box in boxes],
        }

    def test_position_measured_before_registration(self):
        c = deepcopy(self.ref)
        c["views"][1]["box"] = [12, 5, 92, 35]
        c["views"][2]["box"] = [120, 61, 153, 101]
        result = compare_geometry(self.ref, c)
        p = result["metrics"]["projection"]["alignment_mm"]
        self.assertEqual(p, {"front_top_x": 2.0, "front_left_y": 1.0, "top_left_depth": 3.0})
        self.assertEqual(codes(result).count("projection_alignment"), 3)
        self.assertTrue(all(m["score"] == 100 for m in result["matches"]))

    def test_first_angle_top_below_and_left_view_at_right(self):
        self.assertEqual(codes(compare_geometry(self.ref, self.ref)), [])
        c = deepcopy(self.ref)
        c["views"][1]["box"] = [10, 115, 90, 145]
        result = compare_geometry(self.ref, c)
        self.assertEqual(codes(result), ["view_placement"])
        c["projection"] = "third"
        self.assertIn("projection_mismatch", codes(compare_geometry(self.ref, c)))

    def test_alignment_without_boxes_is_not_assumed(self):
        c = deepcopy(self.ref)
        del c["views"][2]["box"]
        self.assertIn("projection_unavailable", codes(compare_geometry(self.ref, c)))
