"""Standalone STEP to orthographic teaching drawings using Open CASCADE."""

from __future__ import annotations

import json
import tempfile
from hashlib import sha256
from pathlib import Path

from ._io_circles import recover_circles
from ._ortho_layout import arrange, fit_scale


def _save(path, obj):
    path.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def _layout(drawing, *, pdf=False):
    regions = []
    for view in drawing["views"]:
        box = [round(x + (-3 if k < 2 else 3), 6) for k, x in enumerate(view["box"])]
        regions.append({"id": view["id"], "role": view["role"], "page": 1, "box": box})
    layers = {
        "frame": "ignore",
        "legend": "ignore",
        "annotation": "ignore",
        "visible": "visible",
        "hidden": "hidden",
        "center": "center",
    }
    if pdf:
        layers["dimension"] = "ignore"
    return {"sheet": drawing["sheet"], "projection": "first", "views": regions, "layer_map": layers}


def convert_step(source, output, *, title="PART"):
    """Publish drawing.json, drawing.dxf, drawing.pdf and return the independent manifest.

    All geometric lengths in JSON are in millimetres at model scale.  The DXF model
    space is a plotted A3 sheet.  The returned layout can be used with load_drawing.
    """
    try:
        import OCP

        from ._ortho_project import read_step, views
        from ._ortho_sheet import save_sheet
    except ImportError as exc:
        raise RuntimeError("独立三视图转换需要安装 cadquery-ocp-novtk、ezdxf 和 PyMuPDF。") from exc
    path = Path(source)
    raw = path.read_bytes()
    if not raw or b"ISO-10303-21" not in raw[:8192].upper():
        raise ValueError("文件缺少 STEP 交换格式文件头。")
    out = Path(output)
    if (out / "nx-check.json").exists():
        raise ValueError("输出目录已有 NX 图纸，请为独立投影选择另一目录。")
    title = " ".join(str(title).split()) or "PART"
    source_hash = sha256(raw).hexdigest()
    body, model = read_step(raw)
    scale = fit_scale(model["size_mm"])
    warnings = []
    planes = list(views(body, model, scale, warnings))
    if not any(v["curves"] or v["circles"] for v in planes):
        raise ValueError("模型未生成可用投影边。")
    for v in planes:
        if recover_circles(v):
            warnings.append(f"{v['id']} 有投影曲线拟合成整圆，请核对直径及其来源。")
    arrange(planes, model, scale, warnings)
    drawing = {
        "id": path.stem,
        "title": title,
        "units": "mm",
        "projection": "first",
        "sheet": {"format": "A3", "width": 420, "height": 297, "title_block": True, "scale": scale},
        "views": planes,
        "warnings": warnings,
        "geometry_readable": True,
        "dimensions_readable": any(v["dimensions"] for v in planes),
        "source": {"kind": "step_hlr", "name": path.name, "sha256": source_hash, "engine": "OCCT"},
    }
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".orthographic-", dir=out) as tmp:
        stage = Path(tmp)
        verified = save_sheet(stage, drawing)
        _save(stage / "drawing.json", drawing)
        files = {}
        for name in ("drawing.dxf", "drawing.pdf", "drawing.json"):
            data = (stage / name).read_bytes()
            files[name] = {"sha256": sha256(data).hexdigest(), "bytes": len(data)}
        manifest = {
            "schema": "inkaxis.orthographic.v1",
            "engine": "OCCT",
            "ocp_version": OCP.__version__,
            "status": "review" if warnings else "generated",
            "title": title,
            "source": path.name,
            "source_sha256": source_hash,
            "model": model,
            "sheet": drawing["sheet"],
            "projection": "first",
            "layout": _layout(drawing),
            "pdf_layout": _layout(drawing, pdf=True),
            "files": files,
            "views": [
                {
                    "id": v["id"],
                    "role": v["role"],
                    "box": v["box"],
                    "hlr": v["hlr"],
                    "curves": len(v["curves"]),
                    "circles": len(v["circles"]),
                    "dimensions": len(v["dimensions"]),
                }
                for v in planes
            ],
            "dimensions": sum(len(v["dimensions"]) for v in planes),
            "warnings": warnings,
            "verified_dxf_dimensions": verified,
            "scope": "教学投影。外形、可见整圆与可布置的定位尺寸，未校验制造完整性。",
        }
        _save(stage / "manifest.json", manifest)
        for name in (*files, "manifest.json"):
            (stage / name).replace(out / name)
    return manifest
