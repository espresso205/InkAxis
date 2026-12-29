"""One public STEP entry. Keep native NX and geometric HLR packages distinct."""

import json
import os
from pathlib import Path
import tempfile

from .constraints import from_drawing, read_native
from .io2d import load_drawing
from .nx75 import api
from .nx75.storage import atomic_json, digest

HLR = "inkaxis.orthographic.v1"


def verify(folder, source=None):
    folder = Path(folder)
    manifest = json.loads((folder / "manifest.json").read_bytes())
    if manifest.get("schema") != HLR:
        return api.verify(folder, source)
    files = manifest["files"]
    required = {"drawing.pdf", "drawing.dxf", "drawing.json"}
    if manifest.get("engine") != "OCCT" or not required <= files.keys() <= required | {
        "constraints.json"
    }:
        raise ValueError("投影图包清单不完整。")
    if manifest.get("constraints_schema") and "constraints.json" not in files:
        raise ValueError("缺少约束表。")
    for name, meta in files.items():
        f = folder / name
        if f.is_symlink() or f.stat().st_size != meta["bytes"] or digest(f) != meta["sha256"]:
            raise ValueError(f"{name}与清单不匹配。")
    data = load_drawing(folder / "drawing.json")
    if data["source"]["sha256"] != manifest["source_sha256"] or (
        source and digest(Path(source)) != manifest["source_sha256"]
    ):
        raise ValueError("STEP与图纸来源不匹配。")
    if "constraints.json" in files and from_drawing(data) != json.loads(
        (folder / "constraints.json").read_bytes()
    ):
        raise ValueError("投影尺寸与图元不匹配。")
    if (
        data["sheet"] != manifest["sheet"]
        or data["projection"] != manifest["projection"]
        or data["warnings"] != manifest["warnings"]
    ):
        raise ValueError("图幅、投影或检查项不匹配。")
    return manifest


def convert(source, output, *, engine="auto", title="PART", home=None, scratch=None, keep=False):
    source = Path(source).resolve(strict=True)
    output = Path(output).resolve()
    if not source.is_file() or source.suffix.lower() not in (".step", ".stp"):
        raise ValueError("请选择STEP或STP文件。")
    if output.exists():
        raise FileExistsError("输出位置已存在，请指定新目录。")
    if engine not in ("auto", "nx75", "occt"):
        raise ValueError("未知出图引擎。")
    if not 1 <= len(title.strip()) <= 48 or any(c in title for c in '\n\r\\/:*?"<>|'):
        raise ValueError("标题须为1至48个字符且不含路径符号。")
    fallback = None
    if engine != "occt":
        if engine == "nx75" or home or os.getenv("CAD_NX75_HOME"):
            try:
                return api.convert(source, output, title=title, home=home, scratch=scratch, keep=keep)
            except (RuntimeError, OSError, ValueError) as exc:
                if engine == "nx75" or output.exists():
                    raise
                fallback = "NX原生出图未通过，已独立投影。" + str(exc).split("工作目录")[0]
        else:
            fallback = "未配置NX环境，已独立投影。"
    from .orthographic import convert_step

    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / "drawing"
        m = convert_step(source, stage, title=title)
        data = load_drawing(stage / "drawing.json")
        graph = from_drawing(data)
        f = stage / "constraints.json"
        atomic_json(f, graph)
        m["files"][f.name] = {"bytes": f.stat().st_size, "sha256": digest(f)}
        m["constraints_schema"] = graph["schema"]
        if fallback:
            m["fallback"] = fallback
        atomic_json(stage / "manifest.json", m)
        verify(stage, source)
        stage.rename(output)
    return m


def bindings(source):
    root = Path(source)
    if root.is_dir() and (root / "manifest.json").exists():
        if verify(root).get("schema") != HLR:
            return read_native(root)
    return from_drawing(load_drawing(root / "drawing.json" if root.is_dir() else root))


def describe(m):
    return dict(
        status=m.get("review", m.get("status")),
        engine=m.get("engine", "NX7.5"),
        source_sha256=m["source_sha256"],
        recipe=m.get("recipe", m["schema"]),
        warnings=m.get("warnings", []),
        fallback=m.get("fallback"),
        files=len(m["files"]),
    )
