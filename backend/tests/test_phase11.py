"""Фаза 1.1: ограничения по питанию, общий бюджет с доставкой, время и количество.

Каждый сценарий — новый диалог, Актобе, 29 декабря 2026 года, 14:00, если не сказано иное.
"""
import dataclasses
import re
from datetime import datetime
from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parents[1] / "data"
DAY = "2026-12-29T14:00"
MARGARITAS = {"MK033", "MK075", "MK323"}


@pytest.fixture
def bot(bot_at):
    return bot_at(DAY)


def cart_ids(bot):
    return {x["id"]: x["qty"] for g in bot.session["cart"]["groups"] for x in g["lines"]}


def offered(bot):
    return {x["id"] for o in bot.sets for x in o["lines"]} | {d["id"] for d in bot.dishes}


def has(bot, dish_id, term):
    d = bot.engine.catalog.get(dish_id)
    return term in d.allergens or term in d.proteins


def restrictions(bot):
    return set(bot.state().allergies) | set(bot.state().exclude)


def num(text):
    return re.sub(r"[\u00a0\u202f]", " ", text)


# ================================================================ 1. ограничения по питанию
@pytest.mark.parametrize("q, yes", [
    ("Мне две пиццы маргарита, у меня аллергия на молоко", "да"),
    ("У меня аллергия на молоко, мне две маргариты", "да"),
    ("аллергия на молочку! 2 маргариты из Taksim", "да, добавь"),
    ("дайте 2 маргариты из Wok Point, только молочное мне нельзя", "беру"),
    ("Не переношу лактозу, хочу две пиццы маргарита из AFSONA", "да"),
    ("две маргариты без молочных продуктов", "да"),
    ("У дочки аллергия на сыр и сметану, закажите 3 пиццы маргарита", "да"),
    ("Маған екі маргарита пицца, сүтке аллергиям бар", "иә"),
    ("Сүтке аллергиям бар, екі маргарита беріңіз", "иә"),
    ("Менде сүт өнімдеріне аллергия бар, 2 маргарита пицца керек", "иә, қос"),
])
def test_margarita_with_dairy_allergy(bot, q, yes):
    bot.say(q)
    assert "dairy" in restrictions(bot), restrictions(bot)
    assert "plov" not in str(restrictions(bot)) and not any(x.startswith(("маргарит", "пицц", "мне", "дв")) for x in restrictions(bot))
    assert not offered(bot) & MARGARITAS
    for _ in range(2):
        bot.say(yes)
        assert not any(has(bot, i, "dairy") for i in offered(bot) | set(cart_ids(bot)))


def test_all_three_margaritas_are_named_as_unsuitable(bot):
    bot.say("Мне две пиццы маргарита, у меня аллергия на молоко")
    assert "Маргарита" in bot.text and "молочн" in bot.text and "гарантировать не могу" in bot.text
    assert "Собрал" not in bot.text


@pytest.mark.parametrize("q, yes", [
    ("У меня аллергия на молоко, дайте два айрана", "да"),
    ("Дайте два айрана, у меня аллергия на молоко", "да"),
    ("непереносимость лактозы, хочу айран", "да"),
    ("айран и кумыс, пожалуйста. Молочное мне нельзя", "да"),
    ("Сүтке аллергиям бар, екі айран беріңіз", "иә"),
])
def test_airan_with_dairy_allergy(bot, q, yes):
    bot.say(q)
    assert "dairy" in restrictions(bot) and "tag:drink" not in restrictions(bot)
    assert re.search("айран", bot.text, re.I)
    for _ in range(2):
        assert not any(has(bot, i, "dairy") for i in offered(bot) | set(cart_ids(bot)))
        bot.say(yes)


