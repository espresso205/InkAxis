"""End-to-end camera, native evidence, command bridge, and mobile contract checks."""

import importlib.util
from pathlib import Path
import json
from unittest import TestCase, skipUnless
from unittest.mock import patch
from tempfile import TemporaryDirectory
import ezdxf

from inkaxis import pipeline
from inkaxis.__main__ import pair
from inkaxis.constraints import from_drawing
from inkaxis.evaluation import read, evaluate
from inkaxis.nx75.storage import atomic_json, digest

EX = Path(__file__).resolve().parents[1] / "examples"
STUDIO = all(importlib.util.find_spec(k) for k in ("cv2", "fastapi", "httpx", "rapidocr_onnxruntime"))


class Contract(TestCase):
    def test_extent_tangent(self):
        view = dict(
            id="front",
            curves=[],
            circles=[
                dict(id="rim", center=[5, 5], diameter=10),
                dict(id="inner", center=[5, 5], diameter=6),
            ],
            dimensions=[
                dict(
                    id="D",
                    axis="y",
                    kind="linear",
                    points=[[0, 0], [0, 10]],
                    binding=dict(type="extent"),
                )
            ],
        )
        links = from_drawing({"views": [view]})
        self.assertEqual(links["dimensions"][0]["entity_ids"], ["rim"])
        self.assertEqual(links["entities"][0]["annotation_ids"], ["D"])
        self.assertEqual(links["entities"][1]["annotation_ids"], [])

    def test_connector_is_repeatable_and_preserves_local_source(self):
        from tools.connect_pipeline import connect
        from inkaxis.nx75 import NX_RECIPE

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            cad = root / "cad_pipeline"
            cad.mkdir()
            (cad / "__init__.py").write_text("NX_RECIPE=" + repr(NX_RECIPE))
            (cad / "batch.py").write_bytes(
                b"def worker(args, timeout, recipe=RECIPE):\r\n    return 17\r\n"
            )
            cli = root / "pipeline.py"
            cli.write_text("def main(argv=None):\n    return 17\n")
            connect(root)
            connect(root)
            self.assertEqual(cli.read_text().count("dispatch(Path"), 1)
            self.assertTrue((cad / "batch.py").read_bytes().endswith(b"return 17\r\n"))
            self.assertEqual(
                json.loads((root / ".pipeline/inkaxis.json").read_bytes())["recipe"], NX_RECIPE
            )
            (cad / "inkaxis_adapter.py").write_text("# user edit")
            with self.assertRaises(ValueError):
                connect(root)

    @skipUnless(importlib.util.find_spec("OCP"), "projection dependencies")
    def test_fallback_and_tampering(self):
        from tools.make_plate import build

        with (
            TemporaryDirectory() as tmp,
            patch.object(pipeline.api, "convert", side_effect=RuntimeError("NX unavailable")),
        ):
            folder = Path(tmp)
            build(folder, False)
            p = folder / "plate.step"
            out = folder / "result"
            with self.assertRaises(RuntimeError):
                pipeline.convert(p, out, engine="nx75", home=tmp)
            m = pipeline.convert(p, out, home=tmp)
            self.assertIn("NX unavailable", m["fallback"])
            self.assertEqual(read(out)["source"]["kind"], "step_hlr")
            self.assertEqual(m["dimensions"], m["verified_dxf_dimensions"])
            with self.assertRaises(FileExistsError):
                pipeline.convert(p, out)
            with self.assertRaises(ValueError):
                pipeline.verify(out, EX / "hand-answer.json")
            q = out / "constraints.json"
            graph = json.loads(q.read_bytes())
            graph["dimensions"][0]["entity_ids"] = ["unrelated"]
            atomic_json(q, graph)
            m["files"][q.name] = dict(sha256=digest(q), bytes=q.stat().st_size)
            atomic_json(out / "manifest.json", m)
            with self.assertRaises(ValueError):
                pipeline.verify(out, p)

    def test_same_inputs_dont_grade(self):
        with TemporaryDirectory() as tmp:
            copy = Path(tmp) / "duplicate.json"
            original = EX / "hand-answer.json"
            copy.write_bytes(original.read_bytes())
            self.assertIsNone(pair(original, copy, Path(tmp) / "out", {})["score"])


