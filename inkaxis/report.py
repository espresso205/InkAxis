"""Static offline reports. Embedded input stays data, never HTML or executable code."""

import json
from pathlib import Path


def save(folder, report, reference, candidate, title=None, brief=None):
    folder = Path(folder)
    folder.mkdir(exist_ok=True, parents=True)
    data = dict(report=report, a=reference, b=candidate, title=title or "工程图对照", brief=brief or "")
    packet = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    template = Path(__file__).with_name("review.html").read_text(encoding="utf8")
    (folder / "review.html").write_text(
        template.replace(
            "__PACKET__", packet.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
        ),
        encoding="utf8",
    )
    (folder / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf8"
    )
