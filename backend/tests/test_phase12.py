"""Фаза 1.2: число гостей с подгруппами и бюджет на человека.

Каждый пример — новый диалог, Актобе, 29 декабря 2026 года, 14:00.
"""
import re

import pytest

DAY = "2026-12-29T14:00"


@pytest.fixture
def bot(bot_at):
    return bot_at(DAY)


def group(bot):
    s = bot.state()
    return s.people, getattr(s, "kids", None), s.budget


def portions(bot, option):
    """Фактические порции: всего и детских. Детское блюдо — раздел детского меню в базе."""
    c = bot.engine.catalog
    eat = [(c.get(x["id"]), x["qty"]) for x in option["lines"] if c.get(x["id"]).meal]
    return sum(d.serves * q for d, q in eat), sum(q for d, q in eat if d.kind == "kids")


def full(bot, option, zone):
    """Итог с курьером, посчитанный независимо от ядра."""
    sums = {}
    for x in option["lines"]:
        sums[x["restaurant"]] = sums.get(x["restaurant"], 0) + bot.engine.catalog.get(x["id"]).price * x["qty"]
    free = {"city": 7000, "suburb": 15000}[zone]
    return sum(v + (0 if v >= free else 600) for v in sums.values())


def m(n):
    return f"{n:,}".replace(",", " ") + " ₸"


# ================================================================ 1. число гостей и подгруппы
@pytest.mark.parametrize("q, people, kids, budget", [
    ("Нас трое, из них двое детей, бюджет 9500 тг", 3, 2, 9500),
    ("Нужно на троих, двое детей, без острого, бюджет 8500 тг, доставка в Нур-Сити", 3, 2, 8500),
    ("Двое детей и я, всего нас трое, до 9500", 3, 2, 9500),
    ("нас 3 человека, 2 ребёнка, бюджет 9500", 3, 2, 9500),
    ("нас трое, включая двоих детей, до 9500", 3, 2, 9500),
    ("на четверых, двое из них дети, бюджет 12000", 4, 2, 12000),
    ("ужин на 4 человека, в том числе ребенок, до 14000", 4, 1, 14000),
    ("нас трое с ребёнком, до 9000", 3, 1, 9000),
    ("семья из 5 человек, трое детей, до 20000", 5, 3, 20000),
    ("нас пятеро, двое взрослых, остальные дети, до 20000", 5, 3, 20000),
    # перечислены только отдельные группы: складываем
    ("Нас 2 взрослых и 2 детей, до 16000 тенге", 4, 2, 16000),
    ("двое взрослых и трое детей, бюджет 20000", 5, 3, 20000),
    ("взрослый и двое детей, до 9000", 3, 2, 9000),
    ("я и двое детей, до 9000", 3, 2, 9000),
    ("мы с мужем и ребёнок, до 10000", 3, 1, 10000),
    ("мы с женой и двое детей, 14000 тенге", 4, 2, 14000),
    ("нас двое и ещё двое детей, до 14000", 4, 2, 14000),
    ("нас двое плюс ребёнок, до 10000", 3, 1, 10000),
    ("обед для двоих детей до 7000", 2, 2, 7000),
    ("нас четверо: я, муж и двое детей, до 14000", 4, 2, 14000),
    ("взрослых 2, детей 3, бюджет 20000", 5, 3, 20000),
    ("двое взрослых, ребёнок 5 лет и ребёнок 7 лет, до 15000", 4, 2, 15000),
    ("компания из 6 человек, половина дети, до 24000", 6, 3, 24000),
    ("Мы с детьми, нас пятеро, детей трое, до 18000", 5, 3, 18000),
    # казахский, в том числе русской раскладкой
    ("Біз үшеуміз, оның екеуі бала, 9500 теңгеге дейін", 3, 2, 9500),
    ("Биз ушеумиз, екеуи бала, 9500 тенгеге дейин", 3, 2, 9500),
    ("Екі ересек және екі бала, 16000 теңгеге дейін", 4, 2, 16000),
    ("Үш адамға, екеуі бала, ащы емес, 8500 теңге, Нұр-Ситиге жеткізу", 3, 2, 8500),
    # дети без слова «дети» не появляются
    ("нас трое, до 9000", 3, 0, 9000),
    ("нас четверо, один не ест мясо, до 15000", 4, 0, 15000),
    ("нас 12, офисный обед, бюджет 40 000 ₸", 12, 0, 40000),
])
def test_group_size(bot, q, people, kids, budget):
    bot.say(q)
    assert group(bot) == (people, kids, budget), bot.text[:300]
    if bot.state().pending == "spice":
        bot.say("без разницы")
    assert bot.sets, bot.text[:300]
    for o in bot.sets:
        eat, small = portions(bot, o)
        assert eat >= people and small == kids, (eat, small, [x["name"] for x in o["lines"]])


