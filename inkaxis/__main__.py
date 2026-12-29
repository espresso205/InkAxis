"""墨衡工坊｜工程制图生成、核验与作业对照。"""

import argparse
import json
from pathlib import Path
import sys


def layout(file):
    return json.loads(Path(file).read_text(encoding="utf-8-sig")) if file else None


def pair(a, b, folder, config, title=None, brief=None):
    from .evaluation import evaluate, read
    from .report import save
    from .nx75.storage import digest

    if Path(a).samefile(b):
        raise ValueError("答案与待评图指向同一文件，请提供独立输入。")
    ref = read(a, layout(config.get("ref_layout")))
    cand = read(b, layout(config.get("cand_layout")))
    res = evaluate(
        ref,
        cand,
        tolerance=config.get("tolerance", 0.25),
        dim_tolerance=config.get("dim_tolerance", 0.05),
        angle_step=config.get("angle_step", 90),
        allow_mirror=config.get("allow_mirror", False),
    )

    def fingerprint(p):
        path = Path(p)
        return digest(path / "manifest.json" if path.is_dir() else path)

    res["input_hashes"] = {"reference": fingerprint(a), "candidate": fingerprint(b)}
    for k in ("ref_layout", "cand_layout"):
        if config.get(k):
            res["input_hashes"][k] = fingerprint(config[k])
    if res["input_hashes"]["reference"] == res["input_hashes"]["candidate"]:
        res["issues"].append(
            dict(code="same_bytes", severity="review", message="输入文件字节完全相同，只可用于自检。")
        )
        res["counts"]["review"] = res["counts"].get("review", 0) + 1
        if res["status"] == "consistent":
            res["status"] = "review"
    save(folder, res, ref, cand, title=title, brief=brief)
    return dict(
        status=res["status"],
        geometry=res["geometry"]["score"],
        dimensions=res["dimensions"]["score"],
        counts=res["counts"],
        circles=res["circles"],
    )


def batch(file, folder):
    from collections import Counter
    from html import escape
    from .nx75.storage import atomic_json

    rows = []
    spec = layout(file)
    if not isinstance(spec, list) or not spec:
        raise ValueError("批量清单应为非空数组。")
    for i, entry in enumerate(spec, 1):
        key = f"{i:02d}"
        row = {"case": key, "title": str(entry.get("title", key)) if isinstance(entry, dict) else key}
        try:
            cfg = dict(entry)
            for k in ("ref_layout", "cand_layout", "reference", "candidate"):
                if cfg.get(k):
                    cfg[k] = file.parent / cfg[k]
            row.update(
                pair(
                    cfg["reference"], cfg["candidate"], folder / key, cfg, row["title"], cfg.get("brief")
                )
            )
        except Exception as exc:
            row.update(status="rejected", reason=str(exc))
        rows.append(row)
    summary = {"total": len(rows), "counts": dict(Counter(r["status"] for r in rows)), "cases": rows}
    atomic_json(folder / "summary.json", summary)
    links = []
    names = {
        "consistent": "已比项目一致",
        "differences": "发现差异",
        "review": "复核",
        "rejected": "输入失败",
        "unscorable": "无法比较",
    }
    for r in rows:
        text = escape(r["title"])
        if r["status"] != "rejected":
            text = f'<a href="{r["case"]}/review.html">{text}</a>'
        links.append(f"<li>{text}　{names[r['status']]}　{escape(r.get('reason', ''))}</li>")
    (folder / "index.html").write_text(
        '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>作业批改汇总</title><style>body{max-width:800px;margin:6% auto;padding:18px;font:16px/2 Microsoft YaHei;color:#183747}a{color:#00766d}</style><h1>墨衡工坊｜工程图复核</h1><p>共'
        + str(len(rows))
        + "份，含未读出与待人工复核的作业。</p><ol>"
        + "".join(links)
        + "</ol>",
        encoding="utf8",
    )
    return dict(total=summary["total"], counts=summary["counts"])


def main(argv=None):
    parser = argparse.ArgumentParser(prog="inkaxis", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("doctor", help="检查本机NX7.5环境")
    convert = sub.add_parser("convert", help="从STEP生成NX图包")
    for cmd in [check, convert]:
        cmd.add_argument("--home", type=Path)
        cmd.add_argument("--scratch", type=Path)
    convert.add_argument("source", type=Path)
    convert.add_argument("output", type=Path)
    convert.add_argument("--title", default="PART")
    convert.add_argument("--keep", action="store_true")
    audit = sub.add_parser("verify", help="校验NX图包及外部STEP绑定")
    audit.add_argument("folder", type=Path)
    audit.add_argument("--source", type=Path)
    compare = sub.add_parser("evaluate", help="将待评图与答案比对并导出HTML和JSON")
    compare.add_argument("reference", type=Path)
    compare.add_argument("candidate", type=Path)
    compare.add_argument("--ref-layout", type=Path)
    compare.add_argument("--cand-layout", type=Path)
    compare.add_argument("--title")
    compare.add_argument("--tolerance", type=float, default=0.25)
    compare.add_argument("--dim-tolerance", type=float, default=0.05)
    compare.add_argument("--angle-step", type=float, default=90)
    compare.add_argument("--allow-mirror", action="store_true")
    many = sub.add_parser("batch", help="逐份评测，失败样本保留在清单内")
    many.add_argument("file", type=Path)
    for cmd in [many, compare]:
        cmd.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        from .nx75 import api

        if args.command == "doctor":
            api.preflight(args.home, args.scratch)
            result = {"status": "ready"}
        elif args.command in ("convert", "verify"):
            m = (
                api.verify(args.folder, args.source)
                if args.command == "verify"
                else api.convert(
                    args.source,
                    args.output,
                    title=args.title,
                    home=args.home,
                    scratch=args.scratch,
                    keep=args.keep,
                )
            )
            result = dict(
                status=m["review"],
                source_sha256=m["source_sha256"],
                recipe=m["recipe"],
                source_checked=bool(args.source),
                files=len(m["files"]),
            )
        elif args.command == "batch":
            result = batch(args.file, args.output)
        else:
            result = pair(args.reference, args.candidate, args.output, vars(args), args.title)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        if result.get("status") == "unscorable" or (
            args.command == "batch" and any(result["counts"].get(k) for k in ("rejected", "unscorable"))
        ):
            return 2
        return 0
    except Exception as exc:
        print(f"InkAxis｜{type(exc).__name__}｜{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
