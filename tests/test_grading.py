"""Whole-report grading on classroom exercises, scans and registered shapes."""

import json
import unittest
from copy import deepcopy
from pathlib import Path

from inkaxis.evaluation import evaluate, read
from inkaxis.grading import grade

EX = Path(__file__).resolve().parents[1] / "examples"


def exercise(name="homework"):
    return read(EX / "bracket.json"), read(EX / f"{name}.json")


def part():
    return {
        "id": "part",
        "units": "mm",
        "views": [
            {
                "id": "v",
                "role": "front",
                "curves": [
                    {
                        "id": "body",
                        "layer": "visible",
                        "points": [[0, 0], [60, 0], [60, 30], [0, 30], [0, 0]],
                    }
                ],
                "circles": [
                    {"id": "a", "layer": "visible", "center": [13, 7], "diameter": 8},
                    {"id": "b", "layer": "visible", "center": [40, 17], "diameter": 6},
                ],
                "dimensions": [
                    {"id": "dia", "kind": "diameter", "target": "a", "value": 8, "text": "Ø8"},
                    {"id": "other", "kind": "diameter", "target": "b", "value": 6, "text": "Ø6"},
                ],
            }
        ],
    }


def check(ref, cand):
    return grade(ref, cand, evaluate(ref, cand))


def codes(g):
    return [i["code"] for i in g["deductions"]]