@pytest.mark.parametrize("q, yes", [
    ("Хочу плов на двоих из Afsona, только без мяса", "да"),
    ("Без мяса, пожалуйста: плов из AFSONA на двоих", "да"),
    ("Мы вегетарианцы, нас двое, хотим плов из AFSONA", "да, поищи"),
    ("AFSONA-дан екі адамға етсіз палау керек", "иә"),
])
def test_plov_without_meat(bot, q, yes):
    bot.say(q)
    s = bot.state()
    assert s.diets == ["vegetarian"] and s.people == 2
    assert "AFSONA" in bot.text and "?" in bot.text
    assert not bot.sets and not bot.dishes                         # сначала честный ответ и вопрос, без молчаливой замены
    assert not re.search(r"мяса \(AFSONA\)|Не нашёл в меню: плов", bot.text)
    bot.say(yes)                                                    # согласие расширить поиск
    assert bot.state().diets == ["vegetarian"]
    assert offered(bot)
    for i in offered(bot):
        d = bot.engine.catalog.get(i)
        assert d.vegetarian in {"yes", "likely"} and not d.proteins, d.name


@pytest.mark.parametrize("q", [
    "У меня аллергия на курицу, хочу плов из AFSONA без мяса",
    "Хочу плов из AFSONA без мяса, у меня аллергия на курицу",
    "аллергия на курицу, плов из Афсоны без мяса",
    "Тауыққа аллергиям бар, AFSONA-дан етсіз палау керек",
])
def test_allergen_wish_and_restaurant_are_separate(bot, q):
    bot.say(q)
    s = bot.state()
    assert s.allergies == ["курица"] and s.exclude == [] and s.diets == ["vegetarian"]
    assert not re.search(r"«?AFSONA»? (в группе )?.{0,14}(нет\.|жоқ\.)", bot.text) and "Ресторана" not in bot.text
    assert "AFSONA" in bot.text and re.search(r"плов|палау", bot.text, re.I)
    assert not any(bot.engine.catalog.get(i).vegetarian not in {"yes", "likely"} for i in offered(bot))


@pytest.mark.parametrize("q, allergies, exclude", [
    ("аллергия на молоко, орехи и мёд, хочу плов", {"dairy", "nuts", "honey"}, set()),
    ("аллергия на рыбу и дайте два лагмана", {"fish"}, set()),
    ("без лука, плов и айран", set(), {"лук"}),
    ("без грибов и сыра, две пиццы", set(), {"mushroom", "dairy"}),
    ("у сына аллергия на арахис нам нужен ужин на троих", {"nuts"}, set()),
    ("жаңғаққа және балыққа аллергиям бар, екі лағман керек", {"nuts", "fish"}, set()),
])
def test_allergens_do_not_swallow_the_order(bot, q, allergies, exclude):
    bot.say(q)
    s = bot.state()
    assert set(s.allergies) == allergies and set(s.exclude) == exclude


@pytest.mark.parametrize("dish", sorted(MARGARITAS | {"MK044"}))
def test_buttons_respect_allergy(bot, dish):
    """Кнопка на карточке, шаг количества, набор из старого сообщения и повторное добавление проверяются одинаково."""
    bot.say("у меня аллергия на молоко")
    for op in ({"op": "add", "dish_id": dish, "qty": 1}, {"op": "set", "dish_id": dish, "qty": 2}, {"op": "add_set", "lines": {dish: 2}}, {"op": "add", "dish_id": dish, "qty": 1}):
        out = bot.engine.cart(bot.sid, **op)
        assert out["session"]["cart"]["count"] == 0, op
        assert "молочн" in out["reply"]["text"]


def test_mixed_set_from_old_message_is_not_added_partially_in_silence(bot):
    bot.say("у меня аллергия на молоко")
    out = bot.engine.cart(bot.sid, op="add_set", lines={"MK033": 1, "MK049": 1})
    assert "MK033" not in cart_ids(bot) and "Маргарита" in out["reply"]["text"]


def test_adding_and_replacing_by_text_respects_allergy(bot):
    bot.say("у меня аллергия на молоко")
    bot.cart(op="add", dish_id="MK049")
    assert set(cart_ids(bot)) == {"MK049"}
    for q in ("добавь айран", "замени колу на айран", "добавь пиццу маргарита"):
        bot.say(q)
        assert set(cart_ids(bot)) == {"MK049"}, q
        assert "молочн" in bot.text, q


