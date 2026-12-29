"""Convert pen centrelines into fitted outline segments and open strokes."""

from __future__ import annotations

import math

import cv2
import numpy as np

from ._sketch_ink import skeleton


def _line(points, a, b, width):
    """Use original skeleton samples for the line fit, not jittery RDP corners."""
    delta = b - a
    length = np.linalg.norm(delta)
    if length < 1:
        return None
    tangent = delta / length
    normal = np.array([-tangent[1], tangent[0]])
    uv = points - a
    along = uv @ tangent
    inner = (along > 0.03 * length) & (along < 0.97 * length)
    near = inner & (np.abs(uv @ normal) < max(3.0, width * 1.55))
    if near.sum() < 0.45 * length:
        return None
    selected = points[near]
    x, y, u, v = cv2.fitLine(selected.astype("f"), cv2.DIST_HUBER, 0, 0.02, 0.002).ravel()
    direction = np.array([x, y], float)
    origin = np.array([u, v], float)
    # Suppress small angular jitter only within a pen width of the axis.
    minor = np.argmin(np.abs(direction))
    if abs(direction[minor]) * length < max(1.5, width * 0.65):
        direction[minor] = 0
        origin[minor] = np.mean(selected[:, minor])
    direction /= np.linalg.norm(direction)
    normal = np.array([-direction[1], direction[0]])
    err = float(np.quantile(np.abs((selected - origin) @ normal), 0.90))
    return normal, float(origin @ normal), err


def _project(line, point):
    normal, intercept, _ = line
    return point + (intercept - point @ normal) * normal


def _corner(line1, line2, guess, width):
    m = np.array([line1[0], line2[0]])
    if abs(np.linalg.det(m)) > 0.1:
        point = np.linalg.solve(m, [line1[1], line2[1]])
        if np.linalg.norm(point - guess) < max(5, width * 3):
            return point
    return guess


def _outline(contour, width):
    """Fit a closed chain with shared corners, skipping retraced spurs."""
    vertices = cv2.approxPolyDP(contour, max(2, width * 0.95), True)[:, 0, :].astype(float)
    # Remove sub-stroke stair steps at sharp corners before fitting edges.
    vertices = vertices[
        np.linalg.norm(vertices - np.roll(vertices, 1, axis=0), axis=1) > max(1.5, width * 0.6)
    ]
    if len(vertices) < 3 or len(vertices) > 150:
        return []
    pts = contour[:, 0, :].astype(float)
    fits = []
    for a, b in zip(vertices, np.roll(vertices, -1, axis=0), strict=True):
        line = _line(pts, a, b, width)
        if line is None:
            return []
        fits.append(line)
    corners = [_corner(fits[i - 1], fits[i], v, width) for i, v in enumerate(vertices)]
    return [(v, corners[(i + 1) % len(corners)], fits[i][2]) for i, v in enumerate(corners)]


def _near_text(x, y, w, h, texts, width):
    for left, top, right, bottom in texts:
        pad = max(width * 4, max(right - left, bottom - top) * 0.55)
        dx, dy = max(0, x - right, left - x - w), max(0, y - bottom, top - y - h)
        if max(dx, dy) <= pad:
            return True
    return False


def _near_ring(x, y, w, h, rings, width):
    for center, radius, *_ in rings:
        a, b = center
        dx, dy = max(0, x - a, a - x - w), max(0, y - b, b - y - h)
        if abs(math.hypot(dx, dy) - radius) <= width * 3:
            return True
    return False


def _hidden(short, width):
    """Only combine repeated, nearly collinear dashes with regular gaps."""
    used = set()
    combined = []
    pad = max(1.5, 0.6 * width)
    for i, (a, b, _) in enumerate(short):
        if i in used:
            continue
        delta = b - a
        length = np.linalg.norm(delta)
        if length < 2:
            continue
        tangent = delta / length
        normal = np.array([-tangent[1], tangent[0]])
        sequence = []
        for k, (c, d, _) in enumerate(short):
            if k in used:
                continue
            if max(abs((c - a) @ normal), abs((d - a) @ normal)) > pad:
                continue
            low, high = sorted(((c - a) @ tangent, (d - a) @ tangent))
            if length * 0.55 < high - low < length * 1.8:
                sequence.append((low, high, k))
        if len(sequence) < 3:
            continue
        sequence.sort()
        group = []
        for element in sequence:
            if group and not 0 < element[0] - group[-1][1] < 2 * length:
                if len(group) >= 3:
                    break
                group = []
            group.append(element)
        if len(group) >= 3:
            gaps = np.array([x[0] - y[1] for x, y in zip(group[1:], group)])
            if gaps.std() < max(1.5, gaps.mean() * 0.40):
                combined.append((a + tangent * group[0][0], a + tangent * group[-1][1], pad, "hidden"))
                used.update(row[2] for row in group)
    return combined, used


