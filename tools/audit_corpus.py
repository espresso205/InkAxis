"""Reconcile all R10 cases with their independent source files; retain failures."""

import argparse
from collections import Counter
from pathlib import Path
import tempfile
from zipfile import ZipFile
import json

from inkaxis.nx75.api import verify


def describe(folder, step):
    verified = verify(folder, step)

    def read(name):
        return json.loads((folder / f"{name}.json").read_bytes())

    review = read("upstream-review")
    links = read("feature-graph").get("annotation_links", {}).get("rows", [])
    coverage = review.get("feature_coverage", {})
    return dict(
        status=verified["review"],
        source_sha256=verified["source_sha256"],
        solids=read("model")["solids"],
        dimensions=review["dimension_count"],
        verified=review["dimensions_verified"],
        annotations=len(links),
        linked=sum(bool(row.get("linked")) for row in links),
        views=len(read("nx-check")["views"]),
        mode=coverage.get("mode"),
        total=coverage.get("total"),
        resolved=coverage.get("resolved"),
        issues=review["issues"],
    )


def audit(archive, models, index):
    out = []
    with ZipFile(archive) as z, tempfile.TemporaryDirectory() as tmp:
        for i, meta in enumerate(json.loads(index.read_bytes())):
            key = meta["part"]
            row = dict(part=key, name=meta["title"], origin=meta.get("source"))
            try:
                folder = Path(tmp) / str(i)
                folder.mkdir()
                prefix = "BenchCAD-T5-cutting-assembly" if key == "assembly" else f"part_{key}"
                for n in z.namelist():
                    p = Path(n)
                    if len(p.parts) == 3 and prefix == p.parent.name and not n.endswith("/"):
                        dest = folder / p.name
                        if dest.resolve().parent != folder.resolve() or dest.exists() or ":" in p.name:
                            raise ValueError("Invalid package path")
                        dest.write_bytes(z.read(n))
                sha = meta["source_sha256"]
                if len(sha) != 64 or set(sha) - set("0123456789abcdef"):
                    raise ValueError("Invalid STEP digest")
                row.update(describe(folder, models / sha[:2] / (sha + ".step")))
                if sha != row["source_sha256"]:
                    raise ValueError("Incorrect STEP in index")
            except Exception as exc:
                row.update(status="rejected", reason=str(exc))
            out.append(row)
    return dict(total=len(out), counts=dict(Counter(x["status"] for x in out)), cases=out)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for k in ["archive", "models", "index", "output"]:
        p.add_argument(k, type=Path)
    a = p.parse_args()
    result = audit(a.archive, a.models, a.index)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf8")
    print(result["counts"])
    if not result["total"] or result["counts"].get("rejected"):
        raise SystemExit(2)