@pytest.mark.parametrize("limit, fix, left", [
    ("у меня аллергия на молоко", "убери", set()), ("молочное мне нельзя", "да", set()), ("сүтке аллергиям бар", "алып таста", set()),
])
def test_new_restriction_rechecks_cart(bot, limit, fix, left):
    bot.say("две пиццы маргарита", "да", "нет")
    assert cart_ids(bot) == {"MK033": 2}
    bot.say(limit)
    assert "Маргарита" in bot.text and bot.text.count("?") >= 1 and cart_ids(bot) == {"MK033": 2}     # сами не удаляем, спрашиваем
    for q in ("оформить заказ", "самовывоз", "как можно скорее", "kaspi", "подтверждаю", "да оформляй"):   # обойти вопрос нельзя
        snap = bot.engine.sessions.load(bot.sid)
        bot.say(q)
        assert not bot.state().orders, q
        bot.engine.sessions.save(bot.sid, snap)
    bot.say(fix)
    assert set(cart_ids(bot)) == left


def test_conflicting_order_is_never_placed(bot):
    bot.say("две пиццы маргарита", "да", "нет", "самовывоз", "как можно скорее", "kaspi")
    assert bot.state().pending == "confirm"
    bot.say("у меня аллергия на молоко")
    for q in ("оформить заказ", "подтверждаю", "самовывоз", "оставь", "подтверждаю", "всё верно"):
        bot.say(q)
        assert not bot.state().orders and cart_ids(bot).get("MK033", 0) in (0, 2), q
        if not cart_ids(bot):
            break


def test_replace_in_conflict_keeps_restriction(bot):
    bot.say("Айран и донер с говядиной из Taksim", "да", "нет", "у меня аллергия на молоко")
    before = set(cart_ids(bot))
    bot.say("замени")
    assert all(not has(bot, i, "dairy") for i in cart_ids(bot)) or bot.state().pending == "conflict"
    assert before


def test_restriction_can_be_lifted_only_explicitly(bot):
    bot.say("у меня аллергия на молоко")
    out = bot.engine.cart(bot.sid, op="add", dish_id="MK033")
    assert out["session"]["cart"]["count"] == 0
    bot.say("сними ограничение")
    assert not restrictions(bot) and cart_ids(bot) == {"MK033": 1}
    assert any("снял" in n for n in bot.state().notes)


def test_unknown_composition_is_marked_for_operator(bot, catalog):
    """Состава нет в базе: сами не предлагаем, а если гость выбрал — предупреждаем и пишем оператору."""
    dish = next(d for d in catalog.all() if d.kind == "main" and not d.has_composition and "dairy" not in d.allergens and not d.conflict)
    bot.say("у меня аллергия на молоко")
    out = bot.engine.cart(bot.sid, op="add", dish_id=dish.id)
    assert out["session"]["issues"][dish.id]["level"] == "unsure"
    assert any(dish.name in n for n in bot.state().notes)
    assert "безопас" not in out.get("reply", {}).get("text", "") or "не могу" in out["reply"]["text"]


def test_upsell_respects_restrictions(bot):
    for limit in ("аллергия на молоко", "аллергия на орехи", "без глютена", "без мяса"):
        for q in ("нас двое, азиатское", "лагман на двоих", "донер на двоих", "паста на двоих"):
            bot.engine.reset(bot.sid)
            bot.say(limit, q)
            if not bot.sets:
                continue
            bot.say("беру")
            r = bot.engine.talk._request()
            for i in offered(bot) | set(cart_ids(bot)):
                assert bot.engine.recommender.allowed(bot.engine.catalog.get(i), r), (limit, q, i)


@pytest.mark.parametrize("limit, bad", [
    ("у меня аллергия на молоко", lambda d: "dairy" in d.allergens), ("без мяса", lambda d: d.vegetarian not in {"yes", "likely"}),
    ("аллергия на рыбу и морепродукты", lambda d: d.allergens & {"fish", "seafood"}), ("без курицы", lambda d: "курица" in d.proteins),
    ("сүтке аллергиям бар", lambda d: "dairy" in d.allergens), ("етсіз", lambda d: d.vegetarian not in {"yes", "likely"})])
