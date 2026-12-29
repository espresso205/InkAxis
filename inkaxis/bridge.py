"""Public adapter for an existing R10 batch installation."""

from pathlib import Path
import os
import sys

from .nx75 import NX_RECIPE


def options(root):
    root = Path(root).resolve()
    return dict(
        recipe=NX_RECIPE,
        python=str(Path(sys.executable).resolve()),
        source=str(Path(__file__).resolve().parents[1]),
        home=str(Path(os.environ.get("CAD_NX75_HOME", root / ".pipeline/nx75")).resolve()),
    )
