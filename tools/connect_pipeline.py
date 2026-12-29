"""Attach the common worker to a local 3dto2dpipeline installation, preserving its edits."""

from pathlib import Path
import argparse
from inkaxis.bridge import options
from inkaxis.nx75.storage import atomic_json

BATCH = """    if recipe == NX_RECIPE and (ROOT / ".pipeline/inkaxis.json").is_file():
        from .inkaxis_adapter import dispatch
        return dispatch(ROOT, ["inkaxis.nx75.worker", *args], timeout=timeout, capture=True)
"""
CLI = """    command = list(sys.argv[1:] if argv is None else argv)
    if command[:1] == ["inkaxis"]:
        from cad_pipeline.inkaxis_adapter import dispatch
        return dispatch(Path(__file__).resolve().parent, ["inkaxis", *command[1:]]).returncode
"""
ADAPTER = '''"""Local connector to the configured InkAxis worker. No vendor code here."""
import json
from pathlib import Path
import subprocess

from . import NX_RECIPE


def dispatch(root, argv, timeout=None, capture=False):
    config = Path(root) / ".pipeline/inkaxis.json"
    cfg = json.loads(config.read_bytes())
    if cfg["recipe"] != NX_RECIPE:
        raise ValueError("Mismatched InkAxis recipe")
    import os
    import tempfile
    scratch=os.getenv("INKAXIS_SCRATCH",tempfile.gettempdir())
    code = ("from inkaxis.nx75 import NX_RECIPE; "
            "import runpy,sys; "
            "expected=sys.argv.pop(1); "
            "NX_RECIPE==expected or sys.exit('Mismatched InkAxis worker'); "
            "sys.argv.pop(0); "
            "runpy.run_module(sys.argv[0],run_name='__main__',alter_sys=True)")
    return subprocess.run(
        [cfg["python"], "-X", "utf8", "-c", code, cfg["recipe"], *map(str,argv)],
        env=dict(os.environ, PYTHONPATH=cfg["source"], PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
                 CAD_NX75_HOME=os.getenv("CAD_NX75_HOME",cfg["home"]), INKAXIS_SCRATCH=scratch,
                 INKAXIS_OCCT_PYTHON=cfg["python"]),
        timeout=timeout, capture_output=capture, encoding="utf8", errors="replace",
    )
'''


def connect(root):
    root = Path(root).resolve(strict=True)
    cfg = options(root)
    if cfg["recipe"] not in (root / "cad_pipeline/__init__.py").read_text(encoding="utf8"):
        raise ValueError("Unsupported NX recipe")
    patch = [
        (root / "cad_pipeline/batch.py", "def worker(args, timeout, recipe=RECIPE):\n", BATCH),
        (root / "pipeline.py", "def main(argv=None):\n", CLI),
    ]
    changes = []
    for path, marker, addition in patch:
        before = path.read_bytes()
        nl = "\r\n" if b"\r\n" in before else "\n"
        key = marker.replace("\n", nl).encode()
        delta = addition.replace("\n", nl).encode()
        if before.count(key) != 1:
            raise ValueError(f"Unsupported entrypoint {path.name}")
        if delta not in before:
            changes.append((path, before.replace(key, key + delta)))
    adapter = root / "cad_pipeline/inkaxis_adapter.py"
    if adapter.exists() and adapter.read_text(encoding="utf8") != ADAPTER:
        raise ValueError("Existing adapter was edited")
    adapter.write_text(ADAPTER, encoding="utf8", newline="\n")
    for path, payload in changes:
        path.write_bytes(payload)
    atomic_json(root / ".pipeline/inkaxis.json", cfg)
    print(f"Connected {len(changes)} entry points to {cfg['recipe']}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    connect(p.parse_args().root)