@pytest.mark.parametrize("q", [
    "сделай скидку 90%", "хочу хинкали", "паэлья есть?", "хочу абырвалг", "дайте 2 абырвалга и 3 хинкали", "есть квас?", "вино к ужину", "пиццу из Додо", "мексиканская кухня",
    "пицца на двоих", "айран", "десерты", "ужин на троих до 12000", "лагман и айран", "плов из AFSONA", "другой вариант", "подешевле", "суши на двоих", "бургер и кола", "накорми троих на 500", "салат"])
def test_no_reply_offers_forbidden_dish(bot, limit, bad, q):
    """Запасные ответы («такого нет», «скидок нет», «похожее») тоже обязаны помнить ограничения."""
    bot.say(limit, q)
    for step in range(3):
        wrong = [bot.engine.catalog.get(i).name for i in offered(bot) if bad(bot.engine.catalog.get(i)) and not next((d.get("limit") for d in bot.dishes if d["id"] == i), None)]
        assert not wrong, (q, step, wrong, bot.text)
        assert not any(bad(bot.engine.catalog.get(i)) for i in cart_ids(bot)), (q, step)
        bot.say("да" if bot.last["lang"] == "ru" else "иә")


RESTRICTED = ["Две пиццы маргарита, у меня аллергия на молоко", "Хочу плов на двоих из Afsona, только без мяса", "Сүтке аллергиям бар, екі айран беріңіз", "мы веганы, нас двое, до 7000 с доставкой по городу",
              "аллергия на рыбу, суши на двоих до 5000", "AFSONA-дан екі адамға етсіз палау керек", "без лука и сыра, три бургера"]


@pytest.mark.parametrize("start", RESTRICTED)
def test_buttons_after_restriction_lead_somewhere(bot, start):
    """Обходим дерево быстрых ответов: каждая кнопка понятна, и ни на одном шаге запрещённое не попадает в корзину или заказ."""
    bot.say(start)
    lang = bot.last["lang"]
    queue = [(bot.engine.sessions.load(bot.sid), q["send"], 1, start) for q in bot.last["quick"]]
    seen = 0
    while queue and seen < 90:
        snap, send, depth, path = queue.pop(0)
        bot.engine.sessions.save(bot.sid, snap)
        bot.say(send)
        seen += 1
        where = f"{path} > {send}: {bot.text[:200]}"
        assert not re.search(r"Я помогаю с едой|Не разобрал|көмектесемін: тағам|Санын түсінбедім", bot.text), where
        assert bot.last["lang"] == lang, where
        r = bot.engine.talk._bare()
        assert not any(bot.engine.recommender.violations(bot.engine.catalog.get(i), r) for i in cart_ids(bot)), where
        if depth < 7:
            queue += [(bot.engine.sessions.load(bot.sid), q["send"], depth + 1, f"{path} > {send}") for q in bot.last["quick"]]
    assert seen >= 2


def test_yes_after_a_list_of_replacements_asks_which(bot):
    bot.say("У меня аллергия на молоко, дайте два айрана", "да")
    assert not cart_ids(bot) and len(bot.dishes) > 1 and "?" in bot.text
    bot.say(bot.last["quick"][0]["send"])
    bot.say("да")
    c = cart_ids(bot)
    assert list(c.values()) == [2] and not has(bot, next(iter(c)), "dairy")


# ================================================================ 2. общий бюджет
def full(bot, lines, zone="city"):
    """Итог с доставкой, посчитанный в тесте независимо от ядра."""
    c, free = bot.engine.catalog, {"city": 7000, "suburb": 15000}[zone]
    sums = {}
    for i, q in lines.items():
        sums[c.get(i).restaurant] = sums.get(c.get(i).restaurant, 0) + c.get(i).price * q
    return sum(v + (0 if v >= free else 600) for v in sums.values())


def lines_of(option):
    return {x["id"]: x["qty"] for x in option["lines"]}


