"""Public NX boundary. Only conversion and preflight require Windows/NX."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from .storage import check_drawing, digest


def verify(folder, source=None):
    """Recheck file digests and NX witnesses, optionally bind an external STEP."""
    folder = Path(folder)
    manifest = json.loads((folder / "manifest.json").read_bytes())
    sha = digest(Path(source)) if source is not None else manifest["source_sha256"]
    return check_drawing(folder, sha, manifest["recipe"])


def _invoke(home, scratch, *args):
    if sys.platform != "win32":
        raise OSError("生成图纸需要Windows和NX7.5。已有图纸可离线评测。")
    home = home or os.getenv("CAD_NX75_HOME")
    if not home:
        raise ValueError("请设置CAD_NX75_HOME或传入--home，指向已配置的NX7.5工具目录。")
    env = dict(
        os.environ,
        CAD_NX75_HOME=str(Path(home).resolve(strict=True)),
        PYTHONUTF8="1",
        INKAXIS_SCRATCH=str(scratch),
        INKAXIS_OCCT_PYTHON=os.getenv("INKAXIS_OCCT_PYTHON", sys.executable),
        PYTHONPATH=str(Path(__file__).resolve().parents[2]),
    )
    result = subprocess.run(
        [sys.executable, "-m", "inkaxis.nx75.worker", *map(str, args)],
        cwd=scratch,
        env=env,
        stdin=subprocess.DEVNULL,
        check=False,
    )
    if result.returncode:
        detail = "NX拒绝出图" if result.returncode == 3 else "NX任务失败"
        raise RuntimeError(f"{detail}，返回码{result.returncode}。工作目录为{scratch}")


def _root(scratch):
    root = Path(scratch or os.getenv("INKAXIS_SCRATCH") or tempfile.gettempdir()).resolve()
    if not str(root).isascii():
        raise ValueError("NX7.5需要短英文临时路径，请指定--scratch。")
    root.mkdir(parents=True, exist_ok=True)
    return root


def preflight(home=None, scratch=None):
    _invoke(home, _root(scratch), "--check")


def convert(source, output, *, title="PART", home=None, scratch=None, keep=False):
    """Stage STEP in a short path, run x86 NX, then verify before publication."""
    output = Path(output).resolve()
    if output.exists():
        raise FileExistsError(f"目标已存在，请另选空路径。{output}")
    source = Path(source).resolve(strict=True)
    if source.suffix.lower() not in {".stp", ".step"} or not source.is_file():
        raise ValueError("输入必须为STEP或STP文件。")
    if not title.strip() or len(title) > 48 or any(c in title for c in '\n\r\\/:*?"<>|'):
        raise ValueError("标题长度为1至48个字符，不能含路径符号。")
    stage = Path(tempfile.mkdtemp(prefix="ia-", dir=_root(scratch)))
    sha = digest(source)
    staged = stage / (sha + ".step")
    shutil.copyfile(source, staged)
    _invoke(home, stage, staged, stage / "out", "0", title, "--upstream-job", stage / "job")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        final = Path(temp) / "drawing"
        shutil.copytree(stage / "out", final)
        manifest = verify(final, source)
        if output.exists():
            raise FileExistsError(output)
        final.rename(output)
    if not keep:
        shutil.rmtree(stage, ignore_errors=True)
    return manifest
