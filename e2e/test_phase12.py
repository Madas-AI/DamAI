"""Фаза 1.2 в браузере: порции для компании с детьми и лимит на человека. Актобе, 29 декабря 2026 года, 14:00."""
import re

import pytest

DAY = "2026-12-29T14:00"


def norm(locator):
    return re.sub(r"\s+", " ", locator.inner_text())


def test_three_guests_two_children(ui):
    u = ui(at=DAY)
    msg = u.say("Нужно на троих, двое детей, без острого, бюджет 8500 тг, доставка в Нур-Сити")
    text, card = norm(msg), msg.get_by_test_id("set-card").first
    assert "на троих" in text and "Детские порции" in text and "на двоих" not in text
    full = int(re.sub(r"\D", "", norm(card.get_by_test_id("set-full")).split("от")[-1]))
    left = int(re.sub(r"\D", "", norm(card.get_by_test_id("set-left"))))
    assert full <= 8500 and left == 8500 - full and "за город" in norm(card.get_by_test_id("set-full"))
    text = norm(u.say("а подешевле?"))
    assert "на троих" in text and "Детские порции" in text and not u.errors


def test_question_about_the_group_has_working_buttons(ui):
    u = ui(at=DAY)
    p = u.page
    msg = u.say("Нас трое и двое детей, бюджет 15000")
    assert msg.get_by_test_id("set-card").count() == 0
    n = p.get_by_test_id("bot-message").count()
    p.get_by_role("button", name="Всего 5", exact=True).click()
    p.wait_for_function("n => document.querySelectorAll('[data-testid=bot-message]').length > n", arg=n)
    assert "на пятерых" in norm(p.get_by_test_id("bot-message").last)


def test_per_person_limit_reaches_card_and_cart(ui):
    u = ui(at=DAY)
    msg = u.say("Нас двое, хочется плов, на каждого до 3500 тенге")
    assert "3 500 ₸ × 2 = 7 000 ₸" in norm(msg) and "6 780 ₸" in norm(msg.get_by_test_id("set-card").first)
    for x in ("беру", "нет", "самовывоз"):
        u.say(x)
    limit = norm(u.page.get_by_test_id("cart").get_by_test_id("limit"))
    assert "7 000 ₸" in limit and "220 ₸" in limit and "выше" not in limit


@pytest.mark.parametrize("width, theme", [(360, "dark"), (1440, "light")])
def test_kazakh_per_person(ui, width, theme):
    u = ui(at=DAY, width=width, height=800, theme=theme)
    text = norm(u.say("Бізге 4 адамға, әр адамға 3000 теңгеден тамақ керек"))
    assert "3 000 ₸ × 4 = 12 000 ₸" in text and "жетпейді" not in text
    assert not u.overflow() and not u.errors
