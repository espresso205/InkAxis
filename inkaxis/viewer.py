"""Standalone, searchable dimension witness explorer."""

import base64
import json
from pathlib import Path

from .pipeline import bindings
from .nx75.storage import atomic_json


def write_bindings(source, output):
    folder = Path(source)
    target = Path(output)
    target.mkdir(parents=True, exist_ok=True)
    graph = bindings(folder)
    dest = target / "constraints.json"
    if folder.resolve() != target.resolve() or not dest.exists():
        atomic_json(dest, graph)
    photos = []
    if "faces" in graph:
        photos = [f.read_bytes() for f in sorted(folder.glob("sheet-*.png"))]
    elif (folder / "drawing.pdf").is_file():
        import pymupdf

        with pymupdf.open(folder / "drawing.pdf") as doc:
            photos = [p.get_pixmap(matrix=pymupdf.Matrix(1.6, 1.6)).tobytes("png") for p in doc]
    elif (folder / "preview.jpg").is_file():
        photos = [(folder / "preview.jpg").read_bytes()]
    labels = []
    if folder.is_dir() and (folder / "drawing.json").exists():
        data = json.loads((folder / "drawing.json").read_bytes())
        sheet = data.get("sheet", {})
        for v in data["views"]:
            for d in v["dimensions"]:
                if "pixel_box" in d:
                    x, y, u, t = d["pixel_box"]
                    W, H = data["source"]["size"]
                    box = [x / W, y / H, (u - x) / W, (t - y) / H]
                elif "text_position" in d and "box" in v and "width" in sheet and "height" in sheet:
                    x, y = d["text_position"]
                    left, bottom = v["box"][:2]
                    box = [
                        (left + x * v.get("scale", 1)) / sheet["width"] - 0.017,
                        1 - (bottom + y * v.get("scale", 1)) / sheet["height"] - 0.015,
                        0.034,
                        0.03,
                    ]
                else:
                    continue
                labels.append({"id": d["id"], "rect": box, "page": 1})
    for d in graph["dimensions"]:
        for mark in d.get("sheet_marks", []):
            labels.append({"id": d["id"], "rect": mark["rect"], "page": mark.get("page", 1)})
    packet = (
        json.dumps(
            dict(
                graph=graph,
                marks=labels,
                imgs=[
                    "data:image/"
                    + ("png" if raw.startswith(b"\x89") else "jpeg")
                    + ";base64,"
                    + base64.b64encode(raw).decode()
                    for raw in photos
                ],
            ),
            ensure_ascii=False,
            allow_nan=False,
        )
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("&", r"\u0026")
    )
    template = Path(__file__).with_name("bindings.html").read_text(encoding="utf8")
    (target / "bindings.html").write_text(template.replace("__PACKET__", packet), encoding="utf8")
    return graph
