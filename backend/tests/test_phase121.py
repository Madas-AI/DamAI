"""Доработка 1.2.1: уточнения состава компании. Изменение («придёт ещё один взрослый») отличаем от нового итога («теперь нас трое»).

Каждый пример — новый диалог, Актобе, 29 декабря 2026 года, 14:00.
"""
import re

import pytest

DAY = "2026-12-29T14:00"
EACH = "Двое взрослых и двое детей, до 3500 на каждого"
TOTAL = "Двое взрослых, двое детей, бюджет 12 000 на всех"
EACH_KK = "Екі ересек және екі бала, әр адамға 3500 теңгеден"


@pytest.fixture
def bot(bot_at):
    return bot_at(DAY)


def group(bot):
    s = bot.state()
    return s.people, s.kids, s.budget


def m(n):
    return f"{n:,}".replace(",", " ") + " ₸"


def cart(bot):
    return {x["id"]: x["qty"] for g in bot.session["cart"]["groups"] for x in g["lines"]}


def check_sets(bot, people, kids, budget):
    """Карточки: порции по числу гостей, детские отдельно, сумма пересчитана по базе независимо от ядра."""
    c = bot.engine.catalog
    assert bot.sets, bot.text
    for o in bot.sets:
        dishes = [(c.get(x["id"]), x["qty"]) for x in o["lines"]]
        eat = [(d, q) for d, q in dishes if d.meal]
        total = sum(d.price * q for d, q in dishes)
        assert sum(d.serves * q for d, q in eat) == people, [d.name for d, _ in eat]
        assert sum(q for d, q in eat if d.kind == "kids") == kids
        assert o["total"] == total <= budget and o["left"] == budget - total
        assert m(total) in bot.text


CHANGES = [
    # из файла 1.2.1
    ("Придёт ещё один взрослый", 5, 2), ("Добавь ещё одного взрослого", 5, 2), ("Один ребёнок не придёт", 3, 1), ("Минус один ребёнок", 3, 1), ("Один взрослый не придёт", 3, 2),
    ("Тағы бір ересек келеді", 5, 2), ("Бір бала келмейді", 3, 1),
    # перефразировки
    ("придёт ещё один ребёнок", 5, 3), ("ещё двое детей присоединятся", 6, 4), ("к нам присоединится взрослый", 5, 2), ("плюс один взрослый", 5, 2), ("подойдут ещё двое взрослых", 6, 2),
    ("взрослый не сможет прийти", 3, 2), ("минус взрослый", 3, 2), ("убери одного ребёнка", 3, 1), ("ребёнок заболел, не придёт", 3, 1), ("один из детей не придёт", 3, 1), ("одного ребёнка не будет", 3, 1),
    ("двое детей не придут", 2, 0), ("дети не придут", 2, 0), ("придёт ещё один человек", 5, 2), ("один человек не придёт", 3, 2), ("детей на одного меньше", 3, 1), ("взрослых на одного больше", 5, 2),
    ("придут ещё взрослый и ребёнок", 6, 3), ("один взрослый не придёт, но придёт ещё один ребёнок", 4, 3), ("минус один ребёнок, плюс один взрослый", 4, 1), ("муж не придёт", 3, 2), ("приедет ещё подруга", 5, 2),
    ("Двое не придут: взрослый и ребёнок", 2, 1), ("-1 ребёнок", 3, 1), ("один гость отказался", 3, 2), ("оба ребёнка не придут", 2, 0), ("остались только взрослые", 2, 0), ("на одного ребёнка больше", 5, 3), ("нас стало больше на двоих", 6, 2),
    # казахский и русская раскладка
    ("Тагы бир ересек келеди", 5, 2), ("Бир бала келмейди", 3, 1), ("Тағы екі бала келеді", 6, 4), ("бір ересек келмейді", 3, 2), ("минус бір бала", 3, 1), ("екі бала қосылады", 6, 4), ("бір баланы алып таста", 3, 1),
    ("тағы бір адам келеді", 5, 2), ("балалар келмейді", 2, 0),
]


@pytest.mark.parametrize("change, people, kids", CHANGES)
def test_change_by_amount_with_per_person_limit(bot, change, people, kids):
    bot.say(EACH)
    assert group(bot) == (4, 2, 14000)
    bot.say(change)
    budget = 3500 * people
    assert group(bot) == (people, kids, budget) and bot.state().per_person == 3500, bot.text
    assert m(budget) in bot.text
    assert re.search(rf"гостей {people}\b|барлығы {people} адам", bot.text), bot.text
    check_sets(bot, people, kids, budget)


@pytest.mark.parametrize("change, people, kids", CHANGES[:7] + [("придёт ещё один ребёнок", 5, 3), ("балалар келмейді", 2, 0)])
def test_change_by_amount_with_total_budget(bot, change, people, kids):
    bot.say(TOTAL)
    assert group(bot) == (4, 2, 12000)
    bot.say(change)
    assert group(bot) == (people, kids, 12000) and bot.state().per_person is None
    check_sets(bot, people, kids, 12000)


