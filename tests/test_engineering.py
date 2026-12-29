import importlib.util
import tempfile
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch

available = importlib.util.find_spec("cv2") and importlib.util.find_spec("rapidocr_onnxruntime")


@skipUnless(available, "install studio")
class EngineeringOCR(TestCase):
    def test_tolerance_and_symbols(self):
        from inkaxis.engineering_ocr import parse

        for s, kind in [
            ("M8×1.25-6H", "thread"),
            ("Ra3.2", "roughness"),
            ("45°", "angle"),
            ("Φ6通", "diameter"),
            ("R3", "radius"),
            ("C1", "chamfer"),
            ("2×45°", "chamfer"),
        ]:
            self.assertEqual(parse(s)["kind"], kind)
        self.assertEqual(parse("4xØ12深7")["quantity"], 4)
        self.assertEqual(parse("4xØ12深7")["value"], 12)
        self.assertEqual(parse("Ø25H7/g6")["fit"], "H7/g6")
        self.assertEqual(parse("25±0.1")["lower"], -0.1)
        self.assertEqual(parse("8+0.2/-0.1")["upper"], 0.2)
        self.assertEqual(parse("022")["kind"], "note")
        self.assertEqual(parse("25±0.1")["raw"], "25±0.1")

    def test_absent_model(self):
        import numpy as np
        from inkaxis.engineering_ocr import refine

        word = dict(method="ppocr", text="Ø10", confidence=0.92, box=[0, 0, 60, 30])
        with patch.dict("os.environ", {"INKAXIS_EDOCR": "missing_test_model.onnx"}):
            results = refine(np.zeros((30, 60, 3), dtype="uint8"), [word], printed=True)
            self.assertEqual(results[0]["text"], "Ø10")
            self.assertEqual(results[0]["reading"]["value"], 10)

    def test_protected_hand_and_conflict(self):
        import numpy as np
        from inkaxis.engineering_ocr import refine

        crop = np.zeros((25, 50, 3), dtype="uint8")
        words = [
            dict(method=kind, text="Ø12", confidence=0.95, box=[0, 0, 48, 22])
            for kind in ["hand-digits", "ppocr"]
        ]
        with (
            patch("inkaxis.engineering_ocr.model_path") as path,
            patch("inkaxis.engineering_ocr.read_line", return_value=("Ø17", 0.99)),
        ):
            path.return_value.is_file.return_value = True
            rows = refine(crop, words)
            self.assertEqual(rows[0]["text"], "Ø12")
            self.assertEqual(rows[1]["raw"], "Ø12")
            self.assertLess(rows[1]["confidence"], 0.8)

    def test_real_model_and_notes(self):
        from inkaxis.engineering_ocr import model_path, read_line
        from PIL import Image, ImageDraw, ImageFont
        import numpy as np
        from inkaxis.scan import scan
        import ezdxf

        face = Path("C:/Windows/Fonts/arial.ttf")
        if not face.exists() or not model_path().is_file():
            self.skipTest("needs local eDOCr2 and Arial")
        image = Image.new("L", (96, 46), 255)
        ImageDraw.Draw(image).text((2, -3), "Ø22", font=ImageFont.truetype(str(face), 40), fill=0)
        self.assertEqual(read_line(np.array(image))[0], "Ø22")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            image = Image.new("L", (480, 300), 255)
            ImageDraw.Draw(image).text(
                (95, 92), "M8x1.25", font=ImageFont.truetype(str(face), 40), fill=0
            )
            image.rotate(90, expand=True).save(folder / "m.png")
            data = scan(folder / "m.png", folder, layout=dict(ocr_mode="print"))
            self.assertTrue(data["source"]["photo"]["engineering_reads"] >= 1)
            self.assertEqual(data["views"][0]["notes"][0]["reading"]["kind"], "thread")
            self.assertEqual(len(ezdxf.readfile(folder / "drawing.dxf").modelspace().query("TEXT")), 1)