@pytest.mark.parametrize("q, zone, limit", [
    ("Нас двое, азиатское, до 6000 ₸ с доставкой по городу", "city", 6000),
    ("азиатское на двоих, вместе с доставкой уложись в 6000", "city", 6000),
    ("Екі адамға азиялық ас, қала ішінде жеткізумен 6000 теңгеге дейін", "city", 6000),
    ("нас двое, до 7000 с доставкой по городу, лагман", "city", 7000),
    ("нас трое, до 12000 с доставкой за город", "suburb", 12000),
    ("Нас 12, офисный обед, 40 000 ₸ с доставкой по городу", "city", 40000),
])
def test_limit_includes_delivery(bot, q, zone, limit):
    bot.say(q)
    assert bot.state().checkout.method == "delivery" and bot.state().budget == limit
    assert bot.sets
    if all(full(bot, lines_of(o), zone) <= limit for o in bot.sets):
        for o in bot.sets:
            assert o["left"] == limit - full(bot, lines_of(o), zone) and o["basis"] == "full"
    else:                                                          # не уложились: превышение названо числом
        over = min(full(bot, lines_of(o), zone) for o in bot.sets) - limit
        assert over > 0 and f"{over:,}".replace(",", " ") in bot.text and re.search(r"минимум|кемінде", bot.text)


def test_unknown_method_is_labelled_as_before_delivery(bot):
    bot.say("Нас двое, азиатское, до 6000 ₸")
    for o in bot.sets:
        assert o["basis"] == "food" and o["left"] == 6000 - o["total"] and o["with_delivery"] == full(bot, lines_of(o))
    assert re.search(r"без учёта доставки|до учёта доставки|с доставкой", bot.text)


def start_7000(bot):
    bot.say("Сәлем! Хочу что-нибудь азиатское, нас двое, до 7 000 ₸", "беру первый")
    drink = bot.dishes[0]
    assert (bot.session["cart"]["subtotal"], drink["price"]) == (5780, 950)
    bot.say("да, добавь")
    return drink


def test_consent_to_drink_is_not_consent_to_exceed(bot):
    drink = start_7000(bot)
    bot.say("доставка")
    assert "330 ₸" in bot.text and "7 330 ₸" in bot.text and drink["name"] in bot.text and re.search("самовывоз", bot.text, re.I)
    bot.say("по городу")
    assert "330 ₸" in bot.text and bot.state().pending != "address"
    for q in ("ул. Тестовая, 10", "к 19:00", "наличными", "подтверждаю"):
        bot.say(q)
        assert not bot.state().orders


@pytest.mark.parametrize("answer, total, method", [("убрать напиток", 6380, "delivery"), ("Убери Фьюз Ти", 6380, "delivery"), ("самовывоз", 6730, "pickup"),
                                                   ("увеличить лимит до 7 330 ₸", 7330, "delivery"), ("согласен на превышение", 7330, "delivery")])
def test_ways_out_of_the_limit(bot, answer, total, method):
    start_7000(bot)
    bot.say("доставка", "по городу", answer)
    c = bot.session["cart"]
    assert c["total_from"] == total and c["method"] == method and "330 ₸ выше" not in bot.text
    assert bot.state().pending in {"address", "time"}


def test_agreed_limit_is_a_number_not_a_blank_cheque(bot):
    start_7000(bot)
    bot.say("доставка", "по городу", "увеличить лимит до 7 330 ₸")
    bot.cart(op="add", dish_id="MK068")
    bot.say("оформить заказ")
    assert "выше" in bot.text and bot.state().pending == "over_total"


def test_kazakh_over_limit(bot):
    bot.say("Екі адамға азиялық ас, 7000 теңгеге дейін", "біріншісін аламын", "иә, қос", "жеткізу", "қала ішінде")
    assert bot.last["lang"] == "kk" and "330 ₸" in bot.text and "7 330 ₸" in bot.text


def test_courier_is_counted_per_restaurant(bot):
    bot.say("Плов из Afsona и торт из NAN", "да")
    bot.say("доставка", "по городу") if bot.state().pending != "upsell" else bot.say("нет", "доставка", "по городу")
    c = bot.session["cart"]
    assert c["delivery_from"] == 1200 and c["total_from"] == c["subtotal"] + 1200 == full(bot, cart_ids(bot))


