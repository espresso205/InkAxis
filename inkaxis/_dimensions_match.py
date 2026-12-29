"""Pair by identity or measured geometry, independently of displayed values."""

import math
from collections import defaultdict, deque
from dataclasses import replace

from scipy.optimize import linear_sum_assignment


def distance(a, b):
    if a.kind != b.kind:
        return math.inf
    if a.span and b.span:
        if a.axis != b.axis:
            return math.inf
        return max(abs(x - y) for x, y in zip(a.span, b.span))
    if a.keys and b.keys:
        if a.keys == b.keys:
            return 0
        if a.keys & b.keys and (len(a.keys) == 1 or len(b.keys) == 1):
            return 0
        return math.inf
    if a.points and b.points:
        return min(max(math.dist(x, y) for x, y in zip(a.points, p)) for p in (b.points, b.points[::-1]))
    if a.anchor and b.anchor:
        return math.dist(a.anchor, b.anchor)
    return math.inf


def merge_split(groups, other):
    """An explicit target group can be supplied as separate identical local callouts."""
    result = list(other)
    for group in groups:
        if len(group.keys) < 2 or group.fields["quantity"] != len(group.keys):
            continue
        members = [
            d
            for d in result
            if d.keys
            and d.keys <= group.keys
            and d.kind == group.kind
            and d.fields["quantity"] == len(d.keys) == 1
        ]
        if len(members) != len(group.keys) or set.union(set(), *(d.keys for d in members)) != group.keys:
            continue
        first = members[0]
        if any(
            d.fields != first.fields
            or d.uncertain
            or d.deferred
            or d.syntax != first.syntax
            or d.measured != first.measured
            for d in members
        ):
            continue
        merged = replace(
            first,
            fields=dict(first.fields, quantity=len(members)),
            targets=tuple(t for d in members for t in d.targets),
            keys=group.keys,
            members=[d.id for d in members],
        )
        result = [d for d in result if d not in members] + [merged]
    return result


def combine_depths(dims):
    """Join a separate depth only when there is one unambiguous matching object."""
    result = list(dims)
    for depth in dims:
        if depth.kind != "depth" or depth.deferred or not depth.keys:
            continue
        related = [d for d in dims if d.kind == "diameter" and not d.deferred and d.keys == depth.keys]
        if len(related) != 1 or "depth" in related[0].fields:
            continue
        if sum(d.kind == "depth" and d.keys == depth.keys for d in dims) != 1:
            continue
        diameter = related[0]
        diameter.fields["depth"] = depth.fields.get("value")
        if "value" in depth.uncertain:
            diameter.uncertain.add("depth")
        diameter.sources["depth"] = depth
        result.remove(depth)
    return result


def assign(refs, cands, tol):
    if not refs or not cands:
        return [], refs, cands
    costs = [[distance(a, b) for b in cands] for a in refs]
    # Make every feasible link less costly than sacrificing one feasible match.
    limit = tol + 1e-8
    penalty = (len(refs) + 1) * limit
    table = [[v if v <= limit else 2 * penalty for v in row] + [penalty] * len(refs) for row in costs]
    rows, cols = linear_sum_assignment(table)
    pairs = [(refs[i], cands[j]) for i, j in zip(rows, cols) if j < len(cands)]
    return (
        pairs,
        [d for d in refs if d not in [r for r, _ in pairs]],
        [d for d in cands if d not in [c for _, c in pairs]],
    )


class Network:
    """Spanning forest of linear constraints, independent in each registered direction."""

    def __init__(self, tol):
        self.tol = tol + 1e-8
        self.edges = defaultdict(list)

    def node(self, axis, coordinate):
        near = [p for p in self.edges if p[0] == axis and abs(p[1] - coordinate) <= self.tol]
        return min(near, key=lambda p: abs(p[1] - coordinate), default=(axis, coordinate))

    def path(self, d):
        if not d.span or d.span[1] - d.span[0] <= self.tol:
            return []
        a, b = [self.node(d.axis, v) for v in d.span]
        search = deque([(a, [])])
        seen = {a}
        while search:
            node, path = search.popleft()
            for nxt, edge in self.edges.get(node, []):
                if nxt in seen:
                    continue
                if nxt == b:
                    return path + [edge]
                seen.add(nxt)
                search.append((nxt, path + [edge]))
        return []

    def add(self, d):
        if not d.span or d.span[1] - d.span[0] <= self.tol:
            return []
        path = self.path(d)
        if path:
            return path
        a, b = [self.node(d.axis, v) for v in d.span]
        if a != b:
            self.edges[a].append((b, d))
            self.edges[b].append((a, d))
        return []


def chain_value(ref, path):
    """Walk the path in reference order, subtracting segments traversed backwards."""
    pos = ref.span[0]
    total = 0.0
    for edge in path:
        low, high = edge.span
        if abs(pos - low) <= abs(pos - high):
            total += edge.fields["value"]
            pos = high
        else:
            total -= edge.fields["value"]
            pos = low
    return total


def chains(cands, tol):
    graph = Network(tol)
    closed = {}
    for d in cands:
        if d.deferred or d.uncertain or not d.span:
            continue
        if d.measured is not None and abs(d.measured - d.fields["value"]) > tol + 1e-8:
            continue
        if abs(d.span[1] - d.span[0] - d.fields["value"]) > tol + 1e-8:
            continue
        path = graph.add(d)
        if len(path) >= 2:
            closed[d.id] = [edge.id for edge in path] + [d.id]
    return graph, closed
