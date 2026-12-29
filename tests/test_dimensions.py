"""Dimension checks on independent, already registered views."""

import json
import unittest
from copy import deepcopy

from inkaxis.dimensions import compare_dimensions


def dim(id="d", target="a", value=10, kind="diameter", **kw):
    d = dict(id=id, kind=kind, value=value, **kw)
    if target:
        d["target"] = target
    return d


def span(id, a, b, **kw):
    return dim(id, None, kw.pop("value", abs(b - a)), "linear", axis="x", points=[[a, 0], [b, 0]], **kw)


def drawing(dims, name="top"):
    circles = [
        {"id": k, "center": [x, 5], "diameter": d}
        for k, x, d in (("a", 0, 10), ("b", 20, 10), ("c", 40, 8))
    ]
    return {"views": [{"id": name, "circles": circles, "dimensions": dims}]}


def pair():
    return {
        "matches": [
            {
                "ref": "top",
                "cand": "student",
                "score": 100,
                "matrix": [[1, 0, 0], [0, 1, 0]],
                "circles": [{"ref": k, "cand": k} for k in "abc"],
            }
        ]
    }


def compare(ref, cand, **kw):
    return compare_dimensions(drawing(ref), drawing(cand, "student"), pair(), **kw)


def codes(result, severity=None):
    return [i["code"] for i in result["issues"] if not severity or i["severity"] == severity]


