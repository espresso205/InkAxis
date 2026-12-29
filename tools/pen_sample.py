"""Controlled camera fixture with held-out handwritten digits. No lookup during grading."""

import argparse
from pathlib import Path

import cv2
import numpy as np


def sample(folder, digits, seed=51, *, photo=False, fault=False):
    folder = Path(folder)
    folder.mkdir(exist_ok=True, parents=True)
    data = np.load(digits, allow_pickle=False)
    rng = np.random.default_rng(seed)
    rows = data["x_test"]
    labels = data["y_test"]
    im = np.full((1060, 1550), 247, np.uint8)

    def path(pts, thick=4):
        trace = []
        for (x, y), (u, v) in zip(pts, pts[1:]):
            t = np.linspace(0, 1, 2 + int(np.hypot(x - u, y - v) / 18))[:, None]
            xy = (1 - t) * np.array([x, y]) + t * np.array([u, v])
            trace.extend(xy + rng.normal(0, 0.9, xy.shape))
        cv2.polylines(im, [np.int32(trace)], False, 46, thick, cv2.LINE_AA)

    def circle(x, y, r, thick=4):
        t = np.linspace(0, 2 * np.pi, 65)
        path(list(zip(x + r * np.cos(t), y + r * np.sin(t))), thick)

    def mark(x, y, text):
        for i, ch in enumerate(text):
            u = x + 38 * i
            if ch == "Ø":
                circle(u + 16, y + 22, 15, 3)
                path([(u + 5, y + 44), (u + 27, y)], 3)
                continue
            tile = rows[rng.choice(np.flatnonzero(labels == int(ch)))]
            yy, xx = np.where(tile > 50)
            tile = tile[yy.min() : yy.max() + 1, xx.min() : xx.max() + 1]
            w = min(31, max(9, round(40 * tile.shape[1] / tile.shape[0])))
            glyph = cv2.resize(tile, (w, 41), interpolation=cv2.INTER_CUBIC)
            u += int((32 - w) / 2)
            v = y + int(rng.integers(-2, 3))
            im[v : v + 41, u : u + w] = np.minimum(
                im[v : v + 41, u : u + w], 247 - (glyph * 0.81).astype("uint8")
            )

    path([(300, 240), (1300, 240), (1300, 840), (300, 840), (300, 240)], 5)
    for x, y, d in [(500, 440, 12), (800, 540, 20), (1130 if fault else 1100, 640, 12 if fault else 10)]:
        circle(x, y, d * 5)
    for x in (300, 1300):
        path([(x, 226), (x, 106)], 2)
    path([(300, 135), (1300, 135)], 2)
    for x, h in [(300, 1), (1300, -1)]:
        path([(x + 21 * h, 129), (x, 135), (x + 21 * h, 141)], 2)
    mark(745, 65, "100")
    for y in (240, 840):
        path([(287, y), (130, y)], 2)
    path([(160, 240), (160, 840)], 2)
    for y, h in [(240, 1), (840, -1)]:
        path([(154, y + h * 22), (160, y), (166, y + h * 22)], 2)
    mark(56, 518, "60")
    mark(557, 318, "Ø12")
    mark(871, 405, "Ø22" if fault else "Ø20")
    mark(1184, 670, "Ø12" if fault else "Ø10")
    path([(543, 397), (570, 373), (661, 373)], 2)
    path([(871, 469), (887, 454), (979, 454)], 2)
    path([(1154 if fault else 1135, 695 if fault else 676), (1171, 727), (1296, 727)], 2)
    if photo:
        target = np.float32([[100, 110], [1630, 26], [1680, 1120], [64, 1200]])
        if seed != 51:
            target += rng.uniform(-32, 32, (4, 2)).astype(np.float32)
        matrix = cv2.getPerspectiveTransform(
            np.float32([[0, 0], [1549, 0], [1549, 1059], [0, 1059]]), target
        )
        im = cv2.warpPerspective(im, matrix, (1760, 1260), borderValue=83)
    im = np.clip(im.astype(float) + rng.normal(0, 1.5, im.shape), 0, 255).astype("uint8")
    filename = ("fault" if fault else "correct") + ("-photo" if photo else "") + ".jpg"
    (folder / filename).write_bytes(
        cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 94])[1].tobytes()
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("mnist", type=Path)
    args = parser.parse_args()
    for fault in (True, False):
        for photo in (True, False):
            sample(args.folder, args.mnist, fault=fault, photo=photo)