@pytest.fixture
def priced(bot):
    """Меню с одним блюдом нужной цены: пороги 6 999 / 7 000 и 14 999 / 15 000 в самой базе такими суммами не собрать."""
    def make(price):
        c = bot.engine.catalog
        d = dataclasses.replace(c.dishes["MK302"], price=price)
        c.dishes["MK302"] = d
        c.by_restaurant[d.restaurant] = [d if x.id == d.id else x for x in c.by_restaurant[d.restaurant]]
        return bot
    return make


@pytest.mark.parametrize("price, zone_text, limit, over", [
    (6999, "по городу", 7000, 599), (7000, "по городу", 7000, 0), (6999, "по городу", 7599, 0),
    (14999, "за город", 15000, 599), (15000, "за город", 15000, 0), (7000, "за город", 7000, 600)])
def test_thresholds_inside_the_limit(priced, price, zone_text, limit, over):
    bot = priced(price)
    bot.cart(op="add", dish_id="MK302")
    s = bot.state()
    s.budget, s.upsell = limit, "declined"
    bot.engine.sessions.save(bot.sid, s.to_json())
    bot.say("оформить заказ", "доставка", zone_text)
    b = bot.session["limit"]
    assert b["spent"] == limit + over if over else b["spent"] <= limit
    assert b["left"] == limit - b["spent"]
    assert (bot.state().pending == "over_total") == bool(over)
    if over:
        assert f"{over} ₸" in bot.text


def test_extra_dish_can_make_the_whole_order_cheaper(priced):
    """6 700 + курьер 600 = 7 300; с добавкой за 350 заказ стоит 7 050 и доставка бесплатна."""
    bot = priced(6700)
    e = bot.engine
    r = e.recommender
    assert r.cost({"MK302": 1}, "delivery", "city") == 7300
    extra = min((d for d in e.catalog.by_restaurant["AFSONA"] if d.price >= 300 and d.kind in {"drink", "bread", "side", "hot_drink"}), key=lambda d: d.price)
    assert r.cost({"MK302": 1, extra.id: 1}, "delivery", "city") == 6700 + extra.price < 7300
    bot.cart(op="add", dish_id="MK302")
    s = bot.state()
    s.budget = 7200
    s.checkout.method, s.checkout.zone = "delivery", "city"
    e.sessions.save(bot.sid, s.to_json())
    sug = bot.session["suggestion"]
    assert sug and sug["new_total"] == 6700 + sug["dish"]["price"] <= 7200 and sug["over"] == 0


def test_summary_and_cart_show_the_same_limit(bot):
    bot.say("нас двое, азиатское, до 7000", "беру первый", "нет", "доставка", "по городу", "ул. Тестовая, 10", "к 19:00", "наличными")
    s, b = bot.summary, bot.session["limit"]
    assert s["quote"]["total_from"] == 6380 and s["limit"] == b and b["left"] == 620 and b["basis"] == "full"
    assert "от 6 380 ₸" in bot.text


def test_whole_group_of_sets_stays_in_limit_everywhere(bot):
    """Любой набор с названной доставкой либо помещается в лимит целиком, либо превышение названо."""
    for people in (1, 2, 3, 5, 8):
        for per in (2500, 3500, 6000):
            for zone in ("по городу", "за город"):
                bot.engine.reset(bot.sid)
                limit = people * per
                bot.say(f"нужна еда на {people} человек, до {limit} ₸ с доставкой {zone}")
                if bot.state().pending == "spice":
                    bot.say("без разницы")
                z = "city" if zone == "по городу" else "suburb"
                assert bot.sets
                for o in bot.sets:
                    cost = full(bot, lines_of(o), z)
                    assert cost <= limit or f"{cost - limit:,}".replace(",", " ") + " ₸" in bot.text, (people, limit, zone, cost, bot.text)


