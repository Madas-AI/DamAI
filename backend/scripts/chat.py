"""Диалог в терминале: python scripts/chat.py [--now 2026-12-28T14:00] [реплика ...]"""
import argparse
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.core import clock  # noqa: E402
from app.core.engine import Engine  # noqa: E402
from app.core.render import render_text  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument("--now")
p.add_argument("lines", nargs="*")
a = p.parse_args()
fixed = datetime.fromisoformat(a.now).replace(tzinfo=clock.AQTOBE) if a.now else None
e = Engine(ROOT / "data", now=(lambda: fixed) if fixed else clock.now)
for line in a.lines or iter(lambda: input("> "), ""):
    if line == "#":
        e.reset("cli", "ru")
        print("\n" + "=" * 60)
        continue
    if a.lines:
        print("\n>>>", line)
    print(render_text(e.chat("cli", line)["reply"]))
