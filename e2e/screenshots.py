"""Скриншоты для отчёта: python e2e/screenshots.py (сервер должен работать на http://localhost:8000)."""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).parent))
from conftest import Ui  # noqa: E402

URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
OUT = Path(__file__).resolve().parents[1] / "docs" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)
ASK = "Сәлем! Хочу что-нибудь азиатское, нас двое, до 7 000 ₸"

with sync_playwright() as pw:
    b = pw.chromium.launch()
    for theme in ("light", "dark"):
        for name, w, h in (("desktop", 1440, 900), ("mobile", 390, 844)):
            u = Ui(b, URL, width=w, height=h, theme=theme)
            p = u.page

            def shot(step):
                p.wait_for_timeout(700)
                p.screenshot(path=OUT / f"{name}-{theme}-{step}.png")
            shot("1-home")
            u.say(ASK)
            shot("2-chat")
            n = p.get_by_test_id("bot-message").count()
            p.get_by_role("button", name="Добавить набор").first.click()
            p.wait_for_function("n => document.querySelectorAll('[data-testid=bot-message]').length > n", arg=n)
            if name == "mobile":
                p.get_by_test_id("cart-button").click()
            shot("3-cart")
            p.keyboard.press("Escape")
            for r in ("нет", "доставка к 19:00", "по городу", "ул. Тестовая, 10", "наличными", "подтверждаю"):
                u.say(r)
            shot("4-order")
            u.menu()
            p.wait_for_timeout(300)
            p.get_by_role("navigation").get_by_role("button", name="Рестораны").click()
            shot("5-restaurants")
            p.get_by_test_id("restaurant-card").nth(6).click()
            p.get_by_test_id("dish-card").first.wait_for()
            shot("6-menu")
            u.ctx.close()
    u = Ui(b, URL)
    u.page.get_by_role("radio", name="Қаз").click()
    u.say("Маған екі адамға тамақ керек, 7000 теңгеге дейін, ащы емес")
    u.page.wait_for_timeout(700)
    u.page.screenshot(path=OUT / "desktop-light-7-kazakh.png")
    u.say("какой состав у донера из курицы")
    u.page.get_by_role("button", name="Толығырақ: Донер из курицы").first.click()
    u.page.wait_for_timeout(600)
    u.page.screenshot(path=OUT / "desktop-light-8-details.png")
    # Фаза 1.1: ограничения, лимит с доставкой, время, ночная смена
    for theme, w, h, tag in (("light", 1440, 900, "desktop-light"), ("dark", 390, 844, "mobile-dark")):
        for name, at, lines in (("9-allergy", "2026-12-29T14:00", ["две пиццы маргарита", "да", "нет", "у меня аллергия на молоко"]),
                                ("10-limit", "2026-12-29T14:00", [ASK, "беру первый", "да, добавь", "доставка", "по городу"]),
                                ("11-before-delivery", "2026-12-29T14:00", ["Нас двое, азиатское, до 6000 ₸"]),
                                ("12-time", "2026-12-29T14:00", ["Доставьте к 14:45 два плова из AFSONA"]),
                                ("13-night", "2026-12-29T01:15", ["Подбери ужин на двоих", "До 7 000 ₸"])):
            u = Ui(b, URL, width=w, height=h, theme=theme, at=at)
            for x in lines:
                u.say(x)
            u.page.wait_for_timeout(700)
            u.page.screenshot(path=OUT / f"{tag}-{name}.png")
            u.ctx.close()
    b.close()
print(*sorted(x.name for x in OUT.glob("*.png")), sep="\n")
