"""Builds the static Hugging Face Space for the live demo.

The Space is a static site: Pyodide runs the bot's own Python code in the visitor's
browser, in demo mode, so it needs no server and no API key.

    python deploy/huggingface/build.py out/space

Then upload everything in out/space to a Space whose README sets `sdk: static`.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).parent
SRC = HERE.parent.parent / "src"


def build(out: Path) -> None:
    if out.exists():
        shutil.rmtree(out)
    (out / "static").mkdir(parents=True)
    for name in ("index.html", "agent.html", "bridge.js", "bridge.py"):
        shutil.copy(HERE / name, out / name)
    shutil.copy(HERE / "SPACE_README.md", out / "README.md")
    static = SRC / "support_bot" / "static"
    for name in ("shop.css", "widget.css", "agent.css", "widget.js", "agent.js", "shop.js"):
        shutil.copy(static / name, out / "static" / name)
    bundle = {
        str(p.relative_to(SRC)): p.read_text("utf-8")
        for p in sorted((SRC / "support_bot").rglob("*"))
        if p.is_file() and "__pycache__" not in p.parts
    }
    (out / "bundle.json").write_text(json.dumps(bundle, ensure_ascii=False), "utf-8")
    print(f"Built {out} with {len(bundle)} package files.")


if __name__ == "__main__":
    build(Path(sys.argv[1] if len(sys.argv) > 1 else "out/space"))