@pytest.mark.parametrize("q", ["Нас трое, из них двое детей, бюджет 9500 тг", "Біз үшеуміз, оның екеуі бала, 9500 теңгеге дейін"])
def test_first_example_text(bot, q):
    bot.say(q)
    assert re.search(r"на троих|3 адамға", bot.text) and re.search(r"[Дд]етск|[Бб]алалар", bot.text)
    assert not re.search(r"на двоих|2 адамға", bot.text)
    assert all(o["total"] <= 9500 for o in bot.sets)


def test_second_example_counts_suburb_delivery(bot):
    bot.say("Нужно на троих, двое детей, без острого, бюджет 8500 тг, доставка в Нур-Сити")
    s = bot.state()
    assert (s.spice, s.checkout.method, s.checkout.zone) == ("none", "delivery", "suburb")
    assert bot.sets
    for o in bot.sets:
        cost = full(bot, o, "suburb")
        assert portions(bot, o) == (3, 2) and cost <= 8500 and o["left"] == 8500 - cost and o["with_delivery"] == cost
        assert not any(bot.engine.catalog.get(x["id"]).spicy for x in o["lines"])
        assert m(cost) in bot.text


def test_cheaper_keeps_the_group(bot):
    bot.say("Нужно на троих, двое детей, без острого, бюджет 8500 тг, доставка в Нур-Сити")
    first = min(full(bot, o, "suburb") for o in bot.sets)
    bot.say("а подешевле?")
    assert group(bot) == (3, 2, 8500) and bot.state().spice == "none"
    for o in bot.sets:
        assert portions(bot, o) == (3, 2)
    assert min(full(bot, o, "suburb") for o in bot.sets) < first or "нет" in bot.text
    bot.say("другой вариант")
    assert group(bot) == (3, 2, 8500) and all(portions(bot, o) == (3, 2) for o in bot.sets)


def test_no_suitable_set_is_said_plainly(bot):
    bot.say("Нас трое, двое детей, без острого, бюджет 4500 тг, доставка в Нур-Сити")
    assert group(bot) == (3, 2, 4500)
    assert re.search(r"не получится|нужно минимум", bot.text)
    least = min(full(bot, o, "suburb") for o in bot.sets)
    assert least > 4500 and m(least) in bot.text and m(least - 4500) in bot.text
    assert portions(bot, bot.sets[0]) == (3, 2)


@pytest.mark.parametrize("q, answer, people, kids", [
    ("Нас трое и двое детей, бюджет 15000", "всего пятеро", 5, 2),
    ("Нас трое и двое детей, бюджет 15000", "всего 3", 3, 2),
    ("Нас двое, двое детей, до 14000", "4", 4, 2),
    ("ужин на пятерых с детьми, до 20000", "двое", 5, 2),
    ("Біз үшеуміз және екі бала, 15000 теңгеге дейін", "барлығы 5", 5, 2),
])
def test_ambiguous_group_gets_one_question(bot, q, answer, people, kids):
    bot.say(q)
    assert bot.text.count("?") == 1 and not bot.sets and bot.last["quick"]
    bot.say(answer)
    assert group(bot)[:2] == (people, kids)
    if bot.state().pending == "spice":
        bot.say("без разницы")
    assert bot.sets and portions(bot, bot.sets[0]) == (people, kids)


def test_buttons_of_the_question_work(bot):
    bot.say("Нас трое и двое детей, бюджет 15000")
    snap = bot.engine.sessions.load(bot.sid)
    got = set()
    for b in bot.last["quick"]:
        bot.engine.sessions.save(bot.sid, snap)
        bot.say(b["send"])
        got.add(bot.state().people)
    assert got == {3, 5}


@pytest.mark.parametrize("q, answer, kids", [("ужин на пятерых с детьми, до 20000", "Все обычные", 0), ("5 адамға балалармен, 20000 теңгеге дейін", "Балалар порциясы керек емес", 0),
                                             ("5 адамға балалармен, 20000 теңгеге дейін", "2", 2), ("ужин на пятерых с детьми, до 20000", "1", 1)])