@pytest.mark.parametrize("total, people, kids", [
    ("теперь нас трое, из них один ребёнок", 3, 1), ("Нас будет шестеро, трое детей", 6, 3), ("всего пятеро, трое детей", 5, 3), ("нас теперь пятеро", 5, 2), ("теперь трое взрослых и один ребёнок", 4, 1),
    ("Енді үшеуміз, оның біреуі бала", 3, 1), ("Енди ушеумиз, онын биреуи бала", 3, 1), ("один ребёнок не придёт, теперь нас трое", 3, 1), ("придёт ещё один взрослый, всего нас пятеро", 5, 2),
    # новое число только одной группы: другая сохраняется
    ("детей будет трое", 5, 3), ("взрослых теперь трое", 5, 2), ("вместо двоих детей будет один", 3, 1), ("детей не двое, а трое", 5, 3), ("Балалар саны үшеу", 5, 3),
])
def test_new_total_is_not_a_change(bot, total, people, kids):
    bot.say(EACH, total)
    assert group(bot) == (people, kids, 3500 * people), bot.text
    check_sets(bot, people, kids, 3500 * people)


def test_children_named_after_the_total_are_part_of_it(bot):
    bot.say("нас четверо, до 14000", "двое детей")
    assert group(bot) == (4, 2, 14000)


# ---------------------------------------------------------------- противоречия
@pytest.mark.parametrize("q", ["Нас 4 человека, из них 5 детей. Бюджет 18000", "Нас четверо, пятеро детей, бюджет 18000", "Біз төртеуміз, оның бесеуі бала, 18000 теңгеге дейін"])
def test_more_children_than_guests_is_asked(bot, q):
    bot.say(q)
    assert bot.state().people is None and bot.state().budget == 18000
    assert not bot.sets and not bot.dishes and bot.text.count("?") == 1
    bot.say("Всего пятеро, трое детей")
    assert group(bot) == (5, 3, 18000)
    check_sets(bot, 5, 3, 18000)


def test_answers_to_the_contradiction(bot):
    bot.say("Нас 4 человека, из них 5 детей. Бюджет 30000")
    snap = bot.engine.sessions.load(bot.sid)
    seen = set()
    for b in bot.last["quick"]:
        bot.engine.sessions.save(bot.sid, snap)
        bot.say(b["send"])
        p, k, budget = group(bot)
        assert budget == 30000 and p and 0 <= k <= p and bot.sets, (b, bot.text)
        seen.add((p, k))
    assert len(seen) == 2
    bot.engine.sessions.save(bot.sid, snap)
    bot.say("да")                                                   # «да» ничего не уточняет
    assert not bot.sets and bot.state().people is None and "?" in bot.text


@pytest.mark.parametrize("start, change", [(EACH, "трое детей не придут"), (EACH, "пятеро взрослых не придут"), (EACH, "минус 10 человек"), (EACH_KK, "үш бала келмейді"), ("Двое взрослых, до 3500 на каждого", "двое взрослых не придут")])
def test_impossible_change_is_asked_and_nothing_changes(bot, start, change):
    bot.say(start)
    before = group(bot)
    bot.say(change)
    assert group(bot) == before, bot.text
    assert bot.text.count("?") == 1 and not bot.sets
    bot.say("да")
    assert not cart(bot)
    bot.say("всего трое, один ребёнок")
    assert group(bot) == (3, 1, 10500)


def test_total_that_leaves_no_adults_is_asked(bot):
    bot.say(EACH, "нас теперь двое")
    assert bot.state().people == 2 and not bot.sets and bot.text.count("?") == 1
    bot.say("1")
    assert group(bot) == (2, 1, 7000)


def test_change_before_the_group_is_known(bot):
    bot.say("один ребёнок не придёт")
    assert bot.state().people is None and "?" in bot.text and not bot.sets


# ---------------------------------------------------------------- остальные условия сохраняются
def test_limits_zone_and_budget_type_survive(bot):
    bot.say("Двое взрослых и двое детей, до 4500 на каждого, без острого, аллергия на орехи, доставка за город", "один ребёнок не придёт")
    s = bot.state()
    assert group(bot) == (3, 1, 13500) and (s.per_person, s.spice, s.allergies, s.checkout.method, s.checkout.zone) == (4500, "none", ["nuts"], "delivery", "suburb")
    c = bot.engine.catalog
    for o in bot.sets:
        assert not any(c.get(x["id"]).spicy or "nuts" in c.get(x["id"]).allergens for x in o["lines"])
        full = o["total"] + (0 if o["total"] >= 15000 else 600)
        assert o["with_delivery"] == full <= 13500 and o["left"] == 13500 - full