class GradeTests(unittest.TestCase):
    def balanced(self, g):
        json.dumps(g, allow_nan=False)
        self.assertGreaterEqual(g["score"], 0)
        self.assertLessEqual(g["score"], 100)
        self.assertAlmostEqual(sum(d["weight"] for d in g["breakdown"]), 100)
        self.assertAlmostEqual(sum(d["earned"] for d in g["breakdown"]), g["score"])
        self.assertAlmostEqual(sum(d["points"] for d in g["deductions"]) + g["score"], 100)
        self.assertGreater(g["confidence"], 0)
        self.assertLessEqual(g["confidence"], 1)
        self.assertTrue(g["summary"])
        for d in g["deductions"]:
            self.assertGreater(d["points"], 0)
            self.assertTrue(d["feedback"] and d["title"])
            self.assertTrue(d["issue_indices"])
            for key in ("ref_view", "cand_view", "ref_id", "cand_id", "related_ids"):
                self.assertIn(key, d)
        for b in g["breakdown"]:
            self.assertTrue(b["label"])
            self.assertGreater(b["weight"], 0)
            self.assertGreaterEqual(b["earned"], 0)
            self.assertLessEqual(b["earned"], b["weight"])

    def test_seven_causes_locatable(self):
        ref, cad = exercise()
        report = evaluate(ref, cad)
        before = deepcopy((ref, cad, report))
        out = grade(ref, cad, report)
        self.assertEqual(before, (ref, cad, report))
        self.assertEqual(out, grade(ref, cad, report))
        self.assertEqual(out["status"], "graded")
        self.assertCountEqual(codes(out), [i["code"] for i in report["issues"]])
        self.balanced(out)
        depth = next(i for i in out["deductions"] if i["code"] == "dimension_value_mismatch")
        self.assertEqual(depth["cand_id"], "cb")
        self.assertIn("rimA", depth["related_ids"])
        self.assertIn("7", depth["feedback"])
        self.assertIn("9", depth["feedback"])
        self.assertIn("深", depth["feedback"])
        chain = next(i for i in out["deductions"] if i["code"] == "closed_dimension_chain")
        self.assertTrue({"origin", "pitch", "redundant"} <= set(chain["related_ids"]))

    def test_rotation_permutation(self):
        out = check(*exercise("rotated"))
        self.balanced(out)
        self.assertEqual(out["score"], 100)
        self.assertFalse(codes(out))

    def test_dxf_measurement_and_count_feedback(self):
        layout = json.loads((EX / "drawing.json").read_bytes())
        ref = read(EX / "answer.dxf", layout)
        out = check(ref, read(EX / "labels.dxf", layout))
        self.balanced(out)
        self.assertCountEqual(
            codes(out),
            ["dimension_measurement_mismatch", "dimension_quantity_mismatch", "missing_obligation"],
        )
        bycode = {d["code"]: d for d in out["deductions"]}
        for value in ("100", "98"):
            self.assertIn(value, bycode["dimension_measurement_mismatch"]["feedback"])
        for value in ("3", "4"):
            self.assertIn(value, bycode["dimension_quantity_mismatch"]["feedback"])
        self.assertIn("24", bycode["missing_obligation"]["feedback"])

    def test_nx_shifted_larger_hole_and_missing_hole(self):
        ref = read(EX / "answer.dxf", json.loads((EX / "drawing.json").read_bytes()))
        good = check(ref, read(EX / "nx-good.json"))
        bad = check(ref, read(EX / "nx-bad.json"))
        self.balanced(bad)
        self.assertLess(bad["score"], good["score"])
        self.assertEqual(good["score"], 100)
        self.assertEqual(len(bad["deductions"]), 2, bad["deductions"])
        self.assertIn("missing_circle", codes(bad))
        moved = next(d for d in bad["deductions"] if d["code"] != "missing_circle")
        self.assertIn("circle_center_error", moved["codes"])
        self.assertIn("circle_diameter_error", moved["codes"])
        self.assertIn("直径", moved["feedback"])
        self.assertIn("圆心", moved["feedback"])
        miss = next(d for d in bad["deductions"] if d["code"] == "missing_circle")
        self.assertIn("66", miss["feedback"])
        self.assertIn("22", miss["feedback"])
        self.assertIn("missing_obligation", miss["codes"])

    def test_unreadable_is_not_a_miss(self):
        out = check(*exercise("unreadable"))
        self.balanced(out)
        self.assertEqual(out["status"], "review")
        self.assertEqual(out["score"], 100)
        self.assertTrue(out["review_items"])
        self.assertLess(out["confidence"], check(*exercise("rotated"))["confidence"])
        self.assertFalse(any(x["key"] == "dimensions" for x in out["breakdown"]))

    def test_just_geometry_no_requirement_for_dimensions(self):
        ref = part()
        ref["views"][0]["dimensions"] = []
        out = check(ref, deepcopy(ref))
        self.assertEqual(out["status"], "graded")
        self.assertFalse(any(x["key"] == "dimensions" for x in out["breakdown"]))
        self.assertEqual(out["score"], 100)

    def test_unscorable_has_no_fictitious_zero(self):
        out = check(part(), {"views": []})
        self.assertEqual(out["status"], "unscorable")
        self.assertIsNone(out["score"])
        self.assertEqual(out["confidence"], 0)
        self.assertFalse(out["deductions"])
        self.assertFalse(out["breakdown"])
        self.assertTrue(out["summary"])

    def test_missing_whole_view_does_not_charge_children(self):
        ref, cad = exercise("rotated")
        cad["views"] = [v for v in cad["views"] if v["role"] != "top"]
        out = check(ref, cad)
        self.balanced(out)
        self.assertEqual(codes(out), ["missing_view"])
        self.assertLess(out["score"], 85)

    def test_mirror_avoids_cascading_penalties(self):
        out = check(*exercise("mirror"))
        self.balanced(out)
        self.assertTrue(codes(out))
        self.assertEqual(set(codes(out)), {"mirrored_view"})
        self.assertLess(out["score"], 80)

    def test_scan_low_confidence_not_charged(self):
        ref, cad = part(), part()
        cad["source"] = {"kind": "scan"}
        first, second = cad["views"][0]["dimensions"]
        first.update(text="Ø11", value=11, confidence=0.32)
        second["confidence"] = 0.99
        low = check(ref, cad)
        self.balanced(low)
        self.assertFalse(codes(low))
        self.assertEqual(low["status"], "review")
        self.assertTrue(any(i["cand_id"] == "dia" for i in low["review_items"]))
        first["confidence"] = 0.99
        high = check(ref, cad)
        self.assertIn("dimension_measurement_mismatch", codes(high))
        self.assertLess(high["score"], low["score"])
        self.assertLess(low["confidence"], high["confidence"])

    def test_scan_no_ocr_does_not_confirm_missing_labels(self):
        cad = part()
        cad["source"] = {"kind": "scan"}
        cad["views"][0]["dimensions"] = []
        out = check(part(), cad)
        self.balanced(out)
        self.assertEqual(out["status"], "review")
        self.assertFalse(codes(out))
        self.assertFalse(any(x["key"] == "dimensions" for x in out["breakdown"]))

    def test_numerically_wrong_diameter_with_matching_label_only_charged_once(self):
        ref, cad = part(), part()
        cad["views"][0]["circles"][0]["diameter"] = 9
        cad["views"][0]["dimensions"][0].update(text="⌀9", value=9)
        out = check(ref, cad)
        self.balanced(out)
        self.assertEqual(len(codes(out)), 1)
        self.assertEqual(
            set(out["deductions"][0]["codes"]), {"circle_diameter_error", "dimension_value_mismatch"}
        )

    def test_shift_severity_saturates_and_increases(self):
        scores = []
        ref, cad = part(), part()
        cad["views"][0]["circles"][0]["center"][0] += 1
        report = evaluate(ref, cad)
        self.assertEqual(report["issues"][0]["code"], "circle_center_error")
        # Hold the registration fixed here. This exercises the grading stage
        # against actual residuals rather than assuming an identity transform.
        for shift in (0.28, 0.49, 1.0, 2.0):
            report["issues"][0].update(error_mm=shift, actual=[13 + shift, 7])
            out = grade(ref, cad, report)
            self.balanced(out)
            scores.append(out["score"])
        self.assertTrue(scores[0] > scores[1] > scores[2] == scores[3], scores)

    def test_rubric_redistributes_when_no_dimension_evidence(self):
        ref, cad = part(), part()
        cad["views"][0]["circles"].pop()
        full = check(ref, cad)
        for d in (ref, cad):
            d["views"][0]["dimensions"] = []
        geom = check(ref, cad)
        self.assertLess(geom["score"], full["score"])

    def test_duplicated_report_issue_does_not_multiply_loss(self):
        ref, cad = exercise()
        report = evaluate(ref, cad)
        before = grade(ref, cad, report)
        report["issues"] += deepcopy(report["issues"])
        after = grade(ref, cad, report)
        self.assertEqual(before["score"], after["score"])
        self.assertEqual(codes(before), codes(after))

    def test_given_sheet_requirement_is_graded(self):
        ref, cad = part(), part()
        ref["requirements"] = {"title_block": True, "scale": 1}
        cad["sheet"] = {"scale": 1, "title_block": False}
        out = check(ref, cad)
        self.balanced(out)
        self.assertEqual(codes(out), ["required_title_block"])
        self.assertIn("标题栏", out["deductions"][0]["feedback"])

    def test_scan_small_fit_noise_is_not_an_incorrect_display(self):
        cad = part()
        cad["source"] = {"kind": "scan", "confidence": 0.98, "calibrated": True}
        for d in cad["views"][0]["dimensions"]:
            d["confidence"] = 0.99
        cad["views"][0]["circles"][0]["diameter"] = 8.17
        report = evaluate(part(), cad, tolerance=0.4, dim_tolerance=0.05)
        self.assertEqual(report["issues"][0]["code"], "dimension_measurement_mismatch")
        out = grade(part(), cad, report)
        self.balanced(out)
        self.assertFalse(out["deductions"])
        self.assertEqual(out["score"], 100)

    def test_uncalibrated_image_is_not_measurable(self):
        cad = part()
        cad["source"] = {"kind": "scan", "calibrated": False}
        out = check(part(), cad)
        self.assertIsNone(out["score"])
        self.assertTrue(out["review_items"])

    def test_weak_scan_entity_not_charged(self):
        cad = part()
        cad["source"] = {"kind": "scan", "confidence": 0.96}
        for d in cad["views"][0]["dimensions"]:
            d["confidence"] = 0.98
        cad["views"][0]["circles"][0].update(confidence=0.35, diameter=11)
        out = check(part(), cad)
        self.assertFalse(out["deductions"])
        self.assertEqual(out["status"], "review")

    def test_weak_scan_view_does_not_cause_downstream_deductions(self):
        cad = part()
        cad["source"] = {"kind": "scan", "confidence": 0.25}
        cad["views"][0]["confidence"] = 0.25
        cad["views"][0]["circles"].pop()
        out = check(part(), cad)
        self.assertIsNone(out["score"])
        self.assertEqual(out["status"], "unscorable")

    def test_projection_method_and_induced_wrong_placement_share_a_cause(self):
        ref, _ = exercise()
        cad = deepcopy(ref)
        cad["projection"] = "third"
        for v in cad["views"]:
            if v["role"] == "top":
                v["box"] = [40, 160, 136, 208]
            if v["role"] == "left":
                v["box"] = [0, 134, 38, 152]
        result = check(ref, cad)
        self.balanced(result)
        self.assertEqual(codes(result).count("projection_mismatch"), 1)
        self.assertNotIn("view_placement", codes(result))

    def test_confidence_tracks_scan_evidence_independently_of_correctness(self):
        cad = part()
        cad["source"] = {"kind": "scan", "confidence": 0.81}
        for d in cad["views"][0]["dimensions"]:
            d["confidence"] = 0.97
        medium = check(part(), cad)
        cad["source"]["confidence"] = 0.99
        high = check(part(), cad)
        self.assertEqual(medium["score"], high["score"])
        self.assertLess(medium["confidence"], high["confidence"])

    def test_disagreeing_ocr_has_review_record(self):
        cad = part()
        cad["source"] = {"kind": "scan", "confidence": 0.96}
        for d in cad["views"][0]["dimensions"]:
            d["confidence"] = 0.99
        cad["views"][0]["dimensions"][0].update(text="Ø11", value=11, alternative="Ø8")
        result = check(part(), cad)
        self.assertFalse(codes(result))
        self.assertEqual(result["status"], "review")

    def test_partial_issue_for_group_does_not_add_a_phantom_success(self):
        ref, cad = part(), part()
        ref["views"][0]["dimensions"][0].update(text="Ø8 深7")
        out = check(ref, cad)
        self.balanced(out)
        self.assertEqual(codes(out), ["missing_obligation"])
        b = next(b for b in out["breakdown"] if b["key"] == "dimensions")
        self.assertAlmostEqual(b["earned"] / b["weight"], 2 / 3, places=3)

    def test_unrelated_issue_order_does_not_add_a_second_penalty(self):
        ref, cad = part(), part()
        cad["views"][0]["dimensions"][0].update(text="10", value=10)
        report = evaluate(ref, cad)
        result = grade(ref, cad, report)
        self.assertEqual(len(result["deductions"]), 1)
        report["issues"].reverse()
        reversed_result = grade(ref, cad, report)
        self.assertEqual(result["score"], reversed_result["score"])
        self.assertEqual(codes(result), codes(reversed_result))

    def test_ocr_misread_diameter_glyph_with_same_digits(self):
        ref, cad = part(), part()
        for d in (ref, cad):
            d["views"][0]["circles"][0]["diameter"] = 20
            d["views"][0]["dimensions"][0].update(text="Ø20", value=20)
        cad["source"] = {"kind": "scan", "confidence": 0.96}
        for d in cad["views"][0]["dimensions"]:
            d["confidence"] = 0.99
        cad["views"][0]["dimensions"][0].update(text="Ø22", value=22, alternative="822", ocr_id="T3")
        result = check(ref, cad)
        self.assertEqual(codes(result), ["dimension_measurement_mismatch"])
        self.assertIn("T3", result["deductions"][0]["related_ids"])

    def test_unreadable_ocr_not_treated_as_disputed_when_id_matches_number(self):
        ref, cad = part(), part()
        cad["source"] = {"kind": "scan", "calibrated": True}
        for d in cad["views"][0]["dimensions"]:
            d["confidence"] = 0.99
        cad["views"][0]["dimensions"][0].update(text="Ø9", value=9, alternative="Ø8")
        result = check(ref, cad)
        self.assertFalse(codes(result))

    def test_scan_missing_circle_needs_source_confirmation(self):
        cad = part()
        cad["source"] = {"kind": "scan", "calibrated": True}
        cad["views"][0]["circles"].pop()
        out = check(part(), cad)
        self.assertFalse(out["deductions"])
        self.assertTrue(any(x["code"] == "missing_circle" for x in out["review_items"]))
        cad["source"]["coverage"] = "checked"
        self.assertEqual(codes(check(part(), cad)), ["missing_circle"])

    def test_conflicting_label_on_incorrect_geometry_does_not_disappear(self):
        cad = part()
        cad["views"][0]["circles"][0]["diameter"] = 10
        cad["views"][0]["dimensions"][0].update(value=13, text="Ø13")
        result = check(part(), cad)
        self.assertCountEqual(codes(result), ["circle_diameter_error", "dimension_measurement_mismatch"])
        self.balanced(result)

    def test_advanced_readback_of_view_ids(self):
        ref, cad = exercise()
        result = evaluate(ref, cad)
        self.assertEqual(result["score"], result["grade"]["score"])
        self.assertEqual(result["grade"]["deductions"][0]["cand_view"], "plan")
        self.assertEqual(result["grade"]["deductions"][0]["ref_id"], "cb")

    def test_untrusted_scan_never_counts_absent_dimensions_when_coverage_unknown(self):
        cad = part()
        cad["source"] = {"kind": "scan", "calibrated": True}
        cad["views"][0]["dimensions"] = []
        self.assertFalse(codes(check(part(), cad)))
        cad["source"]["coverage"] = "checked"
        self.assertEqual(codes(check(part(), cad)).count("missing_obligation"), 2)

    def test_checked_scan_missing_depth_is_one_of_three_fields(self):
        ref, cad = part(), part()
        ref["views"][0]["dimensions"][0].update(text="Ø8 深7")
        cad["source"] = {"kind": "scan", "calibrated": True, "coverage": "checked"}
        for d in cad["views"][0]["dimensions"]:
            d["confidence"] = 0.98
        result = check(ref, cad)
        self.assertEqual(codes(result), ["missing_obligation"])
        row = next(b for b in result["breakdown"] if b["key"] == "dimensions")
        self.assertAlmostEqual(row["earned"] / row["weight"], 2 / 3, places=3)
        self.balanced(result)

    def test_unclear_separate_depth_does_not_remove_reliable_diameters(self):
        ref, cad = part(), part()
        ref["views"][0]["dimensions"][0].update(text="Ø8 深7")
        cad["source"] = {"kind": "scan", "calibrated": True}
        dims = cad["views"][0]["dimensions"]
        for d in dims:
            d["confidence"] = 0.98
        dims[0].update(text="Ø9", value=9)
        dims.append({"id": "dep", "kind": "depth", "target": "a", "value": 9, "confidence": 0.45})
        result = check(ref, cad)
        self.assertEqual(codes(result), ["dimension_measurement_mismatch"])
        row = next(b for b in result["breakdown"] if b["key"] == "dimensions")
        self.assertAlmostEqual(row["earned"] / row["weight"], 1 / 2, places=3)
        self.balanced(result)

    def test_low_ocr_review_aggregates_related_issue_indices(self):
        cad = part()
        cad["source"] = {"kind": "scan", "calibrated": True}
        for d in cad["views"][0]["dimensions"]:
            d["confidence"] = 0.98
        cad["views"][0]["dimensions"][0].update(text="Ø9", value=9, alternative="Ø8")
        result = check(part(), cad)
        self.assertEqual(len(result["review_items"]), 1)
        item = result["review_items"][0]
        self.assertEqual(item["issue_indices"], [0])
        self.assertIn("Ø9", item["feedback"])
        self.assertIn("Ø8", item["feedback"])

    def test_scan_feedback_mentions_reference_and_handwritten_value(self):
        cad = part()
        cad["source"] = {"kind": "scan", "calibrated": True}
        for d in cad["views"][0]["dimensions"]:
            d["confidence"] = 0.98
        cad["views"][0]["dimensions"][0].update(text="Ø9", value=9)
        row = check(part(), cad)["deductions"][0]
        self.assertIn("参考", row["feedback"])
        self.assertIn("8", row["feedback"])
        self.assertIn("9", row["feedback"])
        self.assertNotIn("文字替换", row["feedback"])