def _unique(segments, width):
    """Shared boundaries produce one full stroke plus shorter, coincident traversals."""
    eps = max(1.3, width * 0.55)
    if not segments:
        return []
    points = np.array([[a, b] for a, b, _, _ in segments])
    starts = points[:, 0]
    vecs = points[:, 1] - starts
    lengths = np.linalg.norm(vecs, axis=1)
    tangents = vecs / np.maximum(lengths[:, None], 1e-6)
    normals = np.column_stack((-tangents[:, 1], tangents[:, 0]))
    keep = np.zeros(len(segments), bool)
    for i in np.argsort(-lengths, kind="stable"):
        a, b = points[i]
        if lengths[i] < max(2, width * 0.55):
            continue
        # Both endpoints must project into the same already retained stroke.
        covered = keep.copy()
        for p in (a, b):
            delta = p - starts
            cross = np.einsum("ij,ij->i", normals, delta)
            along = np.einsum("ij,ij->i", tangents, delta)
            covered &= (np.abs(cross) < eps) & (along >= -eps) & (along <= lengths + eps)
        keep[i] = not covered.any()
    return [s for i, s in enumerate(segments) if keep[i]]


def _crosshairs(mask, rings, width):
    """A pair of uninterrupted, perpendicular centre marks is strong evidence."""
    result = []
    for center, radius, *_ in rings:
        pair = []
        start = np.rint(center).astype(int)
        margin = max(1, round(width * 0.45))
        for axis in (0, 1):
            source = mask if axis == 0 else mask.T
            x, y = start[axis], start[1 - axis]
            pad = int(1.85 * radius)
            lo, hi = max(0, x - pad), min(source.shape[1], x + pad + 1)
            strip = source[max(0, y - margin) : y + margin + 1, lo:hi]
            if not strip.size:
                break
            used = strip.any(axis=0)
            offset = np.arange(lo, hi) - x
            core = np.abs(offset) < 0.65 * radius
            if not core.any() or used[core].mean() < 0.9:
                break
            ends = []
            for sign in (-1, 1):
                side = offset[used & (sign * offset > radius + width)]
                if not side.size:
                    break
                piece = np.sort(sign * side)
                gaps = np.flatnonzero(np.diff(piece) > width)
                length = piece[gaps[0]] if len(gaps) else piece[-1]
                if piece[0] > radius + width * 2.5 or length < radius + max(width, 0.12 * radius):
                    break
                point = center.copy()
                point[axis] += sign * length
                ends.append(point)
            if len(ends) != 2:
                break
            pair.append((*ends, 1.0, "center"))
        if len(pair) == 2:
            for a, b, _, _ in pair:
                cv2.line(
                    mask,
                    tuple(np.rint(a).astype(int)),
                    tuple(np.rint(b).astype(int)),
                    0,
                    max(3, round(width * 1.5)),
                )
            result.extend(pair)
    return result


def _separate_extensions(ink, width, texts, loops):
    """Detach annotations sharing an endpoint with the part outline.

    Require two overlapping closed candidates with identical span, one extra
    strip on a single side, and an external OCR label near that strip.
    """
    if not texts or len(loops) < 2:
        return loops
    area, outer, _ = loops[0]
    for inner_area, box, _ in loops[1:]:
        if inner_area < area * 0.60:
            break
        delta = np.abs(box - outer)
        diff = np.flatnonzero(delta > max(4, 2 * width))
        if len(diff) != 1:
            continue
        side = diff[0]
        axis, reverse = side % 2, side < 2
        if (outer[side] < box[side]) != reverse:
            continue
        span = box[3 - axis] - box[1 - axis]
        middle = (box[3 - axis] + box[1 - axis]) / 2
        for text in texts:
            coord = (text[axis] + text[axis + 2]) / 2
            offset = abs((text[1 - axis] + text[3 - axis]) / 2 - middle)
            if offset > 0.24 * span or (coord < box[side]) != reverse:
                continue
            if abs(coord - outer[side]) > max(4 * width, text[axis + 2] - text[axis]):
                continue
            plane = ink if axis == 1 else ink.T
            if reverse:
                plane[outer[side] : box[side], box[1 - axis] : box[3 - axis]] = 0
            else:
                plane[box[side] : outer[side], box[1 - axis] : box[3 - axis]] = 0
            return (
                [row for row in loops if row[1][side] >= box[side] - width]
                if reverse
                else [row for row in loops if row[1][side] <= box[side] + width]
            )
    return loops


