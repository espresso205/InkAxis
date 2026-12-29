"""Desktop and mobile use the same local HTTP contract. No external calls."""

import json
from pathlib import Path
import re
import secrets
from threading import BoundedSemaphore

from fastapi import FastAPI, UploadFile, Form, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .__main__ import pair
from .nx75.storage import atomic_json
from .pipeline import convert, describe
from .viewer import write_bindings

PHOTO = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff"}
VECTOR = {".json", ".pdf", ".dxf"}
ARTIFACTS = (
    "review.html",
    "bindings.html",
    "drawing.dxf",
    "drawing.pdf",
    "drawing.json",
    "constraints.json",
    "report.json",
    "ocr.json",
    "preview.jpg",
    "manifest.json",
    "drawing.prt",
)
SLOTS = BoundedSemaphore(1)


def _receive(file, dest, exts):
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in exts:
        raise ValueError("不支持该格式，请核对输入类型。")
    target = dest.with_suffix(suffix)
    with target.open("xb") as stream:
        while chunk := file.file.read(1024**2):
            if stream.tell() + len(chunk) > 80 * 1024**2:
                raise ValueError("单个文件不能超过80MB。")
            stream.write(chunk)
    if not target.stat().st_size:
        raise ValueError("输入为空文件。")
    return target


def _public(out):
    result = {
        "job": out.parent.name,
        "files": {n: f"/api/files/{out.parent.name}/{n}" for n in ARTIFACTS if (out / n).is_file()},
    }

    def read(n):
        return json.loads((out / n).read_bytes())

    if (out / "manifest.json").is_file():
        result.update(describe(read("manifest.json")) | {"files": result["files"]})
    if (out / "ocr.json").is_file():
        doc = read("drawing.json")
        result.update(
            words=read("ocr.json")["words"],
            ocr=read("ocr.json")["meta"],
            warnings=doc["warnings"],
            calibrated=doc["source"]["calibrated"],
            calibration=doc["source"]["calibration"],
        )
    if (out / "constraints.json").exists():
        result["bindings"] = read("constraints.json")["counts"]
    if (out / "report.json").exists():
        report = read("report.json")
        result.update(grade=report["grade"], score=report["score"])
    return result


def application(root=None):
    root = Path(root or Path.home() / ".inkaxis" / "jobs").resolve()
    root.mkdir(parents=True, exist_ok=True)
    app = FastAPI(title="InkAxis", version="0.2.0", docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])

    @app.middleware("http")
    async def private(request: Request, call_next):
        if request.method == "POST":
            if request.headers.get("x-inkaxis") != "1" or request.headers.get(
                "sec-fetch-site", "same-origin"
            ) not in ("none", "same-origin"):
                return JSONResponse({"detail": "仅允许本地工作台提交。"}, 403)
            size = request.headers.get("content-length", "")
            if not size.isdecimal() or int(size) > 168 * 1024**2:
                return JSONResponse({"detail": "请求大小无法确认或超过限制。"}, 413)
        res = await call_next(request)
        res.headers.update(
            {
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; frame-ancestors 'self'; object-src 'none'; base-uri 'none'",
            }
        )
        return res

    @app.get("/")
    def index():
        return FileResponse(Path(__file__).with_name("studio.html"))

    @app.get("/api/health")
    def health():
        from .engineering_ocr import model_path

        return {"app": "inkaxis", "version": "0.2.0", "edocr2": model_path().is_file()}

    @app.get("/api/files/{job}/{name}")
    def files(job: str, name: str):
        if not re.fullmatch("[a-f0-9]{32}", job) or name not in ARTIFACTS:
            raise HTTPException(404)
        path = root / job / "result" / name
        if not path.is_file() or root not in path.resolve().parents:
            raise HTTPException(404)
        if path.suffix in (".html", ".jpg", ".pdf"):
            return FileResponse(path)
        return FileResponse(path, filename=name, media_type="application/octet-stream")

    @app.post("/api/process")
    def process(
        source: UploadFile,
        answer: UploadFile | None = None,
        mode: str = Form("scan"),
        engine: str = Form("auto"),
        title: str = Form("PART"),
        options: str = Form("{}"),
        edits: str = Form("{}"),
        reference_layout: str = Form("{}"),
    ):
        if not SLOTS.acquire(False):
            raise HTTPException(409, "有任务正在处理，请稍后提交。")
        try:
            directory = root / secrets.token_hex(16)
            directory.mkdir()
            out = directory / "result"
            if mode == "step":
                src = _receive(source, directory / "part", {".step", ".stp"})
                convert(src, out, title=title, engine=engine)
                write_bindings(out, out)
            elif mode in ("scan", "cad"):
                src = _receive(
                    source, directory / "work", (PHOTO | {".pdf"}) if mode == "scan" else VECTOR
                )
                cfg = json.loads(options)
                mod = json.loads(edits)
                ref_cfg = json.loads(reference_layout)
                if any(not isinstance(k, dict) for k in (cfg, mod, ref_cfg)):
                    raise ValueError("参数应使用JSON对象。")
                if answer is not None:
                    key = _receive(answer, directory / "answer", VECTOR)
                    pair(
                        key,
                        src,
                        out,
                        dict(scan=mode == "scan", edits=mod, cand_layout=cfg, ref_layout=ref_cfg),
                        "手绘图批改" if mode == "scan" else "工程图批改",
                    )
                elif mode == "scan":
                    from .scan import scan

                    scan(src, out, layout=cfg, edits=mod)
                else:
                    raise ValueError("请提供标准答案文件。")
                if (
                    mode == "scan"
                    and json.loads((out / "drawing.json").read_bytes())["source"]["calibrated"]
                ):
                    write_bindings(out, out)
            else:
                raise ValueError("未知模式。")
            data = _public(out)
            atomic_json(directory / "response.json", data)
            return data
        except (TypeError, KeyError, IndexError, ArithmeticError, AttributeError) as exc:
            raise HTTPException(422, "输入或视图配置缺少有效的图纸数据。") from exc
        except (ValueError, OSError, RuntimeError) as exc:
            raise HTTPException(422, str(exc).split("工作目录")[0][:400]) from exc
        finally:
            SLOTS.release()

    return app