class DimensionTests(unittest.TestCase):
    def test_mapping_ignores_text_position_and_local_id(self):
        ref = drawing([dim(text="⌀10", text_position=[5, 30])])
        cad = drawing([dim("x", "B", text="%%c10.00", text_position=[90, -4])], "student")
        cad["views"][0]["circles"][0]["id"] = "B"
        g = pair()
        g["matches"][0]["circles"][0]["cand"] = "B"
        before = deepcopy((ref, cad, g))
        out = compare_dimensions(ref, cad, g)
        self.assertEqual((ref, cad, g), before)
        self.assertEqual(out["score"], 100)
        self.assertEqual(out["metrics"]["obligation_coverage"], 1)
        self.assertEqual(out["matches"][0]["cand_id"], "x")
        self.assertFalse(codes(out, "error"))

    def test_quantity_does_not_multiply_depth_penalty(self):
        ref = dim(target="a", targets=["a", "b"], quantity=2, text="2X Ø10 REV DP7 <O>6 THRU")
        ok = dim("ok", "b", text="2-Φ10 反面 深7 ⌀6 通")
        self.assertEqual(compare([ref], [ok])["score"], 100)
        bad = dict(ok, text="2-Φ10 反面 深9 ⌀6 通")
        out = compare([ref], [bad])
        self.assertEqual(codes(out, "error"), ["dimension_value_mismatch"])
        err = next(i for i in out["issues"] if i["severity"] == "error")
        self.assertEqual((err["field"], err["expected"], err["actual"]), ("depth", 7, 9))
        self.assertEqual((err["ref_id"], err["cand_id"]), ("d", "ok"))
        self.assertEqual(out["score"], 83.33)

    def test_missing_counterbore_depth(self):
        out = compare([dim(text="Ø10 DP7 ⌀6 THRU")], [dim(text="Φ10 Φ6 通")])
        self.assertEqual(codes(out, "error"), ["missing_obligation"])
        self.assertEqual(out["issues"][0]["field"], "depth")
        self.assertIn("深", out["issues"][0]["message"])

    def test_wrong_quantity(self):
        out = compare([dim(targets=["a", "b"], quantity=2)], [dim("x", "b", quantity=3)])
        self.assertEqual(codes(out, "error"), ["dimension_quantity_mismatch"])
        self.assertLess(out["score"], 100)

    def test_disjoint_leaders_cannot_pass_by_matching_numbers(self):
        out = compare([dim()], [dim("x", "b")])
        self.assertEqual(codes(out, "error"), ["dimension_target_mismatch"])
        self.assertEqual(out["score"], 0)
        self.assertEqual(out["issues"][0]["cand_targets"], ["b"])

    def test_equivalent_split_and_combined_callouts(self):
        group = [dim(quantity=2, targets=["a", "b"], text="2×Ø10")]
        split = [dim("d1", "a", text="Ø10"), dim("d2", "b", text="Ø10")]
        for expected, actual in [(split, group), (group, split)]:
            out = compare(expected, actual)
            self.assertEqual(out["score"], 100, out)
            self.assertFalse(codes(out, "error"))
        out = compare(group, split[:1])
        self.assertLess(out["score"], 100)
        self.assertEqual(len(codes(out, "error")), 1)

    def test_same_value_different_holes_are_not_duplicates(self):
        dims = [dim("d1", "a"), dim("d2", "b")]
        out = compare(dims, dims[::-1])
        self.assertEqual(out["score"], 100)
        self.assertEqual(out["metrics"]["duplicates"], 0)

    def test_duplicate_cannot_replace_missing_second_hole(self):
        out = compare([dim(), dim("d2", "b")], [dim(), dim("duplicate")])
        self.assertEqual(out["metrics"]["duplicates"], 1)
        self.assertLess(out["score"], 100)
        self.assertEqual(codes(out).count("duplicate_dimension"), 1)
        self.assertNotIn("dimension_target_mismatch", codes(out))

    def test_measured_error_is_not_counted_twice(self):
        out = compare([dim()], [dim(value=12, text="Ø12", measured=10)])
        self.assertEqual(codes(out, "error"), ["dimension_measurement_mismatch"])
        self.assertEqual(out["issues"][0]["measured"], 10)
        self.assertEqual(out["issues"][0]["actual"], 12)
        self.assertEqual(out["score"], 0)

    def test_display_override_beats_structured_value(self):
        out = compare([dim()], [dim(value=10, text="Φ12", measured=10)])
        self.assertEqual(codes(out, "error"), ["dimension_measurement_mismatch"])
        self.assertEqual(out["issues"][0]["actual"], 12)

    def test_projection_uses_axis_not_hypotenuse(self):
        d = dict(span("x", 0, 30), points=[[0, 2], [30, 42]])
        self.assertEqual(compare([d], [d])["score"], 100)
        out = compare([d], [dict(d, value=50)])
        self.assertEqual(out["issues"][0]["measured"], 30)

    def test_rotated_registered_axis_and_reversed_endpoints(self):
        g = pair()
        g["matches"][0]["matrix"] = [[0, -1, 20], [1, 0, -2]]
        ref = drawing([span("u", 0, 20)])
        cad = drawing([dim("v", None, 20, "linear", axis="y", points=[[2, 0], [2, 20]])], "student")
        out = compare_dimensions(ref, cad, g)
        self.assertEqual(out["score"], 100)

    def test_reference_parentheses_exclude_chain_edges(self):
        a, b, c = span("A", 0, 30), span("B", 30, 70), span("C", 0, 70)
        out = compare([a, b], [a, b, c])
        self.assertEqual(codes(out), ["closed_dimension_chain"])
        self.assertEqual(set(out["issues"][0]["chain_ids"]), {"A", "B", "C"})
        self.assertEqual(out["metrics"]["closed_chains"], 1)
        self.assertLess(out["score"], 100)
        out = compare([a, b], [a, b, dict(c, text="(70)")])
        self.assertEqual(out["score"], 100)
        self.assertFalse(out["metrics"]["closed_chains"])

    def test_parallel_axes_do_not_close(self):
        dims = [
            span("a", 0, 30),
            span("b", 30, 70),
            dim("y", None, 70, "linear", points=[[0, 0], [0, 70]], axis="y"),
        ]
        self.assertEqual(compare(dims, dims)["metrics"]["closed_chains"], 0)

    def test_equivalent_chain_requires_explicit_opt_in(self):
        ref = drawing([span("X1", 0, 30), span("X2", 0, 70)])
        cad = drawing([span("X", 0, 30), span("Y", 30, 70)], "student")
        ref["allow_equivalent_chains"] = True
        out = compare_dimensions(ref, cad, pair())
        self.assertEqual(out["score"], 100)
        self.assertEqual(out["metrics"]["equivalent_chains"], 1)
        cad["views"][0]["dimensions"][1]["value"] = 42
        self.assertLess(compare_dimensions(ref, cad, pair())["score"], 100)

    def test_spelling_and_syntax(self):
        for text, code in [
            ("10", "dimension_symbol"),
            ("R10", "dimension_symbol"),
            ("Φ10,0", "decimal_comma"),
        ]:
            out = compare([dim()], [dim(text=text)])
            self.assertIn(code, codes(out))
            self.assertEqual(out["metrics"]["syntax_rate"], 0)
            self.assertLess(out["score"], 100)
            self.assertGreater(out["score"], 0)

    def test_numeric_threshold_and_count_independent_of_tolerance(self):
        self.assertEqual(compare([dim()], [dim(value=10.25)])["score"], 100)
        self.assertLess(compare([dim()], [dim(value=10.251)])["score"], 100)
        self.assertIn(
            "dimension_quantity_mismatch", codes(compare([dim(quantity=2)], [dim(quantity=3)], tolerance=2))
        )

    def test_missing_is_scored_only_with_legible_input(self):
        out = compare([dim()], [])
        self.assertEqual(out["score"], 0)
        self.assertIn("missing_obligation", codes(out))
        for candidate in [
            dict(drawing([], "student"), dimensions_readable=False),
            {"views": [{"id": "student"}]},
        ]:
            out = compare_dimensions(drawing([dim()]), candidate, pair())
            self.assertIsNone(out["score"])
            self.assertNotIn("missing_obligation", codes(out))
            self.assertTrue(codes(out, "review"))

    def test_missing_geometry_or_target_does_not_double_charge(self):
        for g in (
            {"matches": []},
            {"matches": [{"ref": "top", "cand": None}]},
            {"matches": [dict(pair()["matches"][0], circles=[])]},
        ):
            out = compare_dimensions(drawing([dim()]), drawing([], "student"), g)
            self.assertIsNone(out["score"])
            self.assertTrue(codes(out, "review"))
            self.assertFalse(codes(out, "error"))

    def test_uncertain_and_orphan_data_are_not_passes(self):
        for d in [
            dim(uncertain=True),
            dim(value=None),
            dim(target=None),
            dim(value=float("nan")),
            dim(text="□10"),
            dim(uncertain=["value"]),
        ]:
            out = compare([dim()], [d])
            json.dumps(out, allow_nan=False)
            self.assertIsNone(out["score"], out)
            self.assertTrue(codes(out, "review"))
            self.assertFalse(codes(out, "error"))
        self.assertIsNone(compare([], [])["score"])

    def test_mixed_evidence_retains_only_comparable_results(self):
        out = compare([dim(), dim("d2", "b")], [dim(), dim("d3", "b", uncertain=True)])
        self.assertEqual(out["metrics"]["comparable"], 1)
        self.assertEqual(out["metrics"]["pending"], 1)
        self.assertTrue(codes(out, "review"))

    def test_reject_bad_tolerance(self):
        for t in (-1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                compare([], [], tolerance=t)

    def test_concentric_circles_need_specific_evidence(self):
        ref = drawing([dim()])
        cad = drawing([dim("c", None, 10, anchor=[0, 5])], "student")
        for doc in (ref, cad):
            doc["views"][0]["circles"][2]["center"] = [0, 5]
        out = compare_dimensions(ref, cad, pair())
        self.assertIsNone(out["score"])
        self.assertFalse(codes(out, "error"))
        self.assertTrue(codes(out, "review"))

    def test_unique_shape_group_accepts_a_different_representative(self):
        out = compare([dim(text="2×⌀10")], [dim("c", "b", quantity=2)])
        self.assertEqual(out["score"], 100)
        self.assertFalse(codes(out, "error"))

    def test_ambiguous_group_does_not_guess_members_from_label(self):
        ref = drawing([dim(text="2×⌀10")])
        cad = drawing([dim("e", "b", text="2×⌀10")], "student")
        for doc in (ref, cad):
            doc["views"][0]["circles"][2]["diameter"] = 10
        out = compare_dimensions(ref, cad, pair())
        self.assertIsNone(out["score"])
        self.assertTrue(codes(out, "review"))
        self.assertFalse(codes(out, "error"))

    def test_syntax_is_separate_from_semantics(self):
        ref = dim(text="2X Ø10 REV DP4 118 DEG")
        out = compare([ref], [dim(text="2-Φ10 反面 深4 90°")])
        self.assertEqual(codes(out, "error"), ["dimension_value_mismatch"])
        self.assertEqual(out["issues"][0]["field"], "angle")
        self.assertEqual(out["score"], 80)

    def test_flat_bottom_is_a_separate_fact(self):
        out = compare([dim(text="Ø10 DP5 FLAT")], [dim(text="Φ10 深5")])
        self.assertEqual(codes(out, "error"), ["missing_obligation"])
        self.assertEqual(out["issues"][0]["field"], "bottom")
        self.assertEqual(compare([dim(text="Ø10 DP5 FLAT")], [dim(text="Φ10 深5 平底")])["score"], 100)

    def test_wrong_radius_instead_of_diameter_only_one_root_error(self):
        out = compare([dim()], [dim("r", "a", 5, "radius", text="R5")])
        self.assertEqual(codes(out), ["dimension_kind_mismatch"])
        self.assertEqual(out["score"], 0)

    def test_mismatched_nominal_in_reference_needs_review(self):
        out = compare([dim(value=11, measured=10)], [dim()])
        self.assertIsNone(out["score"])
        self.assertFalse(codes(out, "error"))
        self.assertTrue(codes(out, "review"))

    def test_no_matching_text_without_target(self):
        out = compare([dim(target=None, text="Ø10")], [dim(target=None, text="Ø10")])
        self.assertIsNone(out["score"])
        self.assertTrue(codes(out, "review"))

    def test_measured_and_nominal_conflict_does_not_choose_best(self):
        out = compare([dim()], [dim(), dim("conflict", "a", 11)])
        self.assertIsNone(out["score"])
        self.assertTrue(codes(out, "review"))
        self.assertEqual(out["metrics"]["duplicates"], 0)

    def test_arbitrary_anchor_transform(self):
        g = pair()
        g["matches"][0]["matrix"] = [[0, -1, 20], [1, 0, -2]]
        ref = drawing([dim("d", None, 5, "depth", anchor=[10, 20])])
        cad = drawing([dim("e", None, 5, "depth", anchor=[22, 10])], "student")
        out = compare_dimensions(ref, cad, g)
        self.assertEqual(out["score"], 100)
        self.assertIsNone(out["metrics"]["syntax_rate"])

    def test_missing_anchor_matrix_fail_closed(self):
        g = pair()
        for matrix in (None, [[2, 0, 0], [0, 2, 0]], [[1, 0, float("nan")], [0, 1, 0]]):
            g["matches"][0]["matrix"] = matrix
            out = compare_dimensions(drawing([dim()]), drawing([dim()], "student"), g)
            self.assertIsNone(out["score"])
            self.assertTrue(codes(out, "review"))

    def test_r10_four_hole_group(self):
        dims = [
            dim(
                "DIA_3",
                "t1",
                14,
                quantity=4,
                targets=["t1", "t2", "t3", "t4"],
                text="4X ⌀14 REV DP7  <O>8.2 THRU",
            )
        ]
        ref = drawing(dims)
        cad = drawing([dim("d", "B", 14, text="4-Ø14 反面 深9 ⌀8.2 通")], "student")
        circles = []
        coords = [[30, 10], [70, 10], [30, 50], [70, 50]]
        for i, xy in enumerate(coords):
            circles.append({"id": f"t{i + 1}", "center": xy, "diameter": 14, "layer": "hidden"})
            circles.append({"id": f"p{i + 1}", "center": xy, "diameter": 8.2, "layer": "visible"})
        ref["views"][0]["circles"] = circles
        cad["views"][0]["circles"] = [dict(c, id=k) for c, k in zip(circles, "AaBbCcDd")]
        g = pair()
        g["matches"][0]["circles"] = [{"ref": c["id"], "cand": k} for c, k in zip(circles, "AaBbCcDd")]
        out = compare_dimensions(ref, cad, g)
        self.assertEqual(out["score"], 83.33)
        self.assertEqual(codes(out), ["dimension_value_mismatch"])
        self.assertEqual(out["issues"][0]["field"], "depth")
        self.assertEqual(out["issues"][0]["cand_targets"], ["B"])

    def test_readable_cannot_hide_uncertain_field(self):
        out = compare([dim(text="Ø10 DP5")], [dim(text="Ø10 深7", uncertain=["depth"])])
        self.assertEqual((out["metrics"]["comparable"], out["metrics"]["pending"]), (1, 1))
        self.assertFalse(codes(out, "error"))
        self.assertTrue(codes(out, "review"))

    def test_underconstrained_new_chain_requires_review(self):
        ref = drawing([span("A", 0, 30), span("B", 0, 70)])
        cad = drawing([span("C", 0, 30), span("D", 15, 55)], "student")
        ref["allow_equivalent_chains"] = True
        out = compare_dimensions(ref, cad, pair())
        self.assertEqual(out["metrics"]["equivalent_chains"], 0)
        self.assertTrue(codes(out, "review"))

    def test_countersink_decimal_and_angle(self):
        d = dim(text="Ø10 ⌵ Ø16×90°")
        out = compare([d], [dim(text="Ø10 ⌵ Ø16×95°")])
        self.assertEqual(out["issues"][0]["field"], "angle")

    def test_curve_control_reversed_points(self):
        r = drawing([dim("length", "line", 20, "linear")])
        c = drawing([dim("len", "other", 20, "linear")], "student")
        r["views"][0]["curves"] = [{"id": "line", "points": [[10, 0], [30, 0]]}]
        c["views"][0]["curves"] = [{"id": "other", "points": [[30, 0], [10, 0]]}]
        out = compare_dimensions(r, c, pair())
        self.assertEqual(out["score"], 100)

    def test_diameter_and_depth_can_share_one_leader(self):
        split = [dim(), dim("depth", "a", 7, "depth", text="深7")]
        merged = [dim(text="⌀10 DP7")]
        for ref, cad in ((split, merged), (merged, split)):
            out = compare(ref, cad)
            self.assertEqual(out["score"], 100, out)
            self.assertEqual(out["metrics"]["comparable"], 2)
            self.assertFalse(codes(out))
        bad = compare(merged, [dim(), dim("depth", "a", 9, "depth")])
        self.assertEqual(codes(bad), ["dimension_value_mismatch"])
        self.assertEqual(bad["issues"][0]["cand_id"], "depth")

    def test_ambiguous_alignment_stops_dimension_scoring(self):
        g = pair()
        g["issues"] = [
            {"code": "alignment_uncertain", "severity": "review", "ref_view": "top", "cand_view": "student"}
        ]
        out = compare_dimensions(drawing([dim()]), drawing([dim()], "student"), g)
        self.assertTrue(codes(out, "review"))
        self.assertIsNone(out["score"])

    def test_only_same_object_may_merge_secondary_depth(self):
        split = [dim(), dim("depth", "b", 7, "depth")]
        merged = [dim(text="⌀10 DP7")]
        self.assertLess(compare(merged, split)["score"], 100)

    def test_anchor_required_for_two_equal_depth_annotations(self):
        ref = [dim("d1", None, 7, "depth", anchor=[0, 12]), dim("d2", None, 9, "depth", anchor=[0, 12])]
        cad = [dim("d", None, 9, "depth", anchor=[0, 12])]
        out = compare(ref, cad)
        self.assertIsNone(out["score"])
        self.assertTrue(codes(out, "review"))

    def test_consistent_structured_reference_controls_are_stable(self):
        ref = [dim("d", "a", 10, quantity=2, targets=["a", "b"], bore_depth=7, pilot_diameter=6)]
        c = [dim("z", "b", 10, text="2-Φ10 深7 ⌀6")]
        self.assertEqual(compare(ref, c)["score"], 100)
        faulty = [dict(c[0], text="2-Φ10 深8 ⌀6", uncertain=["bore_depth"])]
        self.assertTrue(codes(compare(ref, faulty), "review"))

    def test_wrong_measurement_of_group_is_not_ignored(self):
        ref = [dim("r", "a", 10, quantity=2, targets=["a", "b"])]
        cad = drawing([dim("d", "a", 10, quantity=2, targets=["a", "b"])], "student")
        cad["views"][0]["circles"][1]["diameter"] = 11
        out = compare_dimensions(drawing(ref), cad, pair())
        self.assertEqual(codes(out, "error"), ["dimension_measurement_mismatch"])
        self.assertEqual(out["issues"][0]["measured"], 11)

    def test_bad_input_does_not_fill_in_measured(self):
        out = compare([dim()], [dim(measured=float("nan"))])
        self.assertTrue(codes(out, "review"))
        json.dumps(out, allow_nan=False)

    def test_unknown_text_units_need_review(self):
        for label in ("⌀10in", "⌀10 cm", "⌀10″", "Ø10.0 +0.1/-0.3"):
            out = compare([dim()], [dim(text=label)])
            self.assertTrue(codes(out, "review"), out)

    def test_syntax_ignores_automatic_placeholder(self):
        out = compare([dim()], [dim(text="<>")])
        self.assertIsNone(out["metrics"]["syntax_rate"])
        self.assertEqual(out["score"], 100)

    def test_invalid_axis_cannot_fill_in_for_missing_orthogonal(self):
        expected = [span("x", 0, 30)]
        observed = [dict(span("y", 0, 30), axis="y", points=[[0, 0], [0, 30]])]
        self.assertTrue(codes(compare(expected, observed), "review"))

    def test_failed_extra_chain_with_unreadable_value(self):
        ref = drawing([span("A", 0, 30), span("B", 0, 70)])
        ref["allow_equivalent_chains"] = True
        cand = drawing([span("X", 0, 30), span("Y", 30, 70, value=None)], "student")
        out = compare_dimensions(ref, cand, pair())
        self.assertTrue(codes(out, "review"))
        self.assertEqual(out["metrics"]["equivalent_chains"], 0)

    def test_mismatched_render_with_known_nominal_requires_review(self):
        result = compare([dim()], [dim(text="Ø10", picture_text="⌀11")])
        self.assertIsNone(result["score"])
        self.assertTrue(codes(result, "review"))
        self.assertEqual(result["issues"][0]["cand_picture_text"], "⌀11")
        self.assertEqual(compare([dim()], [dim(text="Ø10", picture_text="%%c10.00")])["score"], 100)

    def test_measured_group_representative_and_declared_member_both_checked(self):
        ref = [dim(quantity=2, targets=["a", "b"])]
        cad = drawing([dim("rep", "a", text="2-Ø10")], "student")
        cad["views"][0]["circles"][1]["diameter"] = 12
        out = compare_dimensions(drawing(ref), cad, pair())
        self.assertEqual(codes(out, "error"), ["dimension_measurement_mismatch"])
        self.assertEqual(out["issues"][0]["measured_target"], "b")

    def test_duplicate_never_swallows_another_hole_when_values_differ(self):
        d = dim("dup", "b", text="Ø10")
        combined = dim(quantity=2, targets=["a", "b"], text="2×Ø10")
        out = compare([combined], [combined, d])
        self.assertEqual(out["metrics"]["duplicates"], 1)
        self.assertLess(out["score"], 100)
        self.assertNotIn("dimension_review", codes(out))

    def test_depth_only_mismatch_in_combined_leader_with_missing_depth(self):
        ref = [dim("h", "a", text="Ø10 DP7")]
        out = compare(ref, [dim("d", "a", text="Ø10"), dim("z", "a", 7, "depth", uncertain=True)])
        self.assertNotIn("missing_obligation", codes(out))
        self.assertTrue(codes(out, "review"))

    def test_unreadable_extra_does_not_force_empty_review_count(self):
        result = compare([dim()], [dim(), dim("u", "c", 8, uncertain=True)])
        self.assertGreater(result["metrics"]["pending"], 0)
        self.assertTrue(codes(result, "review"))

    def test_wrong_identifier_is_never_allowed_to_reuse_same_circle(self):
        g = pair()
        g["matches"][0]["circles"][1]["cand"] = "a"
        result = compare_dimensions(drawing([dim("x", "b")]), drawing([dim()], "student"), g)
        self.assertIsNone(result["score"])
        self.assertTrue(codes(result, "review"))

    def test_equivalent_chain_must_preserve_total_within_tolerance(self):
        ref = drawing([span("A", 0, 30), span("B", 0, 70)])
        ref["allow_equivalent_chains"] = True
        cad = drawing([span("C", 0, 30, value=30.2), span("D", 30, 70, value=40.2)], "student")
        out = compare_dimensions(ref, cad, pair(), tolerance=0.25)
        self.assertEqual(out["metrics"]["equivalent_chains"], 0)
        self.assertEqual(codes(out, "error"), ["dimension_value_mismatch"])
        self.assertAlmostEqual(out["issues"][0]["actual"], 70.4)
        self.assertEqual(out["issues"][0]["chain_ids"], ["C", "D"])

    def test_equivalent_chain_subtracts_reversed_leg(self):
        ref = drawing([span("A", 0, 30), span("B", 0, 70)])
        ref["allow_equivalent_chains"] = True
        cad = drawing([span("X", 0, 70), span("Y", 70, 30)], "student")
        out = compare_dimensions(ref, cad, pair())
        self.assertEqual(out["metrics"]["equivalent_chains"], 1)
        self.assertEqual(out["score"], 100)

    def test_equivalent_chain_excludes_wrong_measurements(self):
        ref = drawing([span("A", 0, 30), span("B", 0, 70)])
        ref["allow_equivalent_chains"] = True
        cad = drawing([span("X", 0, 30), span("Y", 30, 70, measured=42)], "student")
        out = compare_dimensions(ref, cad, pair())
        self.assertEqual(out["metrics"]["equivalent_chains"], 0)
        self.assertIn("dimension_measurement_mismatch", codes(out))

    def test_dimension_symbol_does_not_pass_for_quantity_prefix(self):
        out = compare([dim(text="2X ⌀10 DP3 118 DEG")], [dim(text="2X 10 DP3 118 DEG")])
        self.assertEqual(codes(out), ["dimension_symbol"])
        self.assertEqual(out["metrics"]["syntax_errors"], 1)
