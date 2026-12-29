"""Rigid registration. Translation hypotheses are independent of entity IDs and dimensions."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

from ._geometry_lines import layer


def _subset(a, limit):
    if len(a) <= limit:
        return a
    return a[np.linspace(0, len(a) - 1, limit, dtype=int)]


def _bbox(points):
    return np.array([points.min(0), points.max(0)])


class Shape:
    """Prepare immutable anchor geometry and a bounded point set for pose search."""

    def __init__(self, view, tol):
        self.data = view
        self.id = view["id"]
        self.role = view.get("role") or "unknown"
        self.curves = []
        self.points = []
        for row in view.get("curves", []):
            p = np.asarray(row["points"], dtype=float)
            if p.ndim != 2 or p.shape[1] != 2 or not np.isfinite(p).all():
                raise ValueError(f"视图 {self.id} 的折线坐标无效")
            # Remove duplicate vertices, but keep the closing segment of a polygon.
            p = p[np.r_[True, np.any(p[1:] != p[:-1], axis=1)]] if len(p) else p
            if len(p) > 1:
                self.curves.append(row)
                self.points.append(p)
        self.circles = view.get("circles", [])
        self.centers = np.array([c["center"] for c in self.circles], float).reshape((-1, 2))
        self.diam = np.array([c["diameter"] for c in self.circles], float)
        if (
            len(self.centers) != len(self.diam)
            or not np.isfinite(self.centers).all()
            or not np.isfinite(self.diam).all()
            or np.any(self.diam <= 0)
        ):
            raise ValueError(f"视图 {self.id} 的圆心或直径无效")
        self.hole_tree = cKDTree(np.column_stack((self.centers, self.diam * 0.6)))
        self.hole_styles = np.array([layer(row) for row in self.circles])
        self.bounds = {}
        self.anchors = np.empty((0, 2))
        self.probes = np.empty((0, 2))
        self.tree = None
        if self.points:
            a = np.vstack([p[:-1] for p in self.points])
            b = np.vstack([p[1:] for p in self.points])
            visible = [p for row, p in zip(self.curves, self.points) if row.get("layer") == "visible"]
            if visible:
                self.bounds["visible"] = np.vstack(visible)
            self.bounds["all"] = np.vstack(self.points)
            lengths = np.linalg.norm(b - a, axis=1)
            top = np.argsort(-lengths, kind="stable")[:16]
            self.anchors = np.vstack((a[top], b[top]))
            # The full-resolution segment test is done after assignment. Bound only
            # the coarse search here to avoid a dense rendering per pose.
            n = np.clip(np.ceil(lengths / max(tol, lengths.sum() / 10000)), 2, 512).astype(int)
            ids = np.repeat(np.arange(len(a)), n)
            t = (np.arange(n.sum()) - np.repeat(n.cumsum() - n, n)) / (n[ids] - 1)
            samples = a[ids] + t[:, None] * (b - a)[ids]
            self.tree = cKDTree(_subset(samples, 18000))
            self.probes = _subset(samples, 360)
            styles = np.repeat([layer(row) for row in self.curves], [len(p) - 1 for p in self.points])[
                ids
            ]
            self.tree_styles = _subset(styles, 18000)
            self.probe_styles = _subset(styles, 360)
        if self.circles:
            self.bounds["centers"] = self.centers
        self.boxes = {k: _bbox(p) for k, p in self.bounds.items()}
        self.valid = bool(self.circles or self.points)


@dataclass
class Pose:
    score: float
    rot: np.ndarray
    shift: np.ndarray
    angle: float
    mirror: bool

    def transform(self, p):
        return p @ self.rot.T + self.shift

    def inverse(self, p):
        return (p - self.shift) @ self.rot

    def matrix(self):
        return np.column_stack((self.rot, self.shift)).round(12).tolist()


def _translations(r, c, rot, tol):
    """Vote by independent segment endpoints and circle centers, also test box centers."""
    shifts = []
    for key, box in r.boxes.items():
        if key in c.bounds:
            moved = _bbox(c.bounds[key] @ rot.T)
            shifts.append((box - moved).mean(0))
    votes = []
    for a, b in [(r.anchors, c.anchors), (r.centers, c.centers)]:
        if len(a) and len(b):
            votes.append((_subset(a, 32)[:, None, :] - _subset(b, 32) @ rot.T).reshape(-1, 2))
    if votes:
        offsets = np.vstack(votes)
        bins = np.rint(offsets / max(tol, 1e-8))
        # Sorting complex pairs avoids Python loops over quadratic anchor combinations.
        keys = bins[:, 0] + 1j * bins[:, 1]
        unique, counts = np.unique(keys, return_counts=True)
        for i in np.argsort(-counts, kind="stable")[:4]:
            shifts.append(np.median(offsets[keys == unique[i]], axis=0))
    if not shifts:
        shifts = [np.zeros(2)]
    # Preserve the order for deterministic tie breaking.
    distinct = {}
    for x in shifts:
        distinct.setdefault(tuple(x.round(8)), x)
    return np.array(list(distinct.values()))


def _quality(tree, pts, tol, target_style, source_style):
    d, near = tree.query(pts)
    d /= tol
    # Use line type as a tie-breaker for symmetric shapes. Unknown labels
    # say nothing about orientation and are flagged during the final audit.
    style = target_style[near]
    mismatch = (style != source_style) & (style != "unknown") & (source_style != "unknown")
    # Use a small continuous term to prefer the correct datum inside the tolerance band.
    credit = 0.9 * np.clip(1.5 - 0.5 * d, 0, 1) + 0.1 / (1 + d * d)
    return (credit * (1 - 0.05 * mismatch)).mean(axis=1)


def _pose_quality(r, c, rot, shifts, tol):
    t = shifts[:, None, :]
    curves = circles = 0
    if r.tree is not None and c.tree is not None:
        forward = c.probes @ rot.T + t
        backward = (r.probes - t) @ rot
        curves = 0.5 * (
            _quality(r.tree, forward, tol, r.tree_styles, c.probe_styles)
            + _quality(c.tree, backward, tol, c.tree_styles, r.probe_styles)
        )
    if r.circles and c.circles:

        def xyz(points, dia):
            return np.concatenate(
                [points, np.broadcast_to(0.6 * dia[None, :, None], (*points.shape[:2], 1))], axis=2
            )

        forward = xyz(c.centers @ rot.T + t, c.diam)
        backward = xyz((r.centers - t) @ rot, r.diam)
        circles = 0.5 * (
            _quality(r.hole_tree, forward, tol, r.hole_styles, c.hole_styles)
            + _quality(c.hole_tree, backward, tol, c.hole_styles, r.hole_styles)
        )
        circles *= min(len(c.circles), len(r.circles)) / max(len(c.circles), len(r.circles))
    if not r.curves and not c.curves:
        return circles
    if not r.circles and not c.circles:
        return curves
    return np.broadcast_to(0.7 * curves + 0.3 * circles, (len(shifts),))


def register(r, c, tol, step):
    """Find the best direct and reflected poses separately, even for a mirror diagnostic."""
    results = []
    for mirror in (False, True):
        best = None
        for angle in np.arange(0, 360, step):
            u = math.radians(angle)
            x, y = math.cos(u), math.sin(u)
            rot = np.array([[x, -y], [y, x]]).round(15)
            if mirror:
                rot[:, 0] *= -1
            shifts = _translations(r, c, rot, tol)
            scores = _pose_quality(r, c, rot, shifts, tol)
            i = int(np.argmax(scores))
            if best is None or scores[i] > best.score + 1e-9:
                best = Pose(float(scores[i]), rot, shifts[i], float(angle), mirror)
            if best.score > 1 - 1e-10:
                break
        results.append(best)
        if not mirror and best.score > 1 - 1e-10:
            break
    return results[0], results[-1]
