"""Frozen-format evaluation on additional glyphs and independent camera distortions."""

import argparse
import json
from pathlib import Path
from pen_sample import sample
from inkaxis.scan import scan
from inkaxis.evaluation import read, evaluate


def run(folder, mnist, ref, seeds):
    rows = []
    for seed in seeds:
        for wrong in [False, True]:
            part = folder / str(seed)
            sample(part, mnist, seed, photo=True, fault=wrong)
            out = part / ("error" if wrong else "ok")
            data = scan(part / ("fault-photo.jpg" if wrong else "correct-photo.jpg"), out)
            obs = json.loads((out / "ocr.json").read_bytes())["words"]
            expected = ["100", "Ø12", "Ø22" if wrong else "Ø20", "60", "Ø12" if wrong else "Ø10"]
            texts = [w["text"] for w in obs]
            report = evaluate(ref, data, tolerance=0.75, dim_tolerance=0.45)
            codes = set(c for d in report["grade"]["deductions"] for c in d["codes"])
            wanted = (
                {
                    "circle_center_error",
                    "circle_diameter_error",
                    "dimension_measurement_mismatch",
                    "dimension_value_mismatch",
                }
                if wrong
                else set()
            )
            exact = texts == expected
            row = dict(
                seed=seed,
                fault=wrong,
                marks=texts,
                exact=exact,
                score=report["score"],
                codes=sorted(codes),
                read_circles=len(data["views"][0]["circles"]),
                correct=exact
                and codes == wanted
                and report["score"] is not None
                and report["grade"]["status"] == "graded",
            )
            print(seed, wrong, texts, row["read_circles"], row["score"], row["correct"], flush=True)
            rows.append(row)
    (folder / "results.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf8")
    print(len(rows), sum(row["exact"] for row in rows), sum(row["correct"] for row in rows))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("mnist", type=Path)
    p.add_argument("--start", type=int, default=301)
    p.add_argument("--count", type=int, default=12)
    args = p.parse_args()
    run(
        args.folder,
        args.mnist,
        read(Path(__file__).resolve().parents[1] / "examples/hand-answer.json"),
        range(args.start, args.start + args.count),
    )