def test_unknown_number_of_children_is_asked(bot, q, answer, kids):
    bot.say(q)
    assert not bot.sets and bot.state().pending == "kids" and answer in {b["send"] for b in bot.last["quick"]}
    bot.say(answer)
    assert group(bot) == (5, kids, 20000) and not bot.state().exclude and portions(bot, bot.sets[0]) == (5, kids)


def test_family_with_children_asks_the_total(bot):
    bot.say("мы семья с двумя детьми, до 15000")
    assert bot.state().people is None and bot.state().budget == 15000 and "дет" in bot.text and bot.text.count("?") == 1
    bot.say("четверо")
    assert group(bot) == (4, 2, 15000)


def test_later_changes_of_the_group(bot):
    bot.say("Нас трое, из них двое детей, бюджет 9500 тг")
    bot.say("нас будет четверо")
    assert group(bot) == (4, 2, 9500)
    bot.say("придёт ещё один человек")
    assert group(bot) == (5, 2, 9500)
    bot.say("дети не придут")
    assert group(bot) == (3, 0, 9500)


def test_child_portions_follow_restaurant_and_restrictions(bot):
    bot.say("Нас трое, один ребёнок, у него аллергия на молоко, до 12000")
    assert group(bot)[:2] == (3, 1)
    r = bot.engine.talk._bare()
    for o in bot.sets:
        assert not any(bot.engine.recommender.violations(bot.engine.catalog.get(x["id"]), r) for x in o["lines"])
        assert portions(bot, o)[1] == 1


def test_no_kids_menu_is_said(bot):
    bot.say("нас трое, один ребёнок, Wok Point, до 12000")
    assert group(bot)[:2] == (3, 1) and bot.sets
    assert re.search(r"[Дд]етск\w+ .{0,40}нет", bot.text) and portions(bot, bot.sets[0])[0] >= 3


# ================================================================ 2. бюджет на человека
@pytest.mark.parametrize("q, people, each", [
    ("Нас двое, хочется плов, на каждого до 3500 тенге", 2, 3500),
    ("Бізге 4 адамға, әр адамға 3000 теңгеден тамақ керек", 4, 3000),
    ("Бизге 4 адамга, ар адамга 3000 тенгеден тамак керек", 4, 3000),
    ("Нас двое, по 3500 на человека, хотим плов", 2, 3500),
    ("по 3000 на человека, нас 5", 5, 3000),
    ("нас четверо, на человека не больше 3000", 4, 3000),
    ("на одного человека до 3000, нас пятеро", 5, 3000),
    ("нас трое, каждому по 3 000 тг", 3, 3000),
    ("нас трое, бюджет 3500/чел", 3, 3500),
    ("нас шестеро, максимум 3 тысячи с человека", 6, 3000),
    ("нас трое, скидываемся по 3500", 3, 3500),
    ("Нас трое, двое детей, по 3500 на каждого", 3, 3500),
    ("2 взрослых и 2 детей, на каждого 4000", 4, 4000),
    ("Біз төртеуміз, адам басына 3000 теңге", 4, 3000),
    ("Биз тортеумиз, адам басына 3000 тенге", 4, 3000),
    ("Үшеумізге, әрқайсысына 3500 теңгеге дейін", 3, 3500),
    ("Ушеумизге, аркайсысына 3500 тенгеге дейин", 3, 3500),
    ("4 адамға 3 мыңнан тамақ керек", 4, 3000),
    ("на каждого из троих до 3500", 3, 3500),
    ("Екеумізге, әр адамға 3500-ден палау", 2, 3500),
    ("обед на 12 человек, по 3000 тг", 12, 3000),
])
def test_per_person_limit_is_multiplied(bot, q, people, each):
    bot.say(q)
    s = bot.state()
    assert (s.people, s.budget, s.per_person) == (people, people * each, each), bot.text[:300]
    assert m(people * each) in bot.text                         # общий лимит назван вслух
    if s.pending == "spice":
        bot.say("без разницы")
    assert bot.sets
    for o in bot.sets:
        assert o["total"] <= people * each and portions(bot, o)[0] >= people


