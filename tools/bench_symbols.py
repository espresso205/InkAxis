"""Full-page read and position matching on printed dimension sheets."""

import argparse
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from inkaxis.recognition import _rapid, recognize, _engine
from inkaxis.engineering_ocr import parse
from inkaxis.nx75.storage import atomic_json

TEXTS = [
    "Ø12",
    "Ø22",
    "100",
    "60",
    "25±0.1",
    "R5",
    "M8x1.25",
    "Ø40H7",
    "2xØ10",
    "45°",
    "Ra3.2",
    "Ø25H7/g6",
]


def sheet(face):
    img = Image.new("RGB", (1400, 600), "white")
    font = ImageFont.truetype(face, 40)
    pen = ImageDraw.Draw(img)
    for i, text in enumerate(TEXTS):
        point = 70 + i % 4 * 320, 75 + i // 4 * 160
        pen.text(point, text, font=font, fill="black")
    return img


def check(image, rotated=False):
    def arrange(words):
        out = {}
        for word in words:
            x, y, u, v = word["box"]
            a, b = (x + u) / 2, (y + v) / 2
            if rotated:
                a, b = 1400 - b, a
            out.setdefault(int(b // 160) * 4 + int(a // 320), []).append(word["text"])
        return ["".join(out.get(i, [])) for i in range(len(TEXTS))]

    general = arrange(_rapid(image))
    native, _ = _engine()(image)
    assisted = arrange(
        [
            dict(box=[*np.min(poly, axis=0), *np.max(poly, axis=0)], text=s)
            for poly, s, conf in (native or [])
        ]
    )
    fused = arrange(recognize(image, mode="print"))

    def score(seq):
        return sum(parse(x)["normalized"] == parse(y)["normalized"] for x, y in zip(TEXTS, seq))

    return dict(
        reference=TEXTS,
        rapid=general,
        rapid_cls=assisted,
        rapid_cls_ok=score(assisted),
        combined=fused,
        rapid_ok=score(general),
        combined_ok=score(fused),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("dest", type=Path)
    parser.add_argument("--fonts", type=Path, default=Path("C:/Windows/Fonts"))
    args = parser.parse_args()
    args.dest.mkdir(exist_ok=True, parents=True)
    results = []
    for font in ["arial", "times", "consola"]:
        for angle in [0, 90]:
            image = sheet(str(args.fonts / (font + ".ttf"))).rotate(angle, expand=True)
            image.save(args.dest / f"{font}-{angle}.png")
            results.append(dict(font=font, angle=angle, **check(np.array(image), bool(angle))))
    data = dict(
        total=len(results) * len(TEXTS),
        rapid=sum(i["rapid_ok"] for i in results),
        rapid_cls=sum(i["rapid_cls_ok"] for i in results),
        combined=sum(i["combined_ok"] for i in results),
    )
    print(data)
    atomic_json(args.dest / "result.json", dict(**data, cases=results))