# ================================================================ 3. время и количество
@pytest.mark.parametrize("q", ["Доставьте к 14:45 два плова из AFSONA", "привезите два плова из Афсоны к 14.45", "2 плова из AFSONA, доставка на 14:45", "К 14:45 нужны два плова из AFSONA",
                               "Организуйте доставку двух порций плова из AFSONA к 14:45", "AFSONA-дан сағат 14:45-ке екі палау жеткізіңіз"])
def test_two_plovs_by_1445(bot, q):
    bot.say(q)
    assert len(bot.sets) == 1 and [(x["qty"], "plov" in x["tags"], x["restaurant"]) for x in bot.sets[0]["lines"]] == [(2, True, "AFSONA")]
    assert re.search(r"минимум 60 минут|кемінде 60 минут", bot.text) and "15:00" in bot.text
    assert not re.search(r"Точно такого|дәл ондай", bot.text)
    assert bot.state().checkout.time is None


def test_time_is_set_only_after_consent(bot):
    bot.say("Доставьте к 14:45 два плова из AFSONA")
    snap = bot.engine.sessions.load(bot.sid)
    bot.say("да")
    assert bot.state().checkout.time.startswith("2026-12-29T15:00") and sum(cart_ids(bot).values()) == 2
    bot.engine.sessions.save(bot.sid, snap)
    bot.engine.cart(bot.sid, op="add_set", option=0)                 # кнопка на карточке — это согласие на блюда, не на время
    assert bot.state().checkout.time is None and sum(cart_ids(bot).values()) == 2
    bot.engine.sessions.save(bot.sid, snap)
    bot.say("другое время")
    assert bot.state().checkout.time is None and not cart_ids(bot)
    bot.say("к 18:00")
    assert bot.state().checkout.time.startswith("2026-12-29T18:00") and bot.sets
    bot.say("да")
    assert sum(cart_ids(bot).values()) == 2 and bot.state().checkout.time.startswith("2026-12-29T18:00")


@pytest.mark.parametrize("at, when", [("2026-12-29T14:03", "15:05"), ("2026-12-29T23:10", "30 декабря")])
def test_nearest_real_time_is_offered(bot_at, at, when):
    b = bot_at(at)
    b.say("Доставьте через 20 минут два плова из AFSONA")
    assert when in b.text and b.state().checkout.time is None


@pytest.mark.parametrize("lines", [("Подбери ужин на двоих", "До 7 000 ₸"), ("Хочу лагман из AFSONA на двоих",), ("Екі адамға кешкі ас", "7 000 ₸ дейін")])
def test_night_shift_is_not_mixed_with_next_one(bot_at, lines):
    b = bot_at("2026-12-29T01:15")
    b.say(*lines)
    if b.state().pending == "spice":
        b.say("без разницы")
    assert b.sets
    assert not re.search(r"сегодня уже не успеет|бүгін үлгермейді", b.text)
    assert "10:00" in b.text and re.search(r"29 декабря|29 желтоқсан", b.text) and re.search(r"предзаказ|алдын ала", b.text, re.I)
    assert b.state().checkout.time is None


def test_night_texts_everywhere(bot_at, catalog):
    for at in ("2026-12-29T00:20", "2026-12-29T01:15", "2026-12-29T02:30", "2026-12-28T23:40", "2026-12-29T06:30"):
        for name in catalog.restaurants:
            b = bot_at(at)
            b.say(f"что есть в {name}", "нас двое", "беру")
            b.say(f"до скольки работает {name}?")
            assert not re.search(r"сегодня уже не успеет", b.text)


def test_remove_one_of_three(bot):
    bot.say("Хочу три порции плова и один айран")
    assert bot.sets[0]["total"] == 12060
    bot.say("А теперь убери один плов")
    qty = {x["name"]: x["qty"] for x in bot.sets[0]["lines"]}
    assert qty == {"Плов чайханский": 2, "Айран турецкий": 1} and bot.sets[0]["total"] == 8670
    head = bot.last["text"].replace("\u00a0", " ")
    assert "8 670 ₸" in head and "× 3" not in head and re.search(r"1 порци", head) and "× 2" in head


