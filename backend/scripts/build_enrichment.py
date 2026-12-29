"""Строит data/enrichment.json — отдельный слой поверх базы организаторов. Оригинал не меняется.

Запуск: python scripts/build_enrichment.py
Каждый признак хранится как {"value", "source", "confidence"}: видно, откуда он взят и насколько надёжен.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.core.tags import ALLERGENS, FOOD_TAGS, MEAT_UNSPECIFIED, PROTEINS, cuisine_tags  # noqa: E402

SRC = ROOT / "data" / "MK_Family_menu_database.json"
OUT = ROOT / "data" / "enrichment.json"

# Расхождения, проверенные вручную при чтении всех 763 позиций.
# conflict — описание похоже на другое блюдо: бот не рекомендует сам и просит уточнить у оператора.
# note     — мелкая неточность источника: блюдо предлагается, гость видит пометку в карточке.
MANUAL = {
    "MK009": ("conflict", "В названии курица, в описании говядина."),
    "MK067": ("conflict", "Описание слово в слово повторяет «Кимчи бейс», хотя блюдо другое."),
    "MK113": ("conflict", "В названии «чикен», в описании краб-крем, курица не упомянута."),
    "MK192": ("conflict", "Название «Лазанья», описание про митболы с пастой ризони."),
    "MK194": ("conflict", "Название «Фетучини кефте», описание от «Фетучини Альфредо» с курицей."),
    "MK248": ("conflict", "Название «Малина макарунс», в описании клубника, малина не упомянута."),
    "MK253": ("conflict", "Название «Пунш ягодный», описание от лимонада «Мохито»."),
    "MK273": ("conflict", "Описание «Цезаря» совпадает с салатом «Чиройлик»."),
    "MK430": ("conflict", "«Цезарь» описан как салат с редиской, кинзой и сметаной."),
    "MK049": ("note", "В описании кола названа негазированной."),
    "MK057": ("note", "В названии «чикен», в описании есть ещё и лосось."),
    "MK060": ("note", "Порция 350 г, хотя остальные рамены 850 г: возможно, опечатка."),
    "MK123": ("note", "Колбаса из названия не упомянута в описании."),
    "MK140": ("note", "«Испанский омлет» описан как яичница с куырдаком."),
    "MK142": ("note", "Молоко из названия не упомянуто в описании."),
    "MK197": ("note", "Удон описан как рисовая лапша."),
    "MK211": ("note", "Дурум лежит в разделе «Круассан сэндвич»."),
    "MK212": ("note", "Дурум лежит в разделе «Круассан сэндвич»."),
    "MK349": ("note", "Вес пирожного 600 г заметно выше соседних десертов (около 200 г)."),
    "MK384": ("note", "Объём напитка указан в граммах."),
    "MK432": ("note", "Отметка «острое» стоит из-за слов «лёгкой остроты»."),
    "MK449": ("note", "В названии телятина, в описании говядина."),
    "MK457": ("note", "Порция на двоих дороже двух порций на одного (16 990 ₸ против 11 380 ₸)."),
    "MK504": ("note", "Объём напитка указан в граммах."),
    "MK507": ("note", "Объём напитка указан в граммах."),
    "MK508": ("note", "Одно описание на два разных компота."),
    "MK509": ("note", "Одно описание на два разных компота."),
    "MK516": ("note", "Пицца и сырные кубики из набора отдельно в меню ресторана не продаются."),
    "MK517": ("note", "Мини-чебуреки из набора отдельно в меню ресторана не продаются."),
    "MK762": ("note", "Пицца «Маргарита» из набора отдельно в меню ресторана не продаётся."),
}
# Полные дубли: id -> основная запись
DUPLICATES = {"MK376": "MK375"}

CATEGORY_KIND = {
    "Комбо": "combo", "Донер Кебаб": "main", "Дурум": "main", "Бургер": "main", "Пицца/Пиде": "main", "Супы": "soup",
    "Салат": "salad", "Салаты": "salad", "Гарнир": "side", "Гарниры": "side", "Напитки": "drink", "Воккер": "main",
    "Кебабы": "main", "Пицца": "main", "Чикен": "main", "Ролл/Бургер": "main", "Роллы": "main", "Соусы": "sauce",
    "Завтраки": "breakfast", "Сладкие завтраки": "breakfast", "Боул брекфест": "breakfast", "Боулы": "main",
    "Пиццеты": "main", "Паста и Азия": "main", "Азия": "main", "Бургеры и сэндвичи": "main", "Круассан сэндвич": "main",
    "Основные блюда": "main", "Детское меню": "kids", "Выпечка и хлеб": "pastry", "Хлеб": "bread", "Десерты": "dessert",
    "Холодные напитки": "drink", "Горячие блюда": "main", "Лагманы": "main", "Мангал": "main", "Пицца/бургеры": "main",
    "Блюда на компанию": "group", "Выпечка": "pastry", "Пахлава": "dessert", "Сладости к чаю": "dessert",
    "Кисломолочные напитки": "drink", "Тесто": "pastry", "Японская кухня": "main", "Холодные закуски": "snack",
    "Горячие закуски": "snack", "Блюда из печи": "main", "Блюда на мангале": "main", "Турецкая кухня": "main",
    "Лимонады": "drink", "Прохладительные напитки": "drink", "Паста": "main", "Снеки": "dessert",
    "Горячие напитки": "hot_drink", "Авторский чай": "hot_drink", "Закуски": "snack", "Спешл меню": "main",
}
KIND_OVERRIDE = {
    "sauce": ["MK101", "MK102"],
    "bread": ["MK041", "MK099", "MK241", "MK334", "MK337", "MK338", "MK486", "MK604", "MK605", "MK608", "MK610"],
    "side": ["MK100"],
    "snack": ["MK040", "MK084", "MK083", "MK088", "MK609", "MK640", "MK641", "MK642"],
    "group": ["MK015", "MK457", "MK484", "MK572", "MK588"],
    "main": ["MK159", "MK160", "MK341", "MK466", "MK467", "MK468", "MK487", "MK488", "MK525", "MK526", "MK654",
             "MK420", "MK421", "MK422", "MK423", "MK424", "MK425", "MK426", "MK671", "MK672", "MK673", "MK674", "MK679", "MK680"],
    "pastry": ["MK606", "MK607"],
    "salad": ["MK636", "MK657"],
    "breakfast": ["MK638", "MK639", "MK648", "MK649", "MK650", "MK652", "MK653"],
    "dessert": ["MK644"],
    "hot_drink": ["MK628", "MK629", "MK632", "MK633", "MK634", "MK635"],
    "drink": ["MK627", "MK630", "MK631"],
}
KIND_BY_ID = {i: k for k, ids in KIND_OVERRIDE.items() for i in ids}
MEAL_SOUPS = r"рамен|том.?ям|лагман|токпок|пельмен"      # супы, которыми реально наедаются
SWEET_BREAKFAST = {"MK116", "MK150", "MK415", "MK416", "MK417", "MK418", "MK419", "MK658", "MK662", "MK663", "MK670", "MK668", "MK669"}
# На сколько человек блюдо, если это прямо написано в источнике
SERVES_STATED = {"MK326": (6, "описание: 6-8 человек"), "MK327": (4, "название: на 4х"), "MK328": (5, "описание: 5-6 человек"),
                 "MK330": (5, "описание: 5-6 персон"), "MK457": (2, "название: на 2 персоны"), "MK588": (2, "описание: на двоих")}


MEAT_KINDS = {"main", "soup", "salad", "breakfast", "snack", "pastry", "kids", "group", "combo"}


def norm(s: str) -> str:
    return s.lower().replace("ё", "е")


def feature(value, source: str, confidence: float) -> dict:
    return {"value": value, "source": source, "confidence": confidence}


def kind_of(m: dict) -> str:
    return KIND_BY_ID.get(m["id"]) or CATEGORY_KIND[m["category"]]


def proteins_of(m: dict) -> list[dict]:
    name, body = norm(m["name"]), norm(m["description"] + " " + m["composition"])
    out = []
    for p, (_, _, rx, _) in PROTEINS.items():
        in_name, in_body = bool(re.search(rx, name)), bool(re.search(rx, body))
        if p == "курица" and re.search(r"курин\w+ (бульон|лапш)|бульон\w* курин", body) and not in_name and \
                len(re.findall(rx, body)) == 1:
            out.append(feature(p, "description: только бульон", 0.6))
        elif in_name and in_body:
            out.append(feature(p, "name+description", 0.95))
        elif in_name:
            out.append(feature(p, "name", 0.8 if not body.strip() else 0.6))
        elif in_body:
            out.append(feature(p, "description", 0.8))
    if not out and kind_of(m) in MEAT_KINDS and re.search(MEAT_UNSPECIFIED, name + " " + body):
        out.append(feature("мясо, вид не указан", "description", 0.5))
    if not out and m["main_protein_auto"]:
        out.append(feature(m["main_protein_auto"], "main_protein_auto", 0.4))
    return out


def build(m: dict) -> dict:
    name, desc = norm(m["name"]), norm(m["description"])
    text = f"{name} {desc} {norm(m['composition'])}"
    kind = kind_of(m)
    e: dict = {"kind": feature(kind, "category" if m["id"] not in KIND_BY_ID else "проверено вручную", 0.9)}

    # Полноценная еда для одного человека?
    meal = kind in {"main", "kids", "group", "combo"} or kind == "breakfast" and m["id"] not in SWEET_BREAKFAST \
        and m["category"] != "Сладкие завтраки" or kind == "soup" and bool(re.search(MEAL_SOUPS, name))
    e["meal"] = feature(meal, "kind", 0.85)

    # На сколько человек
    if m["id"] in SERVES_STATED:
        n, src = SERVES_STATED[m["id"]]
        e["serves"] = feature(n, src, 0.95)
    elif kind == "combo":
        n = 2 if "двоих" in name else 4 if re.search(r"от 4|компан", name) else 3 if "3-4" in name else 1
        if m["id"] in {"MK003", "MK004", "MK005", "MK055", "MK056"}:
            n = 2                                  # состав: два напитка
        stated = bool(re.search(r"двоих|одного|от 4|3-4", name))
        e["serves"] = feature(n, "название" if stated else "состав набора", 0.95 if stated else 0.7)
    elif kind == "group":
        n = max(2, round((m["weight_g"] or 700) / 400))
        e["serves"] = feature(n, "оценка по весу, 400 г на человека", 0.4)
    elif kind in {"drink", "hot_drink"}:
        n = max(1, round((m["volume_ml"] or 250) / 300)) if (m["volume_ml"] or 0) >= 800 else 1
        e["serves"] = feature(n, "volume_ml", 0.7)
    else:
        e["serves"] = feature(1, "одна порция", 0.7)

    # Поисковые теги
    tags: dict[str, dict] = {}
    for t, (_, _, rx, _) in FOOD_TAGS.items():
        if rx != "$^" and re.search(rx, name):
            tags[t] = feature(t, "name", 0.95)
        elif kind == "combo" and rx != "$^" and re.search(rx, norm(m["composition"])):
            tags[t] = feature(t, "composition", 0.9)
    if m["category"] in {"Роллы", "Японская кухня"}:
        tags["rolls"] = feature("rolls", "category", 0.9)
    if m["category"] == "Донер Кебаб" and "doner" not in tags:
        tags.setdefault("kebab", feature("kebab", "category", 0.8))
    if m["category"] in {"Мангал", "Блюда на мангале"}:
        tags["kebab"] = feature("kebab", "category", 0.85)
    if m["category"] == "Пиццеты":
        tags["pizza"] = feature("pizza", "category", 0.95)
    for t, kinds in {"soup": {"soup"}, "salad": {"salad"}, "breakfast": {"breakfast"}, "dessert": {"dessert"}}.items():
        if kind in kinds:
            tags[t] = feature(t, "category", 0.9)
    if kind in {"drink", "hot_drink"}:
        tags = {t: v for t, v in tags.items() if t in {"tea", "coffee"}}
        tags["drink"] = feature("drink", "category", 0.95)
    elif kind != "bread":
        tags.pop("bread", None)
    if kind == "combo":
        for t in ("fries", "tea", "coffee"):
            tags.pop(t, None)
    if kind == "bread":
        tags["bread"] = feature("bread", "category", 0.9)
    if kind == "kids":
        tags["kids"] = feature("kids", "category", 0.95)
    if m["id"] in {"MK239", "MK238", "MK711", "MK712"}:
        tags["dessert"] = feature("dessert", "description", 0.8)
    if kind == "dessert" and re.search(r"торт|чизкейк|бисквит|медовик|наполеон|бархат|пирожн", name + " " + desc):
        tags["cake"] = feature("cake", "name+description", 0.85)
    if m["id"] == "MK607":
        tags.pop("steak", None)
    e["tags"] = list(tags.values())
    e["cuisines"] = feature(cuisine_tags(m), "ресторан, раздел меню и название", 0.8)

    prot = proteins_of(m)
    if m["id"] in MANUAL and MANUAL[m["id"]][0] == "conflict":
        for p in prot:
            p["confidence"] = min(p["confidence"], 0.3)
    e["proteins"] = prot

    e["allergens_mentioned"] = [
        feature(a, "name" if re.search(rx, name) else "composition" if re.search(rx, norm(m["composition"])) else "description", 0.9)
        for a, (_, _, rx, _) in ALLERGENS.items() if re.search(rx, text)]

    has_desc = bool(desc.strip())
    if m["id"] in MANUAL and MANUAL[m["id"]][0] == "conflict":
        veg = feature("unknown", "название и описание расходятся", 0.1)
    elif prot or kind in {"combo", "group"}:
        veg = feature("no", "есть мясо, рыба или набор целиком", 0.9)
    elif kind in {"drink", "hot_drink"}:
        veg = feature("yes", "напиток", 0.9)
    elif has_desc and kind in {"salad", "side", "bread", "dessert", "breakfast", "main", "pastry", "snack"}:
        veg = feature("likely", "мясо и рыба в описании не названы", 0.6)
    elif has_desc and "овощном бульоне" in desc:
        veg = feature("likely", "описание: овощной бульон", 0.7)
    else:
        veg = feature("unknown", "состав или бульон не описан", 0.2)
    e["vegetarian"] = veg

    note = m["spiciness_note"]
    heat = "hot" if m["spiciness"] == "острое" else "garnish" if "острым перцем" in note else "tangy" if "пикантный" in note else "mild"
    e["heat"] = feature(heat, "spiciness + spiciness_note", 0.4 if "описания на сайте нет" in note else 0.8)

    if m["id"] in MANUAL:
        level, msg = MANUAL[m["id"]]
        e["issue"] = {"level": level, "message": msg}
    if m["id"] in DUPLICATES:
        e["duplicate_of"] = DUPLICATES[m["id"]]
    return e


def main() -> None:
    raw = SRC.read_bytes()
    db = json.loads(raw)
    items = {m["id"]: build(m) for m in db["menu"]}
    out = {"source_sha256": hashlib.sha256(raw).hexdigest(), "source_updated": db["updated"], "items": items}
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"enrichment.json: {len(items)} позиций, {OUT.stat().st_size // 1024} КБ")


if __name__ == "__main__":
    main()
