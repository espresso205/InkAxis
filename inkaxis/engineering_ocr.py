"""Offline printed engineering dimension recognition. See THIRD_PARTY_NOTICES.md."""

from functools import lru_cache
import os
from pathlib import Path
import re
import unicodedata

import cv2
import numpy as np

ALPHABET = '0123456789AaBCDRGHhMmnxZt(),.+-±:/°"⌀='
MODEL_SHA = "38cef806618da8b1d5c83c207fb5e4ee6964f7f14dc3f767a55bac96e9f54361"


def model_path():
    return Path(
        os.getenv("INKAXIS_EDOCR", str(Path.home() / ".inkaxis" / "models" / "edocr2-dim-v1.onnx"))
    )


@lru_cache(maxsize=1)
def _load(path):
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 3
    opts.inter_op_num_threads = 1
    m = ort.InferenceSession(str(path), sess_options=opts, providers=["CPUExecutionProvider"])
    meta = m.get_modelmeta().custom_metadata_map
    if meta.get("sha256") != MODEL_SHA or meta.get("alphabet") != ALPHABET:
        raise ValueError("eDOCr2尺寸模型与字典不匹配。")
    return m


def read_line(crop):
    """A grayscale line of dark ink, correctly oriented, with a narrow white margin."""
    h, w = crop.shape[:2]
    if not w or not h:
        return "", 0.0
    factor = min(31 / h, 200 / w)
    plane = np.zeros((31, 200), np.float32)
    if crop.ndim == 3:
        crop = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    tile = cv2.resize(crop, (max(1, int(w * factor)), max(1, int(h * factor))))
    plane[: tile.shape[0], : tile.shape[1]] = tile / 255.0
    batch = np.ascontiguousarray(plane[::-1].T[None, None])
    scores = _load(model_path()).run(None, {"line": batch})[0]
    prev = -1
    result = []
    confidence = []
    for row in scores:
        idx = int(row.argmax())
        if idx != prev and idx < len(ALPHABET):
            result.append(ALPHABET[idx])
            confidence.append(float(row[idx]))
        elif idx == prev and idx < len(ALPHABET):
            confidence[-1] = max(confidence[-1], float(row[idx]))
        prev = idx
    return "".join(result).replace("⌀", "Ø"), round(min(confidence, default=0), 4)


# Dimension prefixes and quantity precedence adapted from mech-drawing-reader.
N = r"\d+(?:\.\d+)?"
TYPE_NAMES = {
    "diameter": "直径",
    "radius": "半径",
    "linear": "线性尺寸",
    "thread": "螺纹",
    "angle": "角度",
    "roughness": "粗糙度",
    "chamfer": "倒角",
    "square": "方形",
    "fit": "配合",
    "limit": "偏差",
    "note": "其他文字",
}


def parse(text):
    norm = unicodedata.normalize("NFKC", text).replace(" ", "").replace(",", ".").replace("−", "-")
    norm = re.sub(r"[⌀Φφ∅ø]", "Ø", norm)
    norm = re.sub(r"(?<=\d)[xX✕*](?=[ØMRC\d])", "×", norm)
    item = dict(raw=text, normalized=norm, quantity=1)

    def finish(kind, **fields):
        return dict(**item, kind=kind, label=TYPE_NAMES[kind], **fields)

    m = re.fullmatch(r"([1-9]\d{0,2})[×-]([ØMRC□].+)", norm)
    if m:
        item.update(quantity=int(m[1]))
        norm = m[2]
    thread = re.fullmatch(rf"M({N})(?:×({N}))?(?:-(\d+[a-zA-Z]))?(-LH)?", norm)
    if thread:
        return finish(
            "thread",
            value=float(thread[1]),
            pitch=float(thread[2]) if thread[2] else None,
            band=thread[3],
            left_hand=bool(thread[4]),
        )
    if m := re.fullmatch(rf"(Ra|Rz|Rmax|RSm)({N})", norm):
        return finish("roughness", parameter=m[1], value=float(m[2]), unit="µm")
    if m := re.fullmatch(rf"({N})°", norm):
        return finish("angle", value=float(m[1]), unit="deg")
    if m := re.fullmatch(rf"({N})×({N})°", norm):
        return finish("chamfer", value=float(m[1]), angle=float(m[2]), unit="mm")
    m = re.fullmatch(
        rf"([ØRC□]?)({N})([A-Za-z]{{1,2}}\d{{1,2}}(?:/[a-z]{{1,2}}\d{{1,2}})?)?(?:(?:±({N}))|([+-]{N})/([+-]{N}))?(?:(?:深|DP|↧)({N}))?(THRU|通孔|通)?",
        norm,
    )
    if not m:
        return finish("note")
    prefix, num, fit, pm, hi, lo, depth, through = m.groups()
    if num.startswith("0") and not num.startswith("0.") and len(num) > 1:
        return finish("note")
    if fit:
        item["fit"] = fit
    if pm:
        item.update(upper=float(pm), lower=-float(pm))
    if hi:
        item.update(upper=float(hi), lower=float(lo))
    if depth:
        item["depth"] = float(depth)
    if through:
        item["through"] = True
    return finish(
        {"Ø": "diameter", "R": "radius", "C": "chamfer", "□": "square", "": "linear"}[prefix],
        value=float(num),
        unit="mm",
    )


