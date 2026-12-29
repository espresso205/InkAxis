"""Bidirectional witnesses, not inferred CAD design intent."""

from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path
import re


def from_native(nx, graph, step):
    sha = nx["source_sha256"]
    if not sha == graph["source_sha256"] == step["source_sha256"]:
        raise ValueError("几何、原生图与特征记录的模型摘要不一致。")
    links = {x["id"]: x for x in graph.get("annotation_links", {}).get("rows", [])}
    native = {x["id"]: x for x in nx.get("dimensions", [])}
    checks = {x["id"]: x for x in graph.get("dimensions", [])}
    rev = graph.get("reverse", {})
    face_map = {f["id"]: f for f in step.get("topology", {}).get("faces", [])}
    face_review = {i["id"]: i for i in rev.get("faces", [])}
    holes = {i["id"]: i for i in rev.get("holes", [])}
    hole_dim = defaultdict(set)
    for key, hole in holes.items():
        for name in hole["annotations"]:
            hole_dim[name].add(key)
    reverse = defaultdict(set)
    for key, row in face_review.items():
        for name in row.get("annotations", []):
            reverse[key].add(name)
    dims = []
    for name in sorted(native.keys() | links.keys()):
        d = native.get(name, {})
        record = links.get(name, {})
        measured = checks.get(name, {})
        picks = d.get("association_witnesses", [])
        faces = sorted(set(record.get("faces", [])))
        for f in faces:
            reverse[f].add(name)
        directed = sorted(hole_dim[name])
        if d.get("dimension_type") in ("DiameterDimension", "HoleDimension"):
            directed = sorted(
                set(directed) | {k for k, h in holes.items() if set(faces) & set(h["faces"])}
            )
        constraints = []
        kind = d.get("dimension_type", "Note")
        if "actual_mm" in d:
            constraints.append(
                dict(kind=kind, value=d["actual_mm"], unit="mm", expected=measured.get("expected_mm"))
            )
        affix = " ".join([*d.get("before_text", []), *d.get("after_text", [])])
        for pattern, key, unit in [
            (r"(\d+)\s*[X×]", "quantity", "count"),
            (r"DP\s*([\d.]+)", "depth", "mm"),
            (r"<O>\s*([\d.]+)", "pilot_diameter", "mm"),
            (r"([\d.]+)\s*DEG", "drill_angle", "deg"),
        ]:
            m = re.search(pattern, affix)
            if m:
                constraints.append(dict(kind=key, value=float(m[1]), unit=unit))
        for code, key in (("REV", "back"), ("THRU", "through"), ("FLAT", "flat_bottom")):
            if code in affix:
                constraints.append(dict(kind=key, value=True))
        dims.append(
            dict(
                id=name,
                kind=kind,
                caption=record.get("label", name),
                values=constraints,
                sheet_marks=record.get("marks", []),
                witnesses=picks,
                views=sorted({p["view"] for p in picks if p.get("view")}),
                face_ids=faces,
                hole_ids=directed,
                targets=record.get("targets", []),
                check=measured.get("status"),
                linked=bool(record.get("linked") and faces and set(faces) <= face_map.keys()),
            )
        )
    faces = [
        dict(
            id=k,
            kind=f.get("kind"),
            bounds_mm=f.get("bounds_mm"),
            axis=f.get("axis"),
            diameter_mm=f.get("diameter_mm"),
            neighbors=f.get("neighbors", []),
            annotation_ids=sorted(reverse[k]),
            status=face_review.get(k, {}).get("status", "pending"),
        )
        for k, f in face_map.items()
    ]
    return dict(
        schema="inkaxis/constraints-1",
        source_sha256=sha,
        dimensions=dims,
        faces=faces,
        holes=list(holes.values()),
        counts=dict(
            faces=len(faces),
            holes=len(holes),
            native_dimensions=len(native),
            annotations=len(dims),
            linked=sum(d["linked"] for d in dims),
            faces_with_annotations=sum(bool(x["annotation_ids"]) for x in faces),
        ),
        unresolved=[d["id"] for d in dims if not d["linked"]],
    )


def read_native(folder):
    from .nx75.api import verify

    folder = Path(folder)
    verify(folder)
    return from_native(
        *(
            json.loads((folder / (k + ".json")).read_bytes())
            for k in ("nx-check", "feature-graph", "step")
        )
    )


def from_drawing(drawing):
    """Bind projected entities and dimension witnesses within each view."""
    nodes = []
    controls = []
    for v in drawing["views"]:
        refs = defaultdict(list)
        entities = v.get("circles", []) + v.get("curves", [])
        ids = {x["id"] for x in entities}
        for d in v.get("dimensions", []):
            keys = list(dict.fromkeys([*d.get("targets", []), d.get("target"), d.get("pilot_target")]))
            keys = [x for x in keys if x in ids]
            points = d.get("points", [])
            if not keys and points and d.get("axis") in ("x", "y"):
                axis = 0 if d["axis"] == "x" else 1
                for e in entities:
                    if e.get("layer") in ("center", "hatch"):
                        continue
                    if "center" in e:
                        u = e["center"][axis]
                        radius = e["diameter"] / 2
                        samples = (
                            [u - radius, u + radius]
                            if d.get("binding", {}).get("type") == "extent"
                            else [u]
                        )
                    else:
                        samples = [p[axis] for p in e["points"]]
                        samples = [min(samples), max(samples)]
                    if any(abs(q - p[axis]) < 1e-3 for q in samples for p in points):
                        keys.append(e["id"])
            for key in keys:
                refs[key].append(d["id"])
            controls.append(
                dict(
                    id=d["id"],
                    view=v["id"],
                    kind=d["kind"],
                    value=d.get("value"),
                    measured=d.get("measured"),
                    points=points,
                    entity_ids=keys,
                    annotation=d.get("text"),
                    confidence=d.get("confidence"),
                    limits={
                        k: d[k]
                        for k in ("upper", "lower", "fit", "depth", "quantity", "through")
                        if k in d
                    },
                    linked=bool(keys),
                    source_mark=d.get("ocr_id"),
                    cad_handle=d.get("cad_handle", d.get("dxf_handle")),
                )
            )
        nodes.extend(
            dict(
                id=e["id"],
                view=v["id"],
                kind="circle" if "center" in e else "curve",
                annotation_ids=refs[e["id"]],
                cad_handle=e.get("cad_handle", e.get("dxf_handle")),
            )
            for e in entities
        )
    return dict(
        schema="inkaxis/drawing-constraints-1",
        entities=nodes,
        dimensions=controls,
        counts=dict(
            entities=len(nodes), annotations=len(controls), linked=sum(x["linked"] for x in controls)
        ),
    )
