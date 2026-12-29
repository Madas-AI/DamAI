"""Фразы и форматы на русском и казахском."""
from __future__ import annotations

from datetime import datetime

from .tags import ALLERGENS, CUISINES, FOOD_TAGS, PROTEINS
from .textnorm import money  # noqa: F401  (реэкспорт для conversation)

MONTHS = {"ru": "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split(),
          "kk": "қаңтар ақпан наурыз сәуір мамыр маусым шілде тамыз қыркүйек қазан қараша желтоқсан".split()}
CUISINE_KK = {
    "турецкий фастфуд": "түрік фастфуды", "паназиатская кухня": "паназиялық ас", "халал-фастфуд": "халал фастфуд",
    "кафе-пекарня, турецкая и европейская кухня": "кафе-наубайхана, түрік және еуропалық ас", "восточная кухня": "шығыс асханасы",
    "семейный ресторан, восточная и азиатская кухня": "отбасылық мейрамхана, шығыс және азиялық ас",
    "казахская национальная кухня": "қазақтың ұлттық асханасы", "кофейня с европейской кухней": "еуропалық асы бар кофехана",
}
PAYMENTS = {"cash": ("наличными", "қолма-қол"), "kaspi": ("переводом Kaspi", "Kaspi аударымы"), "card": ("картой", "картамен")}
ZONES = {"city": ("по городу", "қала ішінде"), "suburb": ("за город", "қала сыртына")}


def people(n: int, lang: str) -> str:
    if lang == "kk":
        return f"{n} адамға"
    words = {1: "на одного", 2: "на двоих", 3: "на троих", 4: "на четверых", 5: "на пятерых", 6: "на шестерых", 7: "на семерых"}
    return words.get(n, f"на {n} человек" + ("а" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else ""))


def portions(n: int) -> str:
    return f"{n} " + ("порцию" if n % 10 == 1 and n % 100 != 11 else "порции" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "порций")


def children(n: int) -> str:
    return f"{n} " + ("ребёнок" if n % 10 == 1 and n % 100 != 11 else "ребёнка" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "детей")


def cuisine(text: str, lang: str) -> str:
    return CUISINE_KK.get(text, text) if lang == "kk" else text


def term(key: str, lang: str) -> str:
    i = 1 if lang == "kk" else 0
    if key.startswith("tag:"):
        key = key[4:]
    for table in (ALLERGENS, PROTEINS, FOOD_TAGS):
        if key in table:
            return table[key][i]
    if key in CUISINES:
        return CUISINES[key][lang]
    return key


def when(dt: datetime, now: datetime, lang: str) -> str:
    """«сегодня к 19:00», «завтра, 30 декабря, к 10:00». Полночь пишем как 24:00 текущего дня."""
    hhmm = f"{dt:%H:%M}"
    day = dt.date()
    if dt.hour == 0 and dt.minute == 0:
        from datetime import timedelta
        day, hhmm = (dt - timedelta(minutes=1)).date(), "24:00"
    delta = (day - now.date()).days
    if dt.hour < 4 and hhmm != "24:00" and now.hour >= 12 and delta == 1:
        return f"бүгін түнде, сағат {hhmm}" if lang == "kk" else f"сегодня ночью к {hhmm}"
    date = f"{day.day} {MONTHS[lang][day.month - 1]}"
    if delta == 0 and now.hour < 5 <= dt.hour:                   # ночью «сегодня» неоднозначно: называем дату
        return f"бүгін, {date}, сағат {hhmm}" if lang == "kk" else f"сегодня, {date}, к {hhmm}"
    if lang == "kk":
        head = {0: "бүгін", 1: f"ертең, {date},"}.get(delta, date)
        return f"{head} сағат {hhmm}"
    head = {0: "сегодня", 1: f"завтра, {date},"}.get(delta, date)
    return f"{head} к {hhmm}"


def join(items: list[str], lang: str) -> str:
    if len(items) < 2:
        return "".join(items)
    return ", ".join(items[:-1]) + (" және " if lang == "kk" else " и ") + items[-1]


_GENITIVE = {"pizza": "пиццы", "pide": "пиде", "burger": "бургеров", "doner": "донера", "durum": "дурума", "kebab": "шашлыка", "rolls": "роллов", "ramen": "рамена",
             "tomyam": "том яма", "soup": "супа", "lagman": "лагмана", "plov": "плова", "manty": "мантов", "beshbarmak": "бешбармака", "kuyrdak": "куырдака",
             "dumplings": "пельменей", "samsa": "самсы", "cheburek": "чебуреков", "khachapuri": "хачапури", "noodles": "лапши", "friedrice": "жареного риса",
             "pasta": "пасты", "bowl": "боулов", "schnitzel": "шницеля", "steak": "стейков", "wings": "крылышек", "nuggets": "наггетсов", "fries": "картофеля фри",
             "salad": "салатов", "breakfast": "завтраков", "dessert": "десертов", "cake": "тортов", "coffee": "кофе", "tea": "чая", "bread": "хлеба", "drink": "напитков"}


def genitive(tag: str) -> str:
    """«пиццы нет», «роллов нет»."""
    return _GENITIVE.get(tag, term(tag, "ru"))


_WITHOUT = {"dairy": "молочного", "nuts": "орехов", "gluten": "глютена", "egg": "яиц", "fish": "рыбы", "seafood": "морепродуктов", "soy": "сои", "sesame": "кунжута",
            "honey": "мёда", "mushroom": "грибов", "citrus": "цитрусов", "strawberry": "клубники", "курица": "курицы", "говядина": "говядины", "баранина": "баранины",
            "конина": "конины", "верблюжатина": "верблюжатины", "утка": "утки", "перепел": "перепела"}


def without(key: str) -> str | None:
    """Родительный падеж для «без …»."""
    return genitive(key[4:]) if key.startswith("tag:") else _WITHOUT.get(key)
