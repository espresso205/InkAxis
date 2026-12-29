"""Offline paper rectification and dimension OCR. No reference drawing input."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import math
import re
from threading import Lock
import unicodedata

import cv2
import numpy as np
from PIL import Image, ImageOps

from ._digits import predict

_ENGINE_LOCK = Lock()


def open_photo(path, layout=None):
    cfg = layout or {}
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        import pymupdf

        with pymupdf.open(path) as doc:
            if len(doc) != 1:
                raise ValueError("扫描图按单页提交。")
            page = doc[0]
            factor = min(3.0, 2600 / max(page.rect.width, page.rect.height))
            pix = page.get_pixmap(matrix=pymupdf.Matrix(factor, factor), colorspace=pymupdf.csRGB)
            image = cv2.cvtColor(
                np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3),
                cv2.COLOR_RGB2BGR,
            )
    else:
        with Image.open(path) as photo:
            if photo.width * photo.height > 40000000:
                raise ValueError("照片超过4000万像素，请缩小后上传。")
            image = cv2.cvtColor(
                np.asarray(ImageOps.exif_transpose(photo).convert("RGB")), cv2.COLOR_RGB2BGR
            )
    h, w = image.shape[:2]
    if min(h, w) < 120:
        raise ValueError("照片分辨率不足。")
    if max(w, h) > 2800 and not cfg:
        f = 2800 / max(w, h)
        image = cv2.resize(image, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
    meta = dict(original_size=[w, h], perspective=False)
    h, w = image.shape[:2]
    corners = cfg.get("corners")
    if corners is None and cfg.get("rectify", True) and not (cfg.get("views") or cfg.get("px_per_mm")):
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        gray = cv2.GaussianBlur(gray, (11, 11), 0)
        level, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        bright = (gray > level).astype("uint8")
        contours, _ = cv2.findContours(bright, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for cnt in sorted(contours, key=cv2.contourArea, reverse=True)[:3]:
            area = cv2.contourArea(cnt) / (h * w)
            if not 0.32 < area < 0.973:
                continue
            poly = cv2.approxPolyDP(cnt, 0.018 * cv2.arcLength(cnt, True), True)
            if len(poly) != 4 or not cv2.isContourConvex(poly):
                continue
            a = poly[:, 0, :]
            corners = np.array(
                [
                    a[np.argmin(a.sum(1))],
                    a[np.argmax(a[:, 0] - a[:, 1])],
                    a[np.argmax(a.sum(1))],
                    a[np.argmin(a[:, 0] - a[:, 1])],
                ]
            )
            if len(np.unique(corners, axis=0)) != 4:
                corners = None
                continue
            break
    if corners is not None:
        pts = np.array(corners, dtype=np.float32)
        if pts.shape != (4, 2) or not np.isfinite(pts).all() or not cv2.isContourConvex(pts):
            raise ValueError("页面四角应按左上、右上、右下、左下依次给出。")
        width = round((math.dist(pts[0], pts[1]) + math.dist(pts[2], pts[3])) / 2)
        height = round((math.dist(pts[0], pts[3]) + math.dist(pts[1], pts[2])) / 2)
        if not 100 <= min(width, height) <= max(width, height) <= 8500 or width * height > 20000000:
            raise ValueError("页面四角范围无效。")
        if cfg.get("paper_mm"):
            width = round(height * cfg["paper_mm"][0] / cfg["paper_mm"][1])
            if not 100 <= width <= 8500 or width * height > 20000000:
                raise ValueError("纸张比例无效。")
        dst = np.float32([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]])
        matrix = cv2.getPerspectiveTransform(pts, dst)
        image = cv2.warpPerspective(image, matrix, (width, height), borderMode=cv2.BORDER_REPLICATE)
        image[[0, 1, -2, -1], :] = 255
        image[:, [0, 1, -2, -1]] = 255
        meta.update(perspective=True, corners=pts.tolist(), homography=matrix.tolist())
    meta["size"] = [image.shape[1], image.shape[0]]
    return image, meta


@lru_cache
def _engine():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR(
        intra_op_num_threads=3, inter_op_num_threads=1, det_limit_side_len=1056, text_score=0.24
    )


def _rapid(image, *, printed=False):
    with _ENGINE_LOCK:
        results, _ = _engine()(image, use_cls=False)
    items = []
    for poly, s, p in results or []:
        a = np.asarray(poly)
        x1, y1 = a.min(axis=0).astype(int)
        x2, y2 = a.max(axis=0).astype(int)
        text = (
            unicodedata.normalize("NFKC", s)
            .replace(" ", "")
            .replace("Φ", "Ø")
            .replace("φ", "Ø")
            .replace("⌀", "Ø")
        )
        if not re.search(r"\d", text) and not (printed and (y2 - y1) > 1.25 * (x2 - x1)):
            continue
        if len(text) > 40:
            continue
        items.append(
            dict(
                text=text,
                box=list(map(int, [x1, y1, x2, y2])),
                confidence=round(float(p), 4),
                method="ppocr",
                quad=a.tolist(),
            )
        )
    return items


def _diameter(tile):
    h, w = tile.shape
    if w < 0.52 * h:
        return False
    cs, hierarchy = cv2.findContours(
        (tile > 100).astype("uint8"), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE
    )
    if hierarchy is None:
        return False
    centers = []
    for i, c in enumerate(cs):
        if hierarchy[0, i, 3] >= 0 and cv2.contourArea(c) > 0.04 * h * w:
            m = cv2.moments(c)
            centers.append((m["m10"] / m["m00"], m["m01"] / m["m00"]))
    if len(centers) != 2:
        return False
    (x1, y1), (x2, y2) = sorted(centers)
    return x2 - x1 > 0.14 * w and y2 - y1 > -0.07 * h


def _digit_groups(image, cut=None):
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    bw = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 39, 19)
    if cut is not None:
        bw = cv2.threshold(gray, cut, 255, cv2.THRESH_BINARY_INV)[1]
    n, labels, rect, _ = cv2.connectedComponentsWithStats(bw)
    candidates = []
    tiles = []
    for i, box in enumerate(rect[1:], 1):
        x, y, dx, dy, area = map(int, box)
        if not max(8, h * 0.006) < dy < min(h, w) * 0.1 or not 0.09 * dy < dx < dy * 1.25:
            continue
        if not 0.065 < area / (dx * dy) < 0.91 or area < 20:
            continue
        tile = 255 - gray[y : y + dy, x : x + dx]
        tile = np.where(labels[y : y + dy, x : x + dx] == i, tile, 0).astype(np.uint8)
        tiles.append(tile)
        candidates.append((x, y, dx, dy))
        if len(tiles) > 1600:
            break
    if not tiles:
        return []
    probs = predict(tiles)
    order = sorted(range(len(tiles)), key=lambda i: candidates[i][0])
    groups = []
    used = set()
    for i in order:
        if i in used:
            continue
        group = [i]
        used.add(i)
        while len(group) < 12:
            x, y, dx, dy = candidates[group[-1]]
            possible = []
            for j in order:
                if j in used:
                    continue
                x1, y1, d1, h1 = candidates[j]
                gap = x1 - x - dx
                if not -0.12 * dy <= gap < 0.84 * dy:
                    continue
                if not 0.61 * dy < h1 < 1.54 * dy or abs(y + dy / 2 - y1 - h1 / 2) > 0.30 * dy:
                    continue
                possible.append((gap + abs(y - y1), j))
            if not possible:
                break
            j = min(possible)[1]
            group.append(j)
            used.add(j)
        if len(group) < 2:
            continue
        result = []
        confidence = []
        left = top = 10**6
        right = bottom = 0
        for idx, j in enumerate(group):
            x, y, dx, dy = candidates[j]
            left = min(left, x)
            top = min(top, y)
            right = max(right, x + dx)
            bottom = max(bottom, y + dy)
            if idx == 0 and _diameter(tiles[j]):
                result.append("Ø")
                confidence.append(0.97)
            else:
                result.append(str(int(np.argmax(probs[j]))))
                confidence.append(float(probs[j].max()))
        if min(confidence) < 0.54:
            continue
        text = "".join(result)
        if text.startswith("0") and len(text) > 1:
            continue
        groups.append(
            dict(
                box=[left - 3, top - 3, right + 3, bottom + 3],
                text=text,
                confidence=round(min(confidence), 4),
                method="hand-digits",
            )
        )
    return groups


def _overlap(a, b):
    x, y, w, h = a
    u, v, r, s = b
    return (
        max(0, min(w, r) - max(x, u))
        * max(0, min(h, s) - max(y, v))
        / max(1, min((w - x) * (h - y), (r - u) * (s - v)))
    )


def recognize(image, *, mode="auto"):
    from .engineering_ocr import refine

    if mode not in ("auto", "print", "hand"):
        raise ValueError("识别模式应为auto、print或hand。")
    words = _rapid(image, printed=mode == "print")
    if mode == "print":
        words = refine(image, words, printed=True)
        for i, t in enumerate(sorted(words, key=lambda z: (z["box"][1], z["box"][0]))):
            t["id"] = f"T{i + 1:03}"
        return sorted(words, key=lambda z: z["id"])
    groups = _digit_groups(image)
    # Two extra binarizations recover faint or joined digits. Use agreement
    # across crops before replacing a glyph read from the original page.
    pools = [[g] for g in groups]
    for threshold in (115, 184):
        for candidate in _digit_groups(image, threshold):
            overlaps = [pool for pool in pools if _overlap(pool[0]["box"], candidate["box"]) > 0.7]
            if len(overlaps) == 1:
                overlaps[0].append(candidate)
            elif not overlaps:
                pools.append([candidate])
    groups = []
    for pool in pools:
        if len(pool) == 1:
            g = pool[0]
        else:
            g = max(
                pool, key=lambda item: sum(w["confidence"] for w in pool if w["text"] == item["text"])
            )
            g = max((w for w in pool if w["text"] == g["text"]), key=lambda item: item["confidence"])
            if len({w["text"] for w in pool}) == len(pool):
                g["confidence"] = min(g["confidence"], 0.77)
        groups.append(g)
    for g in groups:
        same = [w for w in words if _overlap(g["box"], w["box"]) > 0.45]
        if not same:
            words.append(g)
            continue
        o = max(same, key=lambda w: w["confidence"])
        if o["text"] == g["text"]:
            o.update(method="consensus", confidence=max(o["confidence"], g["confidence"]))
        elif re.search(r"[.,×Xx°深RM±]|[0-9]-|[0-9][Hh][0-9]", o["text"]) and o["confidence"] > 0.68:
            continue
        elif (
            g["text"].startswith("Ø")
            or g["confidence"] > o["confidence"] + 0.05
            or not re.fullmatch(r"[ØR]?\d+(\.\d+)?", o["text"])
        ):
            g["alternative"] = o["text"]
            words[words.index(o)] = g
    for w in words:
        if w["method"] == "ppocr" and re.fullmatch(r"[0-9]+[OoＯ]", w["text"]):
            w.update(
                alternative=w["text"], text=w["text"][:-1] + "0", confidence=min(0.74, w["confidence"])
            )
    if mode == "auto":
        refine(image, words)
    for i, t in enumerate(sorted(words, key=lambda z: (z["box"][1], z["box"][0]))):
        t["id"] = f"T{i + 1:03}"
    return sorted(words, key=lambda z: z["id"])