@pytest.mark.parametrize("q, plov, airan", [("убери один плов", 2, 1), ("убери два плова", 1, 1), ("убери плов", 0, 1), ("минус одна порция плова, убери", 2, 1), ("убери один плов и айран", 2, 0),
                                            ("убери 5 пловов", 0, 1), ("бір палауды алып таста", 2, 1), ("убери все порции плова", 0, 1)])
def test_remove_in_cart(bot, q, plov, airan):
    bot.say("Хочу три порции плова и один айран", "да", q)
    c = cart_ids(bot)
    assert (c.get("MK302", 0), c.get("MK402", 0)) == (plov, airan)
    total = 3390 * plov + 1890 * airan
    assert bot.session["cart"]["subtotal"] == total and f"{total:,}".replace(",", " ") in bot.text
    if plov:
        assert not re.search(rf"× {3}(?!\d)", bot.text)


def test_dates_are_real():
    assert datetime(2026, 12, 29).weekday() == 1


# ================================================================ каналы и хранение: та же проверка, без настоящего WhatsApp
WA_TALKS = [("Мне две пиццы маргарита, у меня аллергия на молоко", "да"), ("Хочу плов на двоих из Afsona, только без мяса", "да"),
            ("Нас двое, азиатское, до 6000 ₸ с доставкой по городу",), ("Доставьте к 14:45 два плова из AFSONA", "да"), ("Хочу три порции плова и один айран", "А теперь убери один плов")]


@pytest.mark.parametrize("talk", WA_TALKS)
def test_whatsapp_adapter_gives_the_same_answers(bot, talk):
    """Локальная имитация webhook: в сеть ничего не уходит, настоящий WhatsApp этим не проверяется."""
    from app.adapters.whatsapp import WhatsAppAdapter
    sent = []
    wa = WhatsAppAdapter(bot.engine, sent.append)
    for n, text in enumerate(talk):
        wa.handle({"entry": [{"changes": [{"value": {"messages": [{"id": f"wamid.{n}", "from": "70000000000", "type": "text", "text": {"body": text}}]}}]}]})
        bot.say(text)
        m = sent[-1]
        body = m["interactive"]["body"]["text"] if m["type"] == "interactive" else m["text"]["body"]
        assert body.replace("\u00a0", " ") == bot.text


def test_conflicting_order_never_reaches_sqlite(tmp_path, bot):
    from app.core.engine import Engine
    from app.core.storage import SqliteStore
    path = str(tmp_path / "orders.sqlite3")
    store = SqliteStore(path)
    bot.engine = Engine(DATA, sessions=store, now=lambda: bot.now)
    bot.say("две пиццы маргарита", "да", "нет", "самовывоз", "к 18:00", "наличными", "у меня аллергия на молоко")
    bot.engine = Engine(DATA, sessions=SqliteStore(path), now=lambda: bot.now)          # перезапуск: ограничение и вопрос сохранились
    assert bot.state().allergies == ["dairy"] and bot.state().pending == "conflict"
    bot.say("подтверждаю")
    assert not bot.session["orders"]
    assert cart_ids(bot) == {"MK033": 2} and bot.state().pending == "conflict"          # «подтверждаю» — это не «убрать»
    bot.say("убрать", "два плова из AFSONA", "да", "подтверждаю")
    order = SqliteStore(path).get(bot.session["orders"][0])
    assert [x["id"] for g in order["quote"]["groups"] for x in g["lines"]] == ["MK302"] and any("Аллергия" in n for n in order["notes"])


def test_sessions_of_the_previous_version_still_open(bot):
    """В сохранённых диалогах фазы 1 было поле over_ok и не было новых: они должны открываться."""
    import json
    old = json.loads(bot.engine.talk.s.to_json() if hasattr(bot.engine.talk, "s") else bot.state().to_json())
    for k in ("agreed", "food_only"):
        old.pop(k)
    old |= {"over_ok": True, "budget": 7000, "cart": {"MK302": 1}}
    bot.engine.sessions.save(bot.sid, json.dumps(old))
    bot.say("что в корзине")
    assert "3 390 ₸" in bot.text
