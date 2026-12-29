"""Foreground extraction and annular stroke fitting on a rectified paper crop."""

from __future__ import annotations

import cv2
import numpy as np


def foreground(image):
    """Separate dark ink from local paper brightness. Work on a copy."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    span = max(15, min(101, round(min(gray.shape) / 18))) | 1
    blurred = cv2.GaussianBlur(gray, (3, 3), 0.6)
    mask = cv2.adaptiveThreshold(
        blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, span, 14
    )
    return mask


def remove_words(raw, boxes):
    mask = raw.copy()
    if boxes:
        # A loose OCR rectangle can touch the part outline. Preserve ink
        # continuing substantially beyond both sides of the word.
        length = int(max(20, min(mask.shape) * 0.13))
        hor = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1, length), np.uint8))
        ver = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((length, 1), np.uint8))
        protected = cv2.bitwise_or(hor, ver)
    for a, b, c, d in boxes:
        pad = max(1, round(0.055 * min(c - a, d - b)))
        box = np.s_[max(0, b - pad) : d + pad, max(0, a - pad) : c + pad]
        mask[box] = protected[box]
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    if count < 2:
        return mask, 1.0
    minimum = max(5, min(60, int(np.sqrt(mask.size) * 0.008)))
    keep = np.asarray(stats[:, cv2.CC_STAT_AREA] >= minimum, np.uint8)
    keep[0] = 0
    mask = keep[labels] * 255
    # Approximate width from ridges of the distance transform. A white hole
    # inside a line loop and an intersection contribute very few samples.
    distances = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    peaks = distances[(distances > 0) & (distances >= cv2.dilate(distances, None))]
    width = float(np.clip(2 * np.median(peaks) - 1, 1, 25)) if peaks.size else 1.0
    return mask, width


def _circle(points):
    """Fit in translated coordinates to avoid conditioning on page position."""
    origin = np.mean(points, axis=0)
    uv = points - origin
    matrix = np.column_stack((2 * uv, np.ones(len(uv))))
    xyz, _, rank, _ = np.linalg.lstsq(matrix, np.sum(uv**2, axis=1), rcond=None)
    if rank < 3:
        return None
    center = origin + xyz[:2]
    radii = np.linalg.norm(points - center, axis=1)
    radius = float(np.median(radii))
    error = float(np.quantile(np.abs(radii - radius), 0.90))
    return center, radius, error


def _radial_fit(mask, center, radius, width):
    """Find both sides of the pen stroke. Ignore rays through long leaders."""
    step = max(2, int(np.ceil(1.8 * width + 0.05 * radius)))
    angles = np.linspace(0, 2 * np.pi, min(360, max(72, int(4 * radius))), endpoint=False)
    directions = np.stack((np.cos(angles), np.sin(angles)), axis=1)
    r = np.arange(max(1, radius - step), radius + step + 1, 0.5)
    samples = center + directions[:, None, :] * r[None, :, None]
    strip = (
        cv2.remap(
            mask,
            samples[:, :, 0].astype("f"),
            samples[:, :, 1].astype("f"),
            cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT,
        )
        >= 100
    )
    # Select the contiguous foreground run nearest to the proposed ring.
    nearest = np.argmin(np.where(strip, np.abs(r - radius), np.inf), axis=1)
    offsets = np.arange(len(r))
    start = np.where((offsets < nearest[:, None]) & ~strip, offsets, -1).max(axis=1) + 1
    end = np.where((offsets > nearest[:, None]) & ~strip, offsets, len(r)).min(axis=1) - 1
    valid = strip.any(axis=1) & (start > 0) & (end < len(r) - 1)
    valid &= (end - start) * 0.5 <= max(4, width * 2.4)
    if valid.mean() < 0.86:
        return None
    mids = (r[start[valid]] + r[end[valid]]) / 2
    pts = center + directions[valid] * mids[:, None]
    result = _circle(pts)
    if result is None:
        return None
    center, radius, error = result
    band = float(np.median(r[end[valid]] - r[start[valid]]) + 0.5)
    if error > max(1.15, radius * 0.060) or radius < max(4, 1.75 * band):
        return None
    return center, radius, band, error, float(valid.mean())


def rings(mask, width, *, raw=None, boxes=()):
    """Discover rings from contour boundaries, then independently test angular coverage."""
    contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    # Search the original ink too, because an OCR box can overlap the arc
    # without enclosing the centre. It must never erase an entire hole.
    if boxes and raw is not None:
        original, _ = cv2.findContours(raw, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
        contours = (*original, *contours)
    accepted = []
    for contour in sorted(contours, key=cv2.contourArea, reverse=True):
        if len(contour) < 18:
            continue
        _, _, w, h = cv2.boundingRect(contour)
        if min(w, h) < max(7, 1.8 * width) or min(w, h) < 0.76 * max(w, h):
            continue
        if not 0.25 < cv2.contourArea(contour) / (w * h) < 0.88:
            continue
        seed = _circle(contour[:, 0, :].astype(float))
        if seed is None:
            continue
        center, rad, err = seed
        if err > max(1.7, rad * 0.095):
            # A pair of crossing centre lines creates four protrusions. Keep
            # the annular core only if at least half the radii agree closely.
            pts = contour[:, 0, :].astype(float)
            near = np.abs(np.linalg.norm(pts - center, axis=1) - rad) <= max(1.6, rad * 0.05)
            if near.mean() < 0.50:
                continue
            seed = _circle(pts[near])
            if seed is None:
                continue
            center, rad, _ = seed
        if any(
            a <= center[0] <= c and b <= center[1] <= d and rad < max(c - a, d - b)
            for a, b, c, d in boxes
        ):
            continue
        candidate = _radial_fit(raw if raw is not None else mask, center, rad, width)
        if candidate is None:
            continue
        center, rad, *_ = candidate
        if any(
            np.linalg.norm(c - center) < max(2, width) and abs(r - rad) < max(2, width)
            for c, r, *_ in accepted
        ):
            continue
        accepted.append(candidate)
    accepted.sort(key=lambda x: (round(x[0][1]), round(x[0][0]), x[1]))
    residual = mask.copy()
    for center, rad, band, err, _ in accepted:
        cv2.circle(
            residual,
            tuple(np.rint(center).astype(int)),
            round(rad),
            0,
            thickness=max(3, int(np.ceil(band + 2 * err + 2))),
        )
    return accepted, residual


def _neighbours():
    # P2 through P9, clockwise from north. Bits code foreground neighbours.
    n = np.arange(256)[:, None]
    around = (n >> np.arange(8)) & 1
    transitions = np.sum((around == 0) & (np.roll(around, -1, axis=1) == 1), axis=1)
    common = (transitions == 1) & (around.sum(axis=1) >= 2) & (around.sum(axis=1) <= 6)
    n, e, s, w = around[:, ::2].T
    first = common & (n * e * s == 0) & (e * s * w == 0)
    second = common & (n * e * w == 0) & (n * s * w == 0)
    return tuple(np.uint8(~stage) for stage in (first, second))


_LUTS = _neighbours()
_KERNEL = np.float32([[128, 1, 2], [64, 0, 4], [32, 16, 8]])


def skeleton(mask):
    """Zhang–Suen thinning. The lookup tables preserve endpoints and connectivity."""
    ink = np.uint8(mask != 0)
    while True:
        before = cv2.countNonZero(ink)
        for table in _LUTS:
            codes = cv2.filter2D(ink, -1, _KERNEL, borderType=cv2.BORDER_CONSTANT)
            ink &= cv2.LUT(codes, table)
        if before == cv2.countNonZero(ink):
            return ink