@skipUnless(STUDIO, "studio dependencies")
class Studio(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name)

    def test_photo_to_editable_cad(self):
        from inkaxis.scan import scan

        photo = EX / "hand-correct.jpg"
        d = scan(photo, self.out)
        self.assertTrue(d["source"]["photo"]["perspective"])
        self.assertEqual(d["units"], "mm")
        self.assertEqual(d["source"]["cad_entities"], 12)
        self.assertEqual(len(d["views"][0]["circles"]), 3)
        doc = ezdxf.readfile(self.out / "drawing.dxf")
        self.assertEqual(len(doc.modelspace().query("DIMENSION")), 5)
        self.assertEqual(len(doc.modelspace().query("CIRCLE")), 3)
        self.assertTrue(all(e.has_xdata("INKAXIS") for e in doc.modelspace()))
        self.assertEqual(json.loads((self.out / "constraints.json").read_bytes())["counts"]["linked"], 5)
        self.assertEqual(
            evaluate(read(EX / "hand-answer.json"), read(self.out), tolerance=0.75, dim_tolerance=0.45)[
                "score"
            ],
            100,
        )
        roundtrip = read(
            self.out / "drawing.dxf", {"scale": 1, "views": [{"id": "main", "role": "front"}]}
        )
        self.assertEqual(
            evaluate(read(EX / "hand-answer.json"), roundtrip, tolerance=0.75, dim_tolerance=0.45)[
                "score"
            ],
            100,
        )

    def test_fault_corrected_reading_and_report(self):
        src = EX / "hand-fault.jpg"
        ref = EX / "hand-answer.dxf"
        results = pair(ref, src, self.out, {})
        self.assertTrue(80 < results["score"] < 95)
        report = json.loads((self.out / "report.json").read_bytes())
        items = report["grade"]["deductions"]
        self.assertEqual(len(items), 2)
        for phrase in ["Ø22改成Ø20", "向左移3mm", "12mm改为10mm", "右下"]:
            self.assertIn(phrase, str(items))
        self.assertIn("data:image/jpeg;base64,", (self.out / "review.html").read_text(encoding="utf8"))
        updated = pair(ref, src, self.out / "edited", dict(edits={"T003": "Ø20"}))
        self.assertGreater(updated["score"], results["score"])
        self.assertLess(updated["score"], 100)
        self.assertEqual(
            json.loads((self.out / "edited/ocr.json").read_bytes())["words"][2]["original"], "Ø22"
        )

    def test_scale_gates_and_manual_calibration(self):
        from inkaxis.scan import scan

        with patch("inkaxis.scan.recognize", return_value=[]):
            parsed = scan(EX / "hand-correct.jpg", self.out)
            self.assertFalse(parsed["source"]["calibrated"])
            self.assertEqual(ezdxf.readfile(self.out / "drawing.dxf").units, 0)
            self.assertIsNone(evaluate(read(EX / "hand-answer.json"), parsed)["score"])
            parsed = scan(EX / "hand-correct.jpg", self.out / "s", layout={"width_mm": 100})
            self.assertTrue(parsed["source"]["calibrated"])
            self.assertEqual(parsed["source"]["calibration"]["method"], "width")

    def test_local_api(self):
        from fastapi.testclient import TestClient
        from inkaxis.studio import application

        with TestClient(application(self.out)) as c:
            self.assertIn("拍照批改", c.get("/").text)
            self.assertEqual(c.post("/api/process").status_code, 403)
            c.headers.update({"X-InkAxis": "1"})
            self.assertEqual(
                c.post("/api/process", files={"source": ("foo.py", b"empty")}).status_code, 422
            )
            data = c.post(
                "/api/process",
                files={
                    "source": ("../../abc.png", (EX / "hand-correct.jpg").read_bytes()),
                    "answer": ("answer.json", (EX / "hand-answer.json").read_bytes()),
                },
            ).json()
            self.assertEqual(data["score"], 100)
            self.assertIn("尺寸追溯", c.get(data["files"]["bindings.html"]).text)
            self.assertEqual(c.get("/api/files/" + data["job"] + "/work.png").status_code, 404)
            self.assertEqual(c.get("/api/files/123/report.json").status_code, 404)
            self.assertTrue(c.get(data["files"]["drawing.dxf"]).content)
