"""Physical dimensions, visibility, vector outputs and regenerated CAD bindings."""

import hashlib
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

import ezdxf
import pymupdf

from inkaxis.dimensions import compare_dimensions
from inkaxis.geometry import compare_geometry
from inkaxis.io2d import load_drawing
from inkaxis.orthographic import convert_step


@unittest.skipUnless(importlib.util.find_spec("OCP"), "requires cadquery-ocp-novtk")
class StepProjectionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer

        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        body = BRepPrimAPI_MakeBox(gp_Pnt(-20, 4, 30), 100, 60, 12).Shape()
        for x, y, diam in [(5, 20, 8), (55, 20, 8), (15, 48, 16)]:
            axis = gp_Ax2(gp_Pnt(x, y, 29), gp_Dir(0, 0, 1))
            body = BRepAlgoAPI_Cut(body, BRepPrimAPI_MakeCylinder(axis, diam / 2, 14).Shape()).Shape()
        writer = STEPControl_Writer()
        writer.Transfer(body, STEPControl_AsIs)
        original = cls.root / "plate.step"
        if writer.Write(str(original)) != IFSelect_RetDone:
            raise RuntimeError("STEP fixture could not be written")
        cls.step = cls.root / "三孔板.stp"
        original.rename(cls.step)
        cls.out = cls.root / "制图"
        cls.manifest = convert_step(cls.step, cls.out, title="三孔板")
        cls.data = load_drawing(cls.out / "drawing.json")

    def test_manifest_binds_files(self):
        m = json.loads((self.out / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(m, self.manifest)
        self.assertEqual(m["dimensions"], m["verified_dxf_dimensions"])
        self.assertEqual(m["source_sha256"], hashlib.sha256(self.step.read_bytes()).hexdigest())
        for filename in ("drawing.pdf", "drawing.dxf", "drawing.json"):
            self.assertEqual(
                m["files"][filename]["sha256"],
                hashlib.sha256((self.out / filename).read_bytes()).hexdigest(),
            )
        self.assertFalse((self.out / "nx-check.json").exists())

    def test_visibility_and_orientation(self):
        f, t, l = self.data["views"]
        self.assertEqual([v["role"] for v in (f, t, l)], ["front", "top", "left"])
        self.assertEqual(len(t["circles"]), 3)
        self.assertEqual(sorted(c["diameter"] for c in t["circles"]), [8, 8, 16])
        self.assertEqual(sorted(c["center"] for c in t["circles"]), [[25, 16], [35, 44], [75, 16]])
        self.assertEqual(len([e for e in f["curves"] if e["layer"] == "hidden"]), 6)
        self.assertEqual(len([e for e in l["curves"] if e["layer"] == "hidden"]), 4)
        self.assertEqual(f["box"][0], t["box"][0])
        self.assertLess(t["box"][3], f["box"][1])
        self.assertLess(f["box"][2], l["box"][0])

    def test_measurement_bindings(self):
        dimensions = [d for v in self.data["views"] for d in v["dimensions"]]
        self.assertTrue({12, 60, 100}.issubset({d["value"] for d in dimensions}))
        self.assertTrue(all(d["points"] and d["measured"] == d["value"] for d in dimensions))
        dia = [d for d in dimensions if d["kind"] == "diameter" and d["value"] == 8]
        self.assertEqual(len(dia), 1)
        self.assertEqual(len(dia[0]["targets"]), 2)
        self.assertEqual(dia[0]["quantity"], 2)
        dxf = ezdxf.readfile(self.out / "drawing.dxf")
        self.assertFalse(dxf.audit().has_errors)
        dims = list(dxf.modelspace().query("DIMENSION"))
        self.assertEqual(len(dims), len(dimensions))
        for d in dimensions:
            entity = dxf.entitydb[d["dxf_handle"]]
            self.assertEqual(entity.get_xdata("INKAXIS")[1].value, d["id"])
            self.assertAlmostEqual(
                entity.get_measurement() / self.data["sheet"]["scale"], d["value"], places=5
            )
            self.assertTrue(entity.get_geometry_block())
        restored = load_drawing(self.out / "drawing.dxf", layout=self.manifest["layout"])
        self.assertEqual(sum(len(v["dimensions"]) for v in restored["views"]), len(dimensions))
        self.assertEqual(sum(len(v["circles"]) for v in restored["views"]), 3)
        g = compare_geometry(self.data, restored)
        self.assertEqual(g["score"], 100)
        self.assertEqual(compare_dimensions(self.data, restored, g)["score"], 100)

    def test_pdf_is_vector_and_printable(self):
        with pymupdf.open(self.out / "drawing.pdf") as pdf:
            page = pdf[0]
            self.assertEqual(len(pdf), 1)
            self.assertFalse(page.get_images())
            self.assertIn("三孔板", page.get_text())
            self.assertIn("Ø8", page.get_text())
            self.assertAlmostEqual(page.rect.width * 25.4 / 72, 420, places=2)
            self.assertGreater(len(page.get_drawings()), 20)
            self.assertTrue(any(d["dashes"].replace(" ", "") != "[]0" for d in page.get_drawings()))

    def test_invalid_file_never_publishes_results(self):
        path = self.root / "invalid.step"
        path.write_bytes(b"not a STEP model")
        with self.assertRaises(ValueError):
            convert_step(path, self.root / "bad")
        self.assertFalse((self.root / "bad" / "manifest.json").exists())

    def test_pdf_readback_is_geometry_only(self):
        restored = load_drawing(self.out / "drawing.pdf", layout=self.manifest["pdf_layout"])
        self.assertFalse(restored["dimensions_readable"])
        self.assertEqual(compare_geometry(self.data, restored)["score"], 100)

    def test_no_mixing_with_native_workflow(self):
        folder = self.root / "native"
        folder.mkdir()
        (folder / "nx-check.json").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "NX"):
            convert_step(self.step, folder)
        self.assertEqual([p.name for p in folder.iterdir()], ["nx-check.json"])

    def test_polygonal_fallback_retains_visibility_and_requests_review(self):
        from unittest.mock import patch

        from inkaxis import _ortho_project

        project = _ortho_project._project

        def force_fallback(body, frame, polygonal, deflection):
            if not polygonal:
                raise RuntimeError("exercise mesh fallback")
            return project(body, frame, polygonal, deflection)

        with patch.object(_ortho_project, "_project", side_effect=force_fallback):
            m = convert_step(self.step, self.root / "mesh")
        self.assertTrue(all(v["hlr"] == "polygonal" for v in m["views"]))
        self.assertEqual(m["status"], "review")
        self.assertGreaterEqual(len(m["warnings"]), 3)


@unittest.skipUnless(
    importlib.util.find_spec("OCP") and os.getenv("INKAXIS_STEP_DIR"),
    "set INKAXIS_STEP_DIR to the local STEP corpus",
)
class StepCorpusTest(unittest.TestCase):
    def test_all_steps_round_trip(self):
        root = Path(os.environ["INKAXIS_STEP_DIR"])
        inputs = sorted(p for p in root.iterdir() if p.suffix.lower() in {".step", ".stp"})
        self.assertTrue(inputs)
        for path in inputs:
            with self.subTest(file=path.name), tempfile.TemporaryDirectory() as folder:
                out = Path(folder)
                m = convert_step(path, out, title=path.stem)
                self.assertEqual(len(m["views"]), 3)
                self.assertEqual(m["dimensions"], m["verified_dxf_dimensions"])
                source = load_drawing(out / "drawing.json")
                restored = load_drawing(out / "drawing.dxf", layout=m["layout"])
                g = compare_geometry(source, restored)
                self.assertEqual(g["score"], 100)
                self.assertEqual(compare_dimensions(source, restored, g)["score"], 100)