def _strip(image, word):
    """Deskew the long side of a RapidOCR quadrilateral before CTC decoding."""
    x, y, u, v = word["box"]
    if not word.get("quad"):
        tile = image[max(0, y) : v, max(0, x) : u]
        return (
            (cv2.rotate(tile, cv2.ROTATE_90_CLOCKWISE), 90.0) if v - y > (u - x) * 1.32 else (tile, 0.0)
        )
    pts = np.asarray(word["quad"], dtype=np.float32)
    if np.linalg.norm(pts[3] - pts[0]) > 1.26 * np.linalg.norm(pts[1] - pts[0]):
        pts = pts[[3, 0, 1, 2]]
    a, b, c, d = pts
    W = max(2, int(np.linalg.norm(a - b)))
    H = max(2, int(np.linalg.norm(b - c)))
    dest = np.float32([[0, 0], [W - 1, 0], [W - 1, H - 1], [0, H - 1]])
    mat = cv2.getPerspectiveTransform(pts, dest)
    tile = cv2.warpPerspective(image, mat, (W, H), borderMode=cv2.BORDER_REPLICATE)
    return tile, round(float(np.degrees(np.arctan2(a[1] - b[1], b[0] - a[0]))), 2)


def _line_free(tile):
    gray = cv2.cvtColor(tile, cv2.COLOR_BGR2GRAY)
    mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    h, w = mask.shape
    if w >= h * 1.6:
        for kernel in ((max(3, int(0.82 * w)), 1), (1, max(3, int(0.98 * h)))):
            long = cv2.morphologyEx(
                mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, kernel)
            )
            mask[long != 0] = 0
    ys, xs = np.where(mask)
    if len(xs) < 10:
        return tile
    crop = 255 - mask[min(ys) : max(ys) + 1, min(xs) : max(xs) + 1]
    b = max(1, round(crop.shape[0] * 0.12))
    return cv2.copyMakeBorder(crop, b, b, b, b, cv2.BORDER_CONSTANT, value=255)


def refine(image, words, *, printed=False):
    """Preserve competing reads for correction, including raw ambiguous glyphs."""
    enabled = model_path().is_file()
    for index, w in enumerate(words):
        base = w["text"]
        before = parse(base)
        w["raw"] = base
        if index >= 200 or (not printed and w["method"] in ("hand-digits", "consensus")):
            w["reading"] = before
            continue
        strip, angle = _strip(image, w)
        if not strip.size:
            w["reading"] = before
            continue
        w["angle"] = angle
        if abs(angle) > 45:
            from .recognition import _engine, _ENGINE_LOCK

            with _ENGINE_LOCK:
                value, _ = _engine()(strip, use_det=False, use_cls=False)
            if value and float(value[0][1]) > 0.65:
                normalized = parse(value[0][0])
                base = normalized["normalized"]
                before = normalized
                w.update(text=base, method="rotated-ppocr", confidence=round(float(value[0][1]), 4))
        if not enabled:
            w["reading"] = before
            continue
        decoded, prob = read_line(strip)
        if printed and (prob < 0.85 or parse(decoded)["kind"] == "note"):
            second, p = read_line(_line_free(strip))
            if p > prob and parse(second)["kind"] != "note":
                decoded, prob = second, p
        if decoded:
            w["engineering"] = dict(text=decoded, confidence=prob)
        proposed = parse(decoded)
        # g, k, f etc. are outside the eDOCr2 alphabet, so keep the observed suffix.
        if decoded.startswith("Ø") and re.match(r"^[0OQD]\d+(?:\.\d+)?[A-Z]\d+/[a-z]\d+$", base):
            decoded = "Ø" + base[1:]
            proposed = parse(decoded)
        if re.match(r"^0[1-9]\d*[Hh]\d+", base) and decoded.startswith("Ø"):
            decoded = "Ø" + base[1:]
            proposed = parse(decoded)
        match = proposed["normalized"] == before["normalized"]
        special = any(z in decoded for z in "Ø±°×RxMH")
        if match and decoded:
            w["evidence"] = "agree"
        elif (
            proposed["kind"] != "note"
            and prob >= 0.84
            and (printed or special or before["kind"] == "note")
        ):
            if (
                before["kind"] == "note" or special or w["confidence"] < 0.60 or abs(angle) > 60
            ) and not re.search(r"[深通]|THRU|DP", base):
                if before["kind"] != "note" and not special and abs(angle) < 60:
                    prob = min(prob, 0.76)
                if (
                    before.get("value")
                    and proposed.get("value")
                    and before["value"] != proposed["value"]
                    and not base.startswith(("0", "O", "Q"))
                ):
                    prob = min(prob, 0.76)
                w.update(alternative=base, method="edocr2", text=decoded, confidence=prob)
        w["reading"] = parse(w["text"])
    return words
