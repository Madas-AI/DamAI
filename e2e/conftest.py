"""Поднимает настоящий сервер (FastAPI + собранный фронтенд) и Chromium. Перед запуском: npm run build."""
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
NOON = "2026-12-28T14:00"


@pytest.fixture(scope="session")
def server(tmp_path_factory):
    assert (ROOT / "frontend/dist/index.html").exists(), "Сначала соберите фронтенд: cd frontend && npm run build"
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "DATABASE_PATH": str(tmp_path_factory.mktemp("db") / "e2e.sqlite3"), "RATE_LIMIT_PER_MINUTE": "1000"}
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.asgi:app", "--port", str(port), "--log-level", "warning"], cwd=ROOT / "backend", env=env)
    url = f"http://127.0.0.1:{port}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(80):
        try:
            opener.open(url + "/api/health", timeout=1)
            break
        except OSError:
            time.sleep(0.1)
    yield url
    proc.terminate()
    proc.wait(5)


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


class Ui:
    """Гость в браузере. Время Актобе выставляется через настройки, как это сделает жюри."""

    def __init__(self, browser, url, width=1440, height=900, theme="light", at=NOON):
        self.ctx = browser.new_context(viewport={"width": width, "height": height}, color_scheme=theme, locale="ru-RU", has_touch=width < 1024,
                                       permissions=["clipboard-read", "clipboard-write"])
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(10_000)
        self.errors: list[str] = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)
        self.page.goto(url)
        self.page.get_by_test_id("scenario").first.wait_for()
        self.width = width
        if at:
            self.set_time(at)

    def menu(self):
        if self.width < 1024 and not self.page.get_by_role("dialog").count():
            self.page.get_by_role("button", name="Меню").click()

    def set_time(self, at):
        self.menu()
        self.page.get_by_role("button", name="Настройки").click()
        self.page.fill("#test-time", at)
        self.page.get_by_role("button", name="Применить").click()
        self.page.get_by_role("dialog").wait_for(state="detached")

    def say(self, text):
        n = self.page.get_by_test_id("bot-message").count()
        self.page.fill("#message", text)
        self.page.press("#message", "Enter")
        self.page.wait_for_function("n => document.querySelectorAll('[data-testid=bot-message]').length > n && !document.querySelector('[data-testid=typing]')", arg=n)
        return self.page.get_by_test_id("bot-message").last

    def overflow(self):
        """Элементы, вылезающие за край экрана (кроме намеренных горизонтальных лент)."""
        return self.page.evaluate("""() => {
          const w = document.documentElement.clientWidth, bad = [];
          if (document.documentElement.scrollWidth > w) bad.push('page ' + document.documentElement.scrollWidth);
          for (const e of document.querySelectorAll('main *, [role=dialog] *, aside *')) {
            const r = e.getBoundingClientRect();
            if (!r.width || e.closest('.no-bar') || e.closest('svg') || e.closest('.sr-only')) continue;
            if (r.right > w + 1 || r.left < -1) bad.push(e.tagName + '.' + String(e.className).slice(0, 60) + ' ' + Math.round(r.left) + '..' + Math.round(r.right));
          }
          return bad.slice(0, 5) }""")


@pytest.fixture
def ui(browser, server):
    opened = []

    def make(**kw):
        u = Ui(browser, server, **kw)
        opened.append(u)
        return u
    yield make
    for u in opened:
        u.ctx.close()