@pytest.mark.parametrize("q, people, budget", [
    ("Нас 2 взрослых и 2 детей, до 16000 тенге", 4, 16000), ("на четверых до 12000", 4, 12000), ("нас трое, 9000 на всех", 3, 9000), ("4 адамға 12000 теңгеден аспасын", 4, 12000),
    ("4 адамга 12000 тенгеден аспасын", 4, 12000), ("ужин на одного до 3000", 1, 3000), ("бір адамға 3000 теңгеге дейін", 1, 3000), ("нас двое, общий бюджет 7000", 2, 7000),
])
def test_total_limit_is_not_multiplied(bot, q, people, budget):
    bot.say(q)
    assert group(bot)[0] == people and group(bot)[2] == budget, bot.text[:300]


def test_two_plovs_for_7000(bot):
    bot.say("Нас двое, хочется плов, на каждого до 3500 тенге")
    assert [(x["name"], x["qty"]) for x in bot.sets[0]["lines"]] == [("Плов чайханский", 2)]
    assert bot.sets[0]["total"] == 6780 and bot.sets[0]["left"] == 220
    snap = bot.engine.sessions.load(bot.sid)
    bot.say("самовывоз")
    assert "выше" not in bot.text and m(6780) in bot.text
    bot.engine.sessions.save(bot.sid, snap)
    bot.say("доставка по городу")                                # другой способ: считаем курьера и говорим о превышении
    assert m(7380) in bot.text and m(380) in bot.text and m(7000) in bot.text and bot.state().budget == 7000


def test_kazakh_four_people(bot):
    bot.say("Бізге 4 адамға, әр адамға 3000 теңгеден тамақ керек")
    assert bot.last["lang"] == "kk" and m(12000) in bot.text and "жетпейді" not in bot.text
    assert all(o["total"] <= 12000 and portions(bot, o)[0] >= 4 for o in bot.sets)


@pytest.mark.parametrize("start, change, people, budget", [
    ("Нас двое, по 3500 на человека, хотим плов", "нас будет трое", 3, 10500),
    ("Нас двое, на каждого до 3500", "нет, нас четверо", 4, 14000),
    ("Нас двое, на каждого до 3500", "придут ещё двое", 4, 14000),
    ("4 адамға, әр адамға 3000 теңгеден", "жоқ, біз алтаумыз", 6, 18000),
    ("Нас двое, на каждого до 3500", "теперь нас на одного больше", 3, 10500),
    ("Нас двое, до 7000", "нас будет трое", 3, 7000),              # фиксированный общий бюджет не умножаем
    ("Нас двое, до 7000", "придут ещё двое", 4, 7000),
    ("Нас двое, на каждого до 3500", "общий бюджет 9000", 2, 9000),
])
def test_changing_guests(bot, start, change, people, budget):
    bot.say(start, change)
    assert group(bot)[0] == people and group(bot)[2] == budget, bot.text[:300]


def test_total_after_per_person_stays_fixed(bot):
    bot.say("Нас двое, на каждого до 3500", "общий бюджет 9000", "нас будет трое")
    assert group(bot)[0] == 3 and group(bot)[2] == 9000


def test_per_person_before_the_number_of_guests(bot):
    bot.say("хотим плов, по 3500 на человека")
    assert bot.state().people is None
    bot.say("двое")
    assert group(bot)[0] == 2 and group(bot)[2] == 7000 and bot.sets[0]["total"] == 6780


def test_per_person_with_known_group_in_answer(bot):
    bot.say("нас четверо", "по 3000 на одного")
    assert group(bot)[0] == 4 and group(bot)[2] == 12000


def test_per_person_with_delivery(bot):
    bot.say("Нас трое, двое детей, на каждого до 3000 с доставкой по городу")
    assert group(bot) == (3, 2, 9000) and bot.sets
    for o in bot.sets:
        cost = full(bot, o, "city")
        assert cost <= 9000 and o["left"] == 9000 - cost and portions(bot, o) == (3, 2)


def test_guest_changes_do_not_break_agreed_limit(bot):
    bot.say("Нас двое, хочется плов, на каждого до 3500 тенге", "беру", "нет")
    bot.say("доставка по городу")
    assert bot.state().pending == "over_total" and m(380) in bot.text
    bot.say("на каждого до 4000")
    assert bot.state().budget == 8000 and bot.state().pending != "over_total"


def test_restart_keeps_group_and_per_person(bot):
    from app.core.state import State
    bot.say("Нас трое, двое детей, на каждого до 3500")
    s = State.from_json(bot.engine.sessions.load(bot.sid))
    assert (s.people, s.kids, s.per_person, s.budget) == (3, 2, 3500, 10500)
