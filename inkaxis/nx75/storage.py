"""Atomic publication, operating system lock and content binding."""

import errno
import hashlib
import json
import os
import time
from contextlib import contextmanager
from pathlib import PureWindowsPath, Path
from tempfile import NamedTemporaryFile
from . import NX_RECIPE, NX_RECIPES


def atomic_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(data)
        except BaseException:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def atomic_json(path, value):
    atomic_bytes(
        path, (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    )


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@contextmanager
def writer(root, *, wait_seconds=0):
    root.mkdir(parents=True, exist_ok=True)
    # OS releases this lock on process exit, including an unclean exit.
    with (root / "writer.lock").open("a+b") as lock:
        deadline = time.monotonic() + wait_seconds
        while True:
            lock.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as error:
                if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ValueError(f"Another pipeline is writing to {root}") from error
                time.sleep(min(0.25, remaining))
        yield


def check_drawing(directory, sha, recipe=NX_RECIPE):
    """Verify the binding to the source as well as all recorded output bytes."""
    manifest = json.loads((directory / "manifest.json").read_bytes())
    if (
        manifest["schema"] != "step-drawing/1"
        or manifest["source_sha256"] != sha
        or manifest["recipe"] != recipe
    ):
        raise ValueError(f"Incorrect drawing identity at {directory}")
    files = manifest["files"]
    required = {"drawing.dxf", "drawing.pdf", "sheet-1.png", "model.json"}
    if recipe not in NX_RECIPES:
        raise ValueError("Unsupported NX recipe")
    from .nx_audit import validate_package

    root = directory.resolve()
    for name, metadata in files.items():
        relative = PureWindowsPath(name)
        if (
            relative.anchor
            or not relative.parts
            or ".." in relative.parts
            or relative.as_posix() != name
            or relative.name != name
            or ":" in name
            or relative.is_reserved()
        ):
            raise ValueError(f"Invalid artifact name {name!r}")
        path = directory / name
        if not path.resolve().is_relative_to(root):
            raise ValueError(f"Artifact escapes drawing directory: {name!r}")
        if path.stat().st_size != metadata["bytes"] or digest(path) != metadata["sha256"]:
            raise ValueError(f"Artifact digest mismatch at {path}")
    if not required.issubset(files):
        raise ValueError(f"Incomplete drawing manifest at {directory}")
    required.update(validate_package(directory, manifest, sha))
    if not required.issubset(files):
        raise ValueError(f"Incomplete drawing manifest at {directory}")
    if manifest.get("constraints_schema") or "constraints.json" in files:
        from ..constraints import from_native

        if "constraints.json" not in files:
            raise ValueError("Missing native constraint graph")

        def read(name):
            return json.loads((directory / (name + ".json")).read_bytes())

        computed = from_native(read("nx-check"), read("feature-graph"), read("step"))
        if read("constraints") != computed:
            raise ValueError("Native geometry and constraints differ")
    return manifest