def lines(mask, width, texts, rings):
    """Identify polygon cycles, then recover remaining straight pen runs."""
    center_marks = _crosshairs(mask, rings, width)
    ink = skeleton(mask)
    contours, _ = cv2.findContours(ink, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    minimum = max(8, width * 2.5, min(mask.shape) * 0.016)
    loops = []
    for contour in contours:
        area = cv2.contourArea(contour)
        if area < max(65, minimum**2, mask.size * 0.0006):
            continue
        x, y, w, h = cv2.boundingRect(contour)
        if area < w * h * 0.15:
            continue
        chain = _outline(contour, width)
        if chain:
            loops.append((area, np.array([x, y, x + w, y + h]), chain))
    loops.sort(key=lambda row: -row[0])
    loops = _separate_extensions(ink, width, texts, loops)
    accepted = []
    for area, bbox, chain in loops:
        # A single ink boundary is traced on both sides of the thinned stroke.
        # Its simpler traversal often omits leader branches at intersections.
        duplicate = next(
            (
                j
                for j, (s, rect, _) in enumerate(accepted)
                if abs(s - area) < 0.03 * area and np.max(np.abs(rect - bbox)) < max(5, 2 * width)
            ),
            None,
        )
        if duplicate is None:
            accepted.append((area, bbox, chain))
        elif len(chain) < len(accepted[duplicate][2]):
            accepted[duplicate] = (area, bbox, chain)
    results = center_marks
    residual = ink.copy()
    for _, _, chain in accepted:
        for a, b, err in chain:
            results.append((a, b, err, "visible"))
            cv2.line(
                residual,
                tuple(np.rint(a).astype(int)),
                tuple(np.rint(b).astype(int)),
                0,
                max(6, round(width * 2.7)),
            )
    rect = accepted[0][1] if accepted else None
    open_paths, _ = cv2.findContours(residual, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    isolated, skips = [], 0
    for contour in open_paths:
        x, y, w, h = cv2.boundingRect(contour)
        if max(w, h) < max(4, width * 1.25):
            continue
        nearby = _near_text(x, y, w, h, texts, width)
        touches_circle = _near_ring(x, y, w, h, rings, width)
        if rect is not None:
            outside = x + w < rect[0] or x > rect[2] or y + h < rect[1] or y > rect[3]
            if outside and (nearby or min(w, h) > width * 2):
                skips += 1
                continue
        if nearby or (touches_circle and min(w, h) > width):
            skips += 1
            continue
        # Reject small freehand glyphs while allowing tiny straight dashes.
        pts = contour[:, 0, :].astype(float)
        approx = cv2.approxPolyDP(contour, max(1.5, width * 0.8), True)[:, 0, :].astype(float)
        if len(approx) < 2 or len(approx) > 30:
            continue
        if len(approx) > 2 and max(w, h) < max(6 * width, min(mask.shape) * 0.055):
            continue
        if len(approx) > 2 and cv2.contourArea(contour) > 0.15 * w * h:
            continue
        for a, b in zip(approx, np.roll(approx, -1, axis=0), strict=True):
            length = np.linalg.norm(b - a)
            if length < max(3, width) or (len(approx) > 2 and length < minimum):
                continue
            fit = _line(pts, a, b, width)
            if fit is None:
                continue
            begin, end = _project(fit, a), _project(fit, b)
            if any(
                min(
                    max(np.linalg.norm(begin - c), np.linalg.norm(end - d)),
                    max(np.linalg.norm(begin - d), np.linalg.norm(end - c)),
                )
                < max(3, width)
                for c, d, _ in isolated
            ):
                continue
            isolated.append((begin, end, fit[2]))
    dashes, used = _hidden(isolated, width)
    results.extend(dashes)
    for i, (a, b, err) in enumerate(isolated):
        if i not in used and np.linalg.norm(b - a) >= minimum:
            results.append((a, b, err, "visible"))
    return _unique(results, width), skips
