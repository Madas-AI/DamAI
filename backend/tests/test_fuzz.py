"""Случайные диалоги с инвариантами фаз 1.1 и 1.2, включая 1.2.1. Зерно фиксировано, поэтому прогон повторяем."""
import random
import re

import pytest

LIMITS = ["у меня аллергия на молоко", "без мяса", "аллергия на рыбу и орехи", "без курицы, пожалуйста", "сүтке аллергиям бар", "ащы емес", "мне нельзя глютен", "мы веганы"]
PHRASES = [
    "нас двое, азиатское, до 7000", "нас трое, до 9000 с доставкой по городу", "плов из AFSONA", "две пиццы маргарита", "3 плова и айран из AFSONA", "торт из NAN и плов из AFSONA", "айран", "десерты есть?", "донер на двоих до 5000",
    "Екі адамға тамақ керек, 6000 теңгеге дейін", "беру первый", "беру", "да", "нет", "иә", "жоқ", "другой вариант", "подешевле", "добавь айран", "добавь колу", "замени напиток на айран", "замени", "убери последнее", "убери один плов",
    "доставка", "самовывоз", "по городу", "за город", "ул. Тестовая, 10", "к 19:00", "к 14:20", "как можно скорее", "наличными", "kaspi", "подтверждаю", "всё верно", "оформить заказ", "оставь", "увеличить лимит до 12000",
    "согласен на превышение", "сними ограничение", "бюджет 5000", "сколько стоит маргарита", "что в корзине", "Убрать", "Сделай скидку 50%", "хочу хинкали", "только мне", "нас 6",
    "нас трое, двое детей, до 9500", "нас четверо, один ребёнок, на каждого до 3500", "4 адамға, әр адамға 3000 теңгеден", "по 3000 на человека", "придёт ещё один человек", "дети не придут", "нас трое и двое детей", "Всего 5",
    "ужин на пятерых с детьми", "общий бюджет 12000",
    "придёт ещё один взрослый", "один ребёнок не придёт", "минус один взрослый", "Тағы бір ересек келеді", "Бір бала келмейді", "нас 4 человека, из них 5 детей", "теперь нас трое, из них один ребёнок", "двое взрослых и двое детей",
    "трое детей не придут", "всего пятеро, трое детей", "детей будет трое"]
CART = ["MK033", "MK044", "MK302", "MK049", "MK068", "MK004", "MK323"]


@pytest.mark.parametrize("seed", range(120))
def test_invariants(bot_at, seed):
    rnd = random.Random(seed)
    b = bot_at(rnd.choice(["2026-12-29T14:00", "2026-12-29T14:00", "2026-12-29T23:20", "2026-12-29T01:15"]))
    c, rec = b.engine.catalog, b.engine.recommender
    b.say("привет")
    log = []
    orders = 0
    for step in range(34):
        before = b.state()
        kind = rnd.random()
        if kind < 0.1:
            what = rnd.choice(LIMITS)
        elif kind < 0.2:
            i = rnd.choice(CART)
            what = f"[кнопка {i}]"
            b.cart(op=rnd.choice(["add", "set"]), dish_id=i, qty=rnd.choice([1, 2]))
        elif kind < 0.25 and b.sets:
            what = "[набор с карточки]"
            b.cart(op="add_set", lines={x["id"]: x["qty"] for x in b.sets[0]["lines"]})
        elif kind < 0.5 and b.last.get("quick"):
            what = rnd.choice(b.last["quick"])["send"]
        else:
            what = rnd.choice(PHRASES)
        log.append(what)
        if not what.startswith("["):
            b.say(what)
        s = b.state()
        where = " > ".join(log[-8:]) + " || " + b.last["plain"][:300]
        r = b.engine.talk._bare()
        # 1. запрещённое не появляется в корзине: остаться могло только то, что лежало до ограничения
        for i, n in s.cart.items():
            if rec.violations(c.dishes[i], r):
                assert before.cart.get(i, 0) >= n, where
        # 2. итог равен независимому пересчёту
        q = b.session["cart"]
        sums = {}
        for i, n in s.cart.items():
            sums[c.dishes[i].restaurant] = sums.get(c.dishes[i].restaurant, 0) + c.dishes[i].price * n
        free = 15000 if s.checkout.zone == "suburb" else 7000
        full = sum(v + (0 if v >= free or s.checkout.method == "pickup" else 600) for v in sums.values())
        assert q["total_from"] == full and q["subtotal"] == sum(sums.values()), where
        # 3. заказ уходит, только если нет нарушений, а превышение лимита согласовано
        if len(s.orders) > orders:
            orders = len(s.orders)
            pr = {k: v for k, v in before.cart.items()}
            b.engine.talk.s = before
            assert not any(rec.violations(c.dishes[i], b.engine.talk._bare()) for i in pr), where
            assert b.engine.talk._limit(pr)["over"] == 0, where
            b.engine.talk.s = s
            assert s.budget is None or b.engine.talk._limit(pr)["spent"] <= max(before.budget or 0, before.agreed) or before.no_budget or before.food_only, where
        # 3а. лимит на гостя и число детей согласованы с размером компании
        if s.per_person and s.people:                    # пока размер компании уточняется, пересчитывать не на что
            assert s.budget == s.per_person * s.people, where
        assert 0 <= s.kids and (s.people is None or s.kids <= s.people), where
        # 3б. уточнение состава само корзину не меняет
        if re.search(r"придёт|не прид|минус|келеді|келмейді|теперь нас|детей|детьми|общий бюджет", what) and not re.search("набор|убери", what):
            assert s.cart == before.cart or len(s.orders) > len(before.orders), where
        # 4. предложенные наборы не нарушают ограничений
        for o in b.sets:
            for x in o["lines"]:
                assert what.startswith("[") or not rec.violations(c.dishes[x["id"]], r), where
        assert b.last.get("text", "x") and not re.search(r"None|\{|\}", b.last.get("plain", "")), where