def test_topic_and_vegetarian_guests_survive(bot):
    bot.say("нас четверо, один не ест мясо, до 16000", "придёт ещё один взрослый")
    assert bot.state().people == 5 and bot.state().veg_guests == 1
    bot.engine.reset(bot.sid)
    bot.say("Нас двое, по 3500 на человека, хотим плов", "придёт ещё один взрослый")
    assert group(bot) == (3, 0, 10500) and bot.sets[0]["total"] == 10170


def test_food_edits_are_not_guest_changes(bot):
    bot.say(EACH)
    for q in ("добавь ещё один плов", "добавь ребёнку сок", "убери один плов", "ещё 2 айрана", "без лука", "один не ест мясо", "один ребёнок не ест рыбу", "одному ребёнку без лука", "добавь ещё один", "убери один", "ещё один вариант"):
        bot.say(q)
        assert group(bot)[0] == 4 and bot.state().kids == 2, (q, group(bot), bot.text)


# ---------------------------------------------------------------- корзина
def test_cart_is_never_changed_by_itself(bot):
    bot.say(EACH, "беру", "нет")
    before = cart(bot)
    bot.say("придёт ещё один взрослый")
    assert cart(bot) == before and group(bot) == (5, 2, 17500)
    assert re.search(r"[Кк]орзину не менял", bot.text) and m(17500) in bot.text
    c = bot.engine.catalog
    assert len(bot.sets) == 1 and sum(c.get(x["id"]).serves * x["qty"] for x in bot.sets[0]["lines"] if c.get(x["id"]).meal) == 1      # предлагаем только недостающую порцию
    extra = bot.sets[0]["total"]
    money = bot.session["cart"]["subtotal"]
    assert bot.sets[0]["left"] == 17500 - money - extra and m(money + extra) in bot.text       # остаток по всему заказу, а не по одной добавке
    snap = bot.engine.sessions.load(bot.sid)
    for q in ("оформить заказ", "нет"):                              # это не согласие на добавку
        bot.say(q)
        assert cart(bot) == before, q
        bot.engine.sessions.save(bot.sid, snap)
    bot.say("да")
    assert bot.session["cart"]["subtotal"] == money + extra <= 17500
    assert sum(c.get(i).serves * q for i, q in cart(bot).items() if c.get(i).meal) == 5


@pytest.mark.parametrize("change, people, kids", [("один ребёнок не придёт", 3, 1), ("Бір бала келмейді", 3, 1), ("минус один взрослый", 3, 2), ("теперь нас трое, из них один ребёнок", 3, 1)])
def test_cart_with_extra_portions_is_only_reported(bot, change, people, kids):
    bot.say(EACH, "беру", "нет")
    before = cart(bot)
    bot.say(change)
    assert cart(bot) == before and group(bot) == (people, kids, 3500 * people) and not bot.sets
    assert re.search(r"не менял|өзгерткен жоқпын", bot.text) and m(3500 * people) in bot.text


def test_change_in_the_middle_of_checkout(bot):
    bot.say(EACH, "беру", "нет", "доставка", "по городу")
    assert bot.state().pending == "address"
    before = cart(bot)
    bot.say("один ребёнок не придёт")                               # не адрес
    s = bot.state()
    assert s.people == 3 and s.checkout.address is None and s.checkout.zone == "city" and cart(bot) == before
    bot.say("оформить заказ")
    assert cart(bot) == before and bot.state().pending in {"address", "over_total"}


def test_several_changes_in_a_row(bot):
    bot.say(EACH)
    for change, want in (("придёт ещё один взрослый", (5, 2, 17500)), ("один ребёнок не придёт", (4, 1, 14000)), ("Тағы бір бала келеді", (5, 2, 17500)), ("минус двое взрослых", (3, 2, 10500)), ("общий бюджет 9000", (3, 2, 9000)),
                         ("придёт ещё один взрослый", (4, 2, 9000)), ("теперь нас трое, из них один ребёнок", (3, 1, 9000))):
        bot.say(change)
        assert group(bot) == want, (change, bot.text)
        check_sets(bot, *want)


def test_all_channels_get_the_same_answer(bot):
    """Локальная имитация webhook: в сеть ничего не уходит."""
    from app.adapters.whatsapp import WhatsAppAdapter
    sent = []
    wa = WhatsAppAdapter(bot.engine, sent.append)
    for n, text in enumerate((EACH, "придёт ещё один взрослый", "Бір бала келмейді", "трое детей не придут")):
        wa.handle({"entry": [{"changes": [{"value": {"messages": [{"id": f"wamid.{n}", "from": "70000000000", "type": "text", "text": {"body": text}}]}}]}]})
        bot.say(text)
        body = sent[-1]["interactive"]["body"]["text"] if sent[-1]["type"] == "interactive" else sent[-1]["text"]["body"]
        assert body.replace("\u00a0", " ") == bot.text
