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

    def settings(key):
        value = config.get(key)
        return value if isinstance(value, dict) else layout(value)

    def drawing(path, config):
        if Path(path).suffix.lower() == ".dxf" and not config:
            config = {"scale": 1.0, "views": [{"id": "main", "role": "unknown"}]}
        return read(path, config)

    if Path(b).suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".tiff", ".tif") or config.get(
        "scan"
    ):
        from .scan import scan

        cand = scan(b, folder, layout=settings("cand_layout"), edits=settings("edits"))
    else:
        cand = drawing(b, settings("cand_layout"))
    ref = drawing(a, settings("ref_layout"))
    photo = cand.get("source", {}).get("kind") == "scan"
    res = evaluate(
        ref,
        cand,
        tolerance=config.get("tolerance")
        if config.get("tolerance") is not None
        else (0.75 if photo else 0.25),
        dim_tolerance=config.get("dim_tolerance")
        if config.get("dim_tolerance") is not None
        else (0.45 if photo else 0.05),
        angle_step=config.get("angle_step", 90),
        allow_mirror=config.get("allow_mirror", False),
    )

    def fingerprint(p):
        path = Path(p)
        return digest(
            path / ("manifest.json" if (path / "manifest.json").exists() else "drawing.json")
            if path.is_dir()
            else path
        )

    res["input_hashes"] = {"reference": fingerprint(a), "candidate": fingerprint(b)}
    for k in ("ref_layout", "cand_layout"):
        if config.get(k) and not isinstance(config[k], dict):
            res["input_hashes"][k] = fingerprint(config[k])
    if res["input_hashes"]["reference"] == res["input_hashes"]["candidate"]:
        res["issues"].append(
            dict(code="same_bytes", severity="review", message="输入文件字节完全相同，只可用于自检。")
        )
        res["counts"]["review"] = res["counts"].get("review", 0) + 1
        res["grade"].update(
            score=None,
            summary="两份输入完全相同，仅供自检。",
            status="self_check",
            breakdown=[],
            deductions=[],
        )
        res["score"] = None
        if res["status"] == "consistent":
            res["status"] = "review"
    save(folder, res, ref, cand, title=title, brief=brief)
    return dict(
        status=res["status"],
        score=res["score"],
        grade_status=res["grade"]["status"],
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
    convert = sub.add_parser("convert", help="从STEP生成NX图包或独立三视图")
    for cmd in [check, convert]:
        cmd.add_argument("--home", type=Path)
        cmd.add_argument("--scratch", type=Path)
    convert.add_argument("source", type=Path)
    convert.add_argument("output", type=Path)
    convert.add_argument("--title", default="PART")
    convert.add_argument("--engine", choices=["auto", "nx75", "occt"], default="auto")
    convert.add_argument("--keep", action="store_true")
    audit = sub.add_parser("verify", help="校验图包及外部STEP绑定")
    audit.add_argument("folder", type=Path)
    audit.add_argument("--source", type=Path)
    compare = sub.add_parser("evaluate", help="将待评图与答案比对并导出HTML和JSON")
    compare.add_argument("reference", type=Path)
    compare.add_argument("candidate", type=Path)
    compare.add_argument("--ref-layout", type=Path)
    compare.add_argument("--cand-layout", type=Path)
    compare.add_argument("--title")
    compare.add_argument("--tolerance", type=float)
    compare.add_argument("--dim-tolerance", type=float)
    compare.add_argument("--angle-step", type=float, default=90)
    compare.add_argument("--allow-mirror", action="store_true")
    bind = sub.add_parser("bind", help="导出几何与尺寸的双向关联")
    bind.add_argument("source", type=Path)
    photo = sub.add_parser("scan", help="拍照转DXF，可同时对照标准答案批改")
    photo.add_argument("source", type=Path)
    photo.add_argument("--answer", type=Path)
    photo.add_argument("--layout", dest="cand_layout", type=Path)
    photo.add_argument("--ref-layout", type=Path)
    photo.add_argument("--edits", type=Path)
    photo.add_argument("--width-mm", type=float)
    photo.add_argument("--ocr-mode", choices=["auto", "hand", "print"])
    serve = sub.add_parser("serve", help="本机拍照批改与出图工作台")
    serve.add_argument("--port", type=int, default=8732)
    serve.add_argument("--root", type=Path)
    many = sub.add_parser("batch", help="逐份评测，失败样本保留在清单内")
    many.add_argument("file", type=Path)
    for cmd in [many, compare, photo, bind]:
        cmd.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        from .nx75 import api

        if args.command == "doctor":
            api.preflight(args.home, args.scratch)
            result = {"status": "ready"}
        elif args.command in ("convert", "verify"):
            from . import pipeline

            m = (
                pipeline.verify(args.folder, args.source)
                if args.command == "verify"
                else pipeline.convert(
                    args.source,
                    args.output,
                    title=args.title,
                    engine=args.engine,
                    home=args.home,
                    scratch=args.scratch,
                    keep=args.keep,
                )
            )
            result = pipeline.describe(m)
            result["source_checked"] = bool(args.source)
        elif args.command == "serve":
            import uvicorn
            from .studio import application

            uvicorn.run(application(args.root), host="127.0.0.1", port=args.port)
            return 0
        elif args.command == "bind":
            from .viewer import write_bindings

            result = write_bindings(args.source, args.output)["counts"]
        elif args.command == "scan":
            from .scan import scan

            cfg = dict(vars(args), scan=True)
            cfg["cand_layout"] = layout(args.cand_layout) or {}
            if args.width_mm is not None:
                cfg["cand_layout"]["width_mm"] = args.width_mm
            if args.ocr_mode:
                cfg["cand_layout"]["ocr_mode"] = args.ocr_mode
            if args.answer:
                result = pair(args.answer, args.source, args.output, cfg, "手绘作业批改")
            else:
                data = scan(
                    args.source,
                    args.output,
                    layout=cfg["cand_layout"]
                    if isinstance(cfg["cand_layout"], dict)
                    else layout(args.cand_layout),
                    edits=layout(args.edits),
                )
                result = dict(
                    status="generated" if data["source"]["calibrated"] else "unscaled",
                    source=data["source"],
                    warnings=data["warnings"],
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
