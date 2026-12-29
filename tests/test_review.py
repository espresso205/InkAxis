"""End-to-end checks, including independent DXF vs real NX snapshots."""

import json
from pathlib import Path
import os
import tempfile
from unittest import TestCase, skipUnless
from zipfile import ZipFile

from inkaxis.__main__ import batch, pair
from inkaxis.evaluation import evaluate, read
from inkaxis.geometry import disk_iou
from inkaxis.nx75.api import convert, verify
from inkaxis.nx75.reader import read_package

EX = Path(__file__).resolve().parents[1] / "examples"


def answer():
    return read(EX / "answer.dxf", json.loads((EX / "drawing.json").read_bytes()))


class Review(TestCase):
    def test_disk_iou(self):
        self.assertEqual(disk_iou(1, 1, 0), 1)
        self.assertEqual(disk_iou(1, 2, 0), 0.25)
        self.assertEqual(disk_iou(1, 1, 2), 0)
        self.assertAlmostEqual(disk_iou(1, 1, 1), 0.24300979, 7)
        self.assertAlmostEqual(disk_iou(4, 4.5, 2), disk_iou(4.5, 4, 2))

    def test_new_nx_plate(self):
        r = evaluate(answer(), read(EX / "nx-good.json"))
        self.assertEqual(r["status"], "review")
        self.assertEqual(r["circles"]["in_tolerance"], 6)
        self.assertGreater(r["circles"]["mean_iou"], 0.999)
        self.assertEqual(r["dimensions"]["metrics"]["matched_count"], 13)
        self.assertEqual(r["dimensions"]["metrics"]["correct"], 14)
        self.assertEqual(r["dimensions"]["metrics"]["pending"], 0)
        self.assertFalse(r["manufacturing_release"])
        self.assertIsNone(r["rubric"]["final"])

    def test_changed_model(self):
        r = evaluate(answer(), read(EX / "nx-bad.json"))
        self.assertEqual(r["nx"]["status"], "mechanical_checks_passed")
        self.assertEqual(r["status"], "differences")
        self.assertAlmostEqual(r["circles"]["f1"], 8 / 11)
        self.assertEqual(r["circles"]["in_tolerance"], 4)
        issues = {i["code"]: i for i in r["issues"]}
        self.assertEqual(issues["missing_circle"]["expected"]["center"], [66, 22])
        self.assertAlmostEqual(issues["circle_center_error"]["error_mm"], 2, delta=0.01)
        self.assertAlmostEqual(issues["circle_diameter_error"]["error_mm"], 1, delta=0.01)
        self.assertEqual(issues["dimension_quantity_mismatch"]["actual"], 3)
        self.assertLess(r["circles"]["mean_iou"], 0.76)
        self.assertEqual(issues["cross_view_review"]["severity"], "review")

    def test_text_only_changes(self):
        r = evaluate(answer(), read(EX / "labels.dxf", dict(views=[dict(id="face")], scale=1)))
        self.assertEqual(r["geometry"]["score"], 100)
        self.assertEqual(
            set(i["code"] for i in r["issues"]),
            {"dimension_quantity_mismatch", "dimension_measurement_mismatch", "missing_obligation"},
        )

    def test_classes(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            summary = batch(EX / "class.json", d)
            self.assertEqual(summary, dict(total=7, counts=dict(differences=4, consistent=1, review=2)))
            self.assertTrue((d / "01/review.html").is_file())
            self.assertIn("共7份", (d / "index.html").read_text(encoding="utf8"))
            self.assertIsNone(json.loads((d / "05/report.json").read_bytes())["dimensions"]["score"])

    def test_invalid_stays_in_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            spec = d / "input.json"
            spec.write_text(
                json.dumps(
                    [
                        dict(reference="none", candidate="none"),
                        dict(reference=str(EX / "bracket.json"), candidate=str(EX / "homework.json")),
                    ]
                )
            )
            self.assertEqual(batch(spec, d)["counts"], dict(rejected=1, differences=1))

    def test_report_escapes_untrusted_strings(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            pair(EX / "bracket.json", EX / "homework.json", d, {}, "</script><img src=x>")
            txt = (d / "review.html").read_text(encoding="utf8")
            self.assertNotIn("</script><img", txt)
            self.assertIn(r"\u003c/script\u003e", txt)

    def test_exercise_results(self):
        r = evaluate(read(EX / "bracket.json"), read(EX / "homework.json"))
        self.assertEqual(
            {i["code"] for i in r["issues"]},
            {
                "projection_alignment",
                "wrong_line_type",
                "missing_line",
                "duplicate_dimension",
                "closed_dimension_chain",
                "missing_obligation",
                "dimension_value_mismatch",
            },
        )
        self.assertGreaterEqual(r["rubric"]["pending"], 35)
        self.assertEqual(len([i for i in r["issues"] if i.get("field") == "depth"]), 1)

    def test_unknown_scale_is_not_zero(self):
        candidate = read(EX / "answer.dxf")
        res = evaluate(answer(), candidate)
        self.assertEqual(res["status"], "unscorable")
        self.assertIsNone(res["circles"]["mean_iou"])
        self.assertIsNone(res["dimensions"]["score"])
        self.assertEqual(res["rubric"]["pending"], 100)

    def test_existing_folder_untouched(self):
        with tempfile.TemporaryDirectory() as dest:
            with self.assertRaises(FileExistsError):
                convert("does-not-exist.step", dest)

    def test_reject_same_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                pair(EX / "bracket.json", EX / "bracket.json", tmp, {})

    def test_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            m = dict(
                schema="step-drawing/1",
                recipe="nx75-gb-20261218-r10",
                source_sha256="0" * 64,
                files={"../other": {}},
            )
            (d / "manifest.json").write_text(json.dumps(m))
            with self.assertRaisesRegex(ValueError, "Invalid artifact"):
                verify(d)


@skipUnless(os.getenv("INKAXIS_R10"), "provide the R10 archive to run these offline tests")
class Real(TestCase):
    def test_all_replay_and_corruption(self):
        with tempfile.TemporaryDirectory() as temp, ZipFile(os.environ["INKAXIS_R10"]) as z:
            folders = set()
            for s in z.namelist():
                path = Path(s)
                if s.endswith("/") or len(path.parts) != 3:
                    continue
                d = Path(temp) / path.parent.name
                if not d.resolve().is_relative_to(Path(temp).resolve()):
                    raise ValueError(s)
                d.mkdir(exist_ok=True)
                (d / path.name).write_bytes(z.read(s))
                if path.name == "manifest.json":
                    folders.add(d)
            self.assertEqual(len(folders), 22)
            self.assertEqual(sum(verify(p)["review"] == "mechanical_checks_passed" for p in folders), 15)
            sample = Path(temp) / "part_16"
            doc = read_package(
                sample, layout={"views": [{"id": "IX75_TOP"}, {"id": "IX75_FRONT"}, {"id": "IX75_LEFT"}]}
            )
            self.assertEqual(sum(len(v["circles"]) for v in doc["views"]), 14)
            self.assertEqual(sum(len(v["dimensions"]) for v in doc["views"]), 30)
            self.assertEqual(doc["nx"]["status"], "mechanical_checks_passed")
            self.assertEqual(read_package(Path(temp) / "part_09")["nx"]["feature_status"]["missing"], 27)
            with self.assertRaisesRegex(ValueError, "identity"):
                verify(sample, sample / "drawing.dxf")
            with (sample / "drawing.dxf").open("ab") as fp:
                fp.write(b"!")
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                read_package(sample)
