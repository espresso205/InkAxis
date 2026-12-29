"""Convert the same file through either installation and compare reopened evidence."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from inkaxis import pipeline
from inkaxis.nx75.storage import digest, atomic_json
from inkaxis.nx75.reader import read_package

CHECK = """import sys
from pathlib import Path
from cad_pipeline import NX_RECIPE
from cad_pipeline.batch import worker
from cad_pipeline.storage import check_drawing
part,out,job=map(Path,sys.argv[1:])
result=worker([part,out,'0','IA-TEST','--upstream-job',job],900,recipe=NX_RECIPE)
if result.returncode:raise RuntimeError(result.stderr[-800:])
check_drawing(out,part.stem,NX_RECIPE)
"""


def compare(root, source, dest):
    a, b = [dest / k for k in ("upstream", "standalone")]
    frozen = dest / (digest(source) + ".step")
    shutil.copyfile(source, frozen)
    subprocess.run(
        [
            str(root / ".venv/Scripts/python.exe"),
            "-X",
            "utf8",
            "-c",
            CHECK,
            str(frozen),
            str(a),
            str(dest / "job"),
        ],
        cwd=root,
        check=True,
    )
    pipeline.convert(
        source, b, title="IA-TEST", engine="nx75", home=root / ".pipeline/nx75", scratch=dest
    )
    return verify_pair(dest, source)


def verify_pair(dest, source):
    a, b = [dest / k for k in ("upstream", "standalone")]
    m, n = [pipeline.verify(f, source) for f in [a, b]]
    left, right = read_package(a), read_package(b)
    hatch_tags = []
    for data in [left, right]:
        tags = {}
        for view in data["views"]:
            evidence = view.get("section_evidence")
            if evidence and evidence.get("section_hatches"):
                ids = evidence["section_hatches"]
                tags[view["id"]] = ids
                # NX runtime tags are allocated per session, preserve counts and compare actual page pixels.
                evidence["section_hatches"] = len(ids)
        hatch_tags.append(tags)
    checks = dict(
        recipe=m["recipe"] == n["recipe"],
        source=m["source_sha256"] == n["source_sha256"],
        review=m["review"] == n["review"],
        views=left["views"] == right["views"],
        bindings=digest(a / "constraints.json") == digest(b / "constraints.json"),
        pages=all(
            name in n["files"] and meta == n["files"][name]
            for name, meta in m["files"].items()
            if name.endswith(".png")
        ),
    )
    record = dict(
        recipe=m["recipe"],
        sha256=m["source_sha256"],
        checks=checks,
        counts=left["nx"]["binding_counts"],
        status=m["review"],
        session_hatch_tags=hatch_tags,
        constraints_sha256=digest(a / "constraints.json"),
        page_sha256=digest(a / "sheet-1.png"),
    )
    atomic_json(dest / "parity.json", record)
    if not all(checks.values()):
        raise ValueError(checks)
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for key in ["root", "source", "scratch"]:
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    dest = Path(tempfile.mkdtemp(dir=args.scratch.resolve(), prefix="parity-"))
    print(dest, flush=True)
    print(json.dumps(compare(args.root.resolve(), args.source.resolve(), dest), ensure_ascii=False))
