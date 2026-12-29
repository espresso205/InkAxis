"""Small HOG+MLP recognition head for digit fragments. CPU only."""

from functools import lru_cache
from pathlib import Path
import cv2
import numpy as np


def glyph(image):
    y, x = np.where(image > 64)
    dst = np.zeros((28, 28), np.uint8)
    if not len(y):
        return dst
    crop = image[y.min() : y.max() + 1, x.min() : x.max() + 1]
    h, w = crop.shape
    k = 20 / max(w, h)
    resized = cv2.resize(
        crop, (max(1, round(w * k)), max(1, round(h * k))), interpolation=cv2.INTER_AREA
    )
    h, w = resized.shape
    x, y = (28 - w) // 2, (28 - h) // 2
    dst[y : y + h, x : x + w] = resized
    return dst


@lru_cache
def descriptor():
    return cv2.HOGDescriptor((28, 28), (14, 14), (7, 7), (7, 7), 9)


def features(image):
    x = glyph(image)
    return np.r_[
        descriptor().compute(x).ravel(),
        cv2.resize(x, (12, 12), interpolation=cv2.INTER_AREA).ravel() / 255,
    ].astype("float32")


@lru_cache
def weights():
    with np.load(Path(__file__).with_name("digits.npz"), allow_pickle=False) as data:
        return [data[k].astype("float32") for k in ("W", "b", "V", "c")]


def predict(images, model=None):
    W, b, V, c = model if model is not None else weights()
    features_batch = np.stack([features(im) for im in images])
    logits = np.maximum(features_batch @ W + b, 0) @ V + c
    z = np.exp((logits - logits.max(axis=1, keepdims=True)) / 1.35)
    return z / z.sum(axis=1, keepdims=True)
