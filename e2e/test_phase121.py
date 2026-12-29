"""Доработка 1.2.1 в браузере: состав компании меняется по ходу одного разговора. Актобе, 29 декабря 2026 года, 14:00."""
import re

DAY = "2026-12-29T14:00"


def norm(text):
    return re.sub(r"\s+", " ", text)


def money(text):
    """Последняя сумма в строке."""
    return int(re.sub(r"\D", "", re.findall(r"\d[\d  ]*(?= ₸)", norm(text))[-1]))


def test_guests_change_during_one_conversation(ui):
    u, seen = ui(at=DAY), []
    p, cart = u.page, u.page.get_by_test_id("cart")
    p.on("response", lambda r: seen.append(r.json()["session"]) if "/api/chat" in r.url else None)

    def state():
        s = seen[-1]
        return s["people"], s["kids"], s["budget"]

    def children(text):
        """Сколько детских порций названо в ответе."""
        named = re.search(r"Детские порции: (.+?)\. ", text)
        return sum(int(q or 1) for q in re.findall(r"«[^»]+»(?: × (\d+))?", named[1])) if named else 0

    def offer(say, people, kids, budget, *words):
        msg = u.say(say)
        text = norm(msg.inner_text())
        assert state() == (people, kids, budget), (say, state(), text)
        assert all(w in text for w in words) and children(text) == kids, (say, text)
        cards = msg.get_by_test_id("set-card")
        assert cards.count(), say
        for card in cards.all():
            sums = [money(x) for x in card.locator("li").all_inner_texts()]
            total = money(card.locator("div.border-t > div").first.inner_text())
            assert total == sum(sums) <= budget and money(card.get_by_test_id("set-left").inner_text().split("₸")[0] + "₸") == budget - total, (say, sums)
        return msg

    def press(msg, name):
        n = p.get_by_test_id("bot-message").count()
        msg.get_by_role("button", name=name).click()
        p.wait_for_function("n => document.querySelectorAll('[data-testid=bot-message]').length > n && !document.querySelector('[data-testid=typing]')", arg=n)

    offer("Двое взрослых и двое детей, до 3500 на каждого, без рыбы", 4, 2, 14000, "3 500 ₸ × 4 = 14 000 ₸")
    offer("Придёт ещё один взрослый", 5, 2, 17500, "гостей 5, из них детей 2", "3 500 ₸ × 5 = 17 500 ₸", "на пятерых")
    offer("Один ребёнок не придёт", 4, 1, 14000, "гостей 4, из них детей 1", "3 500 ₸ × 4 = 14 000 ₸", "на четверых")

    text = norm(u.say("Нас 4 человека, из них 5 детей").inner_text())          # противоречие: один вопрос, набора нет
    assert "гостей 4, а детей 5" in text and text.count("?") == 1 and p.get_by_test_id("bot-message").last.get_by_test_id("set-card").count() == 0
    last = offer("Всего пятеро, трое детей", 5, 3, 17500, "на пятерых")

    total = money(last.get_by_test_id("set-card").first.locator("div.border-t > div").first.inner_text())
    press(last, "Беру первый")
    assert seen[-1]["cart"]["subtotal"] == total

    msg = u.say("Придёт ещё один взрослый")                                    # корзину меняет только гость
    text = norm(msg.inner_text())
    assert state() == (6, 3, 21000) and "Корзину не менял" in text and seen[-1]["cart"]["subtotal"] == total
    addon = msg.get_by_test_id("set-card")
    price = money(addon.locator("div.border-t > div").first.inner_text())
    assert addon.count() == 1 and money(addon.get_by_test_id("set-left").inner_text()) == 21000 - total - price
    press(msg, "Да, добавить")
    assert seen[-1]["cart"]["subtotal"] == total + price
    limit = norm(cart.get_by_test_id("limit").inner_text())
    assert "21 000 ₸" in limit and "выше" not in limit
    p.wait_for_timeout(600)                                                    # корзина выезжает с анимацией
    assert not u.overflow() and not u.errors
