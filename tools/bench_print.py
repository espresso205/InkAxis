"""Compare OCR on identical, independently labelled dimension crops from NX drawing packages."""

import argparse
from pathlib import Path
import cv2
import numpy as np

from inkaxis.constraints import read_native
from inkaxis.engineering_ocr import read_line, parse
from inkaxis.recognition import _engine
from inkaxis.nx75.storage import atomic_json


def crops(pack):
    graph = read_native(pack)
    cache = {}
    for d in graph["dimensions"]:
        if d["kind"] not in ("HorizontalDimension", "VerticalDimension"):
            continue
        if not d.get("sheet_marks"):
            continue
        mark = d["sheet_marks"][0]
        page = mark.get("page", 1)
        if page not in cache:
            cache[page] = cv2.imdecode(
                np.frombuffer((pack / f"sheet-{page}.png").read_bytes(), np.uint8), cv2.IMREAD_COLOR
            )
        img = cache[page]
        H, W = img.shape[:2]
        x, y, w, h = [round(k * s) for k, s in zip(mark["rect"], (W, H, W, H))]
        tile = img[max(0, y) : y + h, max(0, x) : x + w].copy()
        if d["kind"] == "VerticalDimension":
            tile = cv2.rotate(tile, cv2.ROTATE_90_CLOCKWISE)
        yield d, tile


def match(text, target):
    s = parse(text)
    return s["kind"] == "linear" and not s.get("fit") and abs(s["value"] - target) < 0.005


def run(root, dest):
    rows = []
    for folder in sorted(root.glob("real-*")):
        if not (folder / "manifest.json").is_file():
            continue
        for d, tile in crops(folder):
            rapid, _ = _engine()(tile, use_det=False, use_cls=False)
            general = rapid[0][0] if rapid else ""
            special, confidence = read_line(tile)
            target = d["values"][0]["value"]
            rows.append(
                dict(
                    source=folder.name,
                    dimension=d["id"],
                    expected=target,
                    rapid=general,
                    edocr=special,
                    rapid_ok=match(general, target),
                    edocr_ok=match(special, target),
                    confidence=confidence,
                )
            )
    data = dict(
        scope="已知文字框和方向，核对NX水平与垂直尺寸的数值。",
        crops=len(rows),
        rapid=sum(i["rapid_ok"] for i in rows),
        edocr=sum(i["edocr_ok"] for i in rows),
    )
    print(data)
    atomic_json(dest, dict(**data, items=rows))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("dest", type=Path)
    a = p.parse_args()
    run(a.root, a.dest)
