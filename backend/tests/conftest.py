import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core import clock  # noqa: E402
from app.core.engine import Engine  # noqa: E402


class Bot:
    """Гость, который пишет боту. Время Актобе задаётся вручную."""

    def __init__(self, at: str):
        self.now = datetime.fromisoformat(at).replace(tzinfo=clock.AQTOBE)
        self.engine = Engine(ROOT / "data", now=lambda: self.now)
        self.last: dict = {}
        self.sid = "test"

    def say(self, *lines: str) -> dict:
        for line in lines:
            self.last = self.engine.chat(self.sid, line)["reply"]
        return self.last

    def cart(self, **kw) -> dict:
        out = self.engine.cart(self.sid, **kw)
        self.last = out.get("reply", self.last)
        return out["session"]["cart"]

    @property
    def text(self) -> str:
        return self.last["plain"].replace("\u00a0", " ")

    @property
    def session(self) -> dict:
        return self.engine.session(self.sid)["session"]

    @property
    def sets(self) -> list[dict]:
        return next((b["options"] for b in self.last["blocks"] if b["type"] == "sets"), [])

    @property
    def dishes(self) -> list[dict]:
        return next((b["items"] for b in self.last["blocks"] if b["type"] == "dishes"), [])

    @property
    def summary(self) -> dict | None:
        return next((b for b in self.last["blocks"] if b["type"] in {"summary", "order"}), None)

    def state(self):
        return self.engine._load(self.sid)[0]


@pytest.fixture
def bot():
    """Понедельник, 14:00: все рестораны открыты."""
    return Bot("2026-12-28T14:00")


@pytest.fixture
def bot_at():
    return Bot


@pytest.fixture(scope="session")
def catalog():
    return Bot("2026-12-28T14:00").engine.catalog
