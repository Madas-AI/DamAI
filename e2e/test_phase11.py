"""Фаза 1.1 в браузере: ограничения, лимит с доставкой, количество и время. Актобе, 29 декабря 2026 года, 14:00."""
import re

import pytest
from playwright.sync_api import expect

DAY = "2026-12-29T14:00"


def norm(locator):
    return re.sub(r"\s+", " ", locator.inner_text())


def cart_state(p):
    """Корзина на сервере, а не картинка: то, что реально попадёт в заказ."""
    return [re.sub(r"\s+", " ", x) for x in p.get_by_test_id("cart-line").all_inner_texts()]


def test_allergy_blocks_card_button(ui):
    u = ui(at=DAY)
    p = u.page
    u.say("сколько стоит маргарита?")
    u.say("у меня аллергия на молоко")
    n = p.get_by_test_id("bot-message").count()
    p.get_by_role("button", name=re.compile("^В корзину: Пицца «Маргарита»")).first.click()          # старая карточка до аллергии
    p.wait_for_function("n => document.querySelectorAll('[data-testid=bot-message]').length > n", arg=n)
    expect(p.get_by_test_id("bot-message").last).to_contain_text("не подходит")
    expect(p.get_by_test_id("cart-line")).to_have_count(0)
    msg = u.say("сколько стоит маргарита?")
    expect(msg.get_by_test_id("dish-limit").first).to_contain_text("молочное")
    assert not u.errors


def test_new_allergy_flags_cart_and_stops_checkout(ui):
    u = ui(at=DAY)
    p = u.page
    for x in ("две пиццы маргарита", "да", "нет"):
        u.say(x)
    msg = u.say("у меня аллергия на молоко")
    expect(msg).to_contain_text("Убрать?")
    expect(p.get_by_test_id("cart-issue")).to_contain_text("молочное")
    for x in ("самовывоз", "как можно скорее", "kaspi", "подтверждаю, оформляй"):
        u.say(x)
        expect(p.get_by_test_id("order-card")).to_have_count(0)
    expect(p.get_by_test_id("cart-line")).to_have_count(1)
    p.get_by_test_id("bot-message").last.get_by_role("button", name="Убрать", exact=True).click() if p.get_by_role("button", name="Убрать", exact=True).count() else u.say("убрать")
    expect(p.get_by_test_id("cart-line")).to_have_count(0)


def test_set_card_counts_delivery(ui):
    u = ui(at=DAY)
    msg = u.say("Нас двое, азиатское, до 6000 ₸ с доставкой по городу")
    card = msg.get_by_test_id("set-card").first
    full = int(re.sub(r"\D", "", norm(card.get_by_test_id("set-full")).split("от")[-1]))
    left = int(re.sub(r"\D", "", norm(card.get_by_test_id("set-left"))))
    assert full <= 6000 and left == 6000 - full
    msg = u.say("теперь считай без разницы: самовывоз, азиатское на двоих до 6000")
    assert msg.get_by_test_id("set-full").count() == 0


def test_unknown_method_warns_on_card(ui):
    u = ui(at=DAY)
    card = u.say("Нас двое, азиатское, до 6000 ₸").get_by_test_id("set-card").first
    assert "до учёта доставки" in norm(card.get_by_test_id("set-left"))
    assert re.search(r"от 6 180 ₸", norm(card.get_by_test_id("set-full"))) and "180 ₸" in norm(card.get_by_test_id("set-over"))


def test_limit_7000_with_drink_and_delivery(ui):
    u = ui(at=DAY)
    p = u.page
    for x in ("Сәлем! Хочу что-нибудь азиатское, нас двое, до 7 000 ₸", "беру первый", "да, добавь", "доставка"):
        u.say(x)
    msg = u.say("по городу")
    assert "330 ₸" in norm(msg) and "7 330 ₸" in norm(msg)
    cart = p.get_by_test_id("cart")
    assert "выше минимум на 330 ₸" in norm(cart.get_by_test_id("limit")) and "от 7 330 ₸" in norm(cart.get_by_test_id("cart-total"))
    msg = u.say("Убрать «Фьюз Ти»")
    assert "6 380 ₸" in norm(msg) and "от 6 380 ₸" in norm(cart.get_by_test_id("cart-total")) and "до 620 ₸" in norm(cart.get_by_test_id("limit"))
    for x in ("ул. Тестовая, 10", "к 19:00", "наличными"):
        msg = u.say(x)
    card = msg.get_by_test_id("summary-card")
    assert "от 6 380 ₸" in norm(card) and "до 620 ₸" in norm(card.get_by_test_id("limit"))


def test_text_card_and_cart_agree_after_removing_one(ui):
    u = ui(at=DAY)
    p = u.page
    u.say("Хочу три порции плова и один айран")
    msg = u.say("А теперь убери один плов")
    assert "1 порцию" in norm(msg) and "8 670 ₸" in norm(msg.get_by_test_id("set-card")) and "2 × 3 390 ₸" in norm(msg.get_by_test_id("set-card"))
    u.say("да")
    lines = cart_state(p)
    assert len(lines) == 2 and "6 780 ₸" in lines[0] and "1 890 ₸" in lines[1]
    expect(p.get_by_test_id("cart-total")).to_have_text(re.compile(r"^8\s670\s₸$"))
    msg = u.say("убери один плов")
    assert "1 порцию" in norm(msg) and "5 280 ₸" in norm(msg)
    assert "3 390 ₸" in cart_state(p)[0]


def test_time_warning_and_consent(ui):
    u = ui(at=DAY)
    msg = u.say("Доставьте к 14:45 два плова из AFSONA")
    text = norm(msg)
    assert "минимум 60 минут" in text and "15:00" in text and "Точно такого" not in text
    msg = u.say("да")
    assert "15:00" in norm(msg)


def test_night_preorder(ui):
    u = ui(at="2026-12-29T01:15")
    u.say("Подбери ужин на двоих")
    text = norm(u.say("До 7 000 ₸"))
    assert "сегодня уже не успеет" not in text and "предзаказ" in text and "29 декабря, к 10:00" in text


@pytest.mark.parametrize("width, theme", [(360, "light"), (360, "dark"), (768, "light"), (1440, "dark")])
def test_new_rows_fit_every_width(ui, width, theme):
    u = ui(at=DAY, width=width, height=800, theme=theme)
    p = u.page
    u.say("Нас двое, азиатское, до 6000 ₸")
    assert not u.overflow()
    for x in ("беру первый", "да", "доставка"):
        u.say(x)
    p.wait_for_timeout(600)                                  # панель корзины выезжает справа: меряем конечное положение, а не кадр анимации
    assert not u.overflow()
    u.say("у меня аллергия на сою")
    if width < 1280:
        p.get_by_test_id("cart-button").click()
        p.wait_for_timeout(400)
    expect(p.get_by_test_id("cart-issue").first).to_be_visible()
    assert not u.overflow() and not u.errors


def test_kazakh_rows(ui):
    u = ui(at=DAY)
    p = u.page
    p.get_by_role("radio", name="Қаз").click()
    card = u.say("Екі адамға азиялық ас, 6000 теңгеге дейін").get_by_test_id("set-card").first
    assert "жеткізусіз" in norm(card) and "6 180 ₸ бастап" in norm(card)
