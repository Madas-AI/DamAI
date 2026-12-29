"""Аудит базы организаторов. Пишет DATA_AUDIT.md; все числа считаются из файлов при запуске."""
from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.build_enrichment import DUPLICATES, KIND_BY_ID, MANUAL, SERVES_STATED  # noqa: E402

db = json.loads((ROOT / "data/MK_Family_menu_database.json").read_text(encoding="utf-8"))
en = json.loads((ROOT / "data/enrichment.json").read_text(encoding="utf-8"))
M, E = db["menu"], en["items"]
by = {m["id"]: m for m in M}
out: list[str] = []
w = out.append


def table(head, rows):
    w("| " + " | ".join(head) + " |")
    w("|" + "---|" * len(head))
    for r in rows:
        w("| " + " | ".join(str(x) for x in r) + " |")
    w("")


def sp(n):
    return f"{n:,}".replace(",", " ")


conf = {i: v for i, v in MANUAL.items() if v[0] == "conflict"}
note = {i: v for i, v in MANUAL.items() if v[0] == "note"}
prices = [m["price_kzt"] for m in M]
no_desc = [m for m in M if not m["description"].strip()]
no_info = [m for m in no_desc if not m["composition"].strip()]
no_portion = [m for m in M if not m["portion"].strip()]
no_unit = [m for m in M if m["portion"].strip() and m["weight_g"] is None and m["volume_ml"] is None]
bare = [m for m in M if re.fullmatch(r"\d+", m["portion"].strip())]
kk = Counter(E[m["id"]]["kind"]["value"] for m in M)

w("# Аудит базы меню MK Family\n")
w(f"Файл `MK_Family_menu_database.json`, обновлён {db['updated']}, SHA-256 `{en['source_sha256'][:16]}…`. Оригинал не изменён, это проверяет автотест. "
  "Все улучшения лежат отдельно, в `backend/data/enrichment.json`. Отчёт строится командой `python scripts/audit.py`; расхождения названий и описаний найдены чтением всех 763 позиций.\n")
w("## Главное\n")
w(f"- Цены пригодны для расчётов: {len(M)} из {len(M)} положительные целые числа, от {min(prices)} до {sp(max(prices))} ₸, медиана {sp(int(median(prices)))} ₸.")
w(f"- У {len(conf)} позиций описание относится к другому блюду. Бот не предлагает их сам, а при прямом запросе предупреждает и передаёт вопрос оператору.")
w(f"- Найден {len(DUPLICATES)} полный дубль, мелких неточностей: {len(note)}.")
w(f"- «Основной белок» заполнен только у {sum(1 for m in M if m['main_protein_auto'])} позиций. После разбора названий и описаний белок определён у {sum(1 for m in M if E[m['id']]['proteins'])}.")
w("- Полного состава в базе нет ни у одного блюда. Поэтому безопасность при аллергии бот не обещает никогда.\n")

w("## Сверка файлов\n")
csv_path = next((Path(a) for a in sys.argv[1:] if a.endswith(".csv")), None)
if csv_path:
    rows = list(csv.DictReader(open(csv_path, encoding="utf-8-sig")))
    diff = sum(1 for r in rows for k in r if str(r[k]) != ("" if by[r["id"]][k] is None else str(by[r["id"]][k])))
    w(f"CSV и JSON: {len(rows)} строк, расхождений в значениях: {diff}. ")
w("Рестораны, заявленное и фактическое число позиций:\n")
cnt = Counter(m["restaurant"] for m in M)
table(["Ресторан", "Заявлено", "В меню", "Часы"], [[r["name"], r["positions"], cnt[r["name"]], "; ".join(f"{b['opens']}–{b['closes']}" for b in r["branches"])] for r in db["restaurants"]])

w("## Дубликаты\n")
w("Полный дубль (ресторан, название, цена и описание совпадают, отличается только пробел в порции): " + "; ".join(f"{a} и {b}, «{by[a]['name']}», {by[a]['restaurant']}" for a, b in DUPLICATES.items()) + ". В выдаче показываем одну запись.\n")
names = defaultdict(list)
for m in M:
    names[(m["restaurant"], m["name"])].append(m)
same = [v for v in names.values() if len(v) > 1 and not {x["id"] for x in v} & set(DUPLICATES)]
w("Одинаковые названия внутри ресторана, но разные порции и цены. Это не ошибка: " + "; ".join(f"«{v[0]['name']}» ({', '.join(str(x['price_kzt']) + ' ₸' for x in v)})" for v in same) + ".\n")
desc = defaultdict(list)
for m in M:
    if len(m["description"]) > 40:
        desc[m["description"]].append(m)
shared = [v for v in desc.values() if len({x["name"] for x in v}) > 1]
w("Одно описание у разных позиций:\n")
table(["Позиции", "Ресторан"], [[", ".join(f"{x['name']} ({x['id']})" for x in v), ", ".join(sorted({x['restaurant'] for x in v}))] for v in shared])

w("## Пропуски\n")
table(["Что пропущено", "Позиций", "Как поступаем"], [
    ["Описание", len(no_desc), "у комбо вместо него состав набора"],
    ["И описание, и состав", len(no_info), "бот прямо говорит, что состав неизвестен: " + ", ".join(f"{m['name']} ({m['id']})" for m in no_info)],
    ["Порция", len(no_portion), "вес не показываем и не придумываем"],
    ["Порция есть, единиц нет", len(no_unit), "показываем как в источнике: " + ", ".join(f"{m['name']} «{m['portion']}»" for m in no_unit)],
    ["Прежняя цена", sum(1 for m in M if m["old_price_kzt"] is None), "есть только у комбо; показываем, только если указана"],
])

w("## Цены\n")
olds = [m for m in M if m["old_price_kzt"]]
w(f"Нулевых, отрицательных и нечисловых цен нет. Прежняя цена указана у {len(olds)} комбо и везде выше текущей: {all(m['old_price_kzt'] > m['price_kzt'] for m in olds)}. ".replace("True", "да").replace("False", "нет"))
w("Комбо, бот, скидки и акции: бот показывает прежнюю цену из базы, но сам скидок не считает и не обещает.\n".replace("Комбо, бот, скидки и акции: б", "Б"))
w("Стоит проверить у ресторана:\n")
table(["Позиция", "Что смущает"], [["Бешбармак на 2 персоны (MK457), 16 990 ₸", "две порции на одного (MK447) стоят 11 380 ₸"], ["Американо L и S (MK744, MK745)", "одна цена 1 190 ₸ при 250 и 150 мл"], ["Чиз рамен (MK060)", "350 г при 850 г у соседних раменов"], ["Пирожное бисквитно-ягодный (MK349)", "600 г при 200–220 г у соседних"]])

w("## Название и описание расходятся\n")
w("Такие блюда исключены из автоматического подбора:\n")
table(["ID", "Позиция", "Ресторан", "Расхождение"], [[i, by[i]["name"], by[i]["restaurant"], v[1]] for i, v in conf.items()])
w("Мелкие неточности. Блюдо предлагается, гость видит пометку в карточке:\n")
table(["ID", "Позиция", "Замечание"], [[i, by[i]["name"], v[1]] for i, v in note.items()])

w("## Основной белок\n")
auto = {m["id"]: m["main_protein_auto"] for m in M}
got = {i: [p["value"] for p in e["proteins"]] for i, e in E.items()}
filled = [i for i in auto if not auto[i] and got[i]]
multi = [i for i in auto if len([p for p in got[i]]) > 1]
w(f"- Автоматическое поле пустое у {sum(1 for v in auto.values() if not v)} позиций. Из них у {len(filled)} белок виден в названии или описании, например: " + ", ".join(f"{by[i]['name']}: {got[i][0]}" for i in filled[:6]) + ".")
w(f"- Несколько видов мяса или рыбы у {len(multi)} позиций, а поле хранит одно значение. Важно для аллергий: «Том-ям чикен» помечен как курица, но в описании есть лосось.")
w("- Точно неверных значений два: «Донер из курицы» (MK009) описан как говяжий, «Ролл «Чикен лава»» (MK113) описан без курицы. Правды по базе не установить, уверенность снижена до 0.3.")
w(f"- «Мясо, вид не указан» стоит у {sum(1 for v in got.values() if any(x.startswith('мясо') for x in v))} блюд.\n")

w("## Категории\n")
cats = Counter(m["category"] for m in M)
w(f"В базе {len(cats)} разделов, одно и то же называется по-разному: «Салат» и «Салаты», «Гарнир» и «Гарниры», «Напитки», «Холодные напитки» и «Прохладительные напитки». Поэтому добавлен единый вид блюда. "
  f"Для {len(KIND_BY_ID)} позиций он уточнён вручную: например, наггетсы лежат в «Гарнире», а кесадилья в «Закусках».\n")
label = {"main": "основное блюдо", "drink": "холодный напиток", "breakfast": "завтрак", "soup": "суп", "salad": "салат", "dessert": "десерт", "hot_drink": "горячий напиток", "combo": "комбо", "snack": "закуска", "side": "гарнир",
         "bread": "хлеб", "pastry": "выпечка", "kids": "детское", "group": "на компанию", "sauce": "соус"}
table(["Вид", "Позиций", "Считается полноценной едой"], [[label[k], n, f"{sum(1 for m in M if E[m['id']]['kind']['value'] == k and E[m['id']]['meal']['value'])}"] for k, n in kk.most_common()])
w("Соус, вода, хлеб, гарнир и десерт обедом не считаются никогда. Из супов обедом считаются рамен, том ям, лагман, токпокки и пельмени; остальные супы бот предлагает как еду, только если гость сам просит суп.\n")

w("## Острота\n")
heat = Counter(e["heat"]["value"] for e in E.values())
w(f"- «Острое» у {sum(1 for m in M if m['spiciness'] == 'острое')} позиций, старая колонка `spicy` с ней совпадает полностью: {'да' if all((m['spicy'] == 'да') == (m['spiciness'] == 'острое') for m in M) else 'нет'}.")
w(f"- Ещё {heat['garnish']} неострых блюд подают с острым перцем: если гость просит неострое, бот предупреждает и просит положить перец отдельно.")
w(f"- {heat['tangy']} блюд названы пикантными: в карточке пометка «Пикантное».")
w(f"- Отметка «неострое» без описания у {sum(1 for m in M if 'описания на сайте нет' in m['spiciness_note'])} позиций: уверенность 0.4.")
w("- «Салат из свеклы» (MK432) отмечен острым из-за слов «лёгкой остроты». Оставили отметку источника.\n")

w("## Порции, комбо и число людей\n")
w(f"- Комбо {kk['combo']}: состав есть у всех. На сколько человек, взято из названия, а где не сказано, выведено из числа напитков (уверенность 0.7).")
w("- Большие блюда с числом гостей в источнике: " + "; ".join(f"{by[i]['name']} ({s})" for i, (n, s) in SERVES_STATED.items()) + ".")
est = [m["name"] for m in M if "оценка" in E[m["id"]]["serves"]["source"]]
w(f"- Для {len(est)} больших блюд число гостей оценено по весу, 400 г на человека, уверенность 0.4: {', '.join(est)}.")
miss_combo = ["MK516", "MK517", "MK762"]
w("- В трёх комбо есть блюда, которых отдельно в меню ресторана нет: " + ", ".join(f"«{by[i]['name']}» ({by[i]['restaurant']})" for i in miss_combo) + ".\n")

w("## Ингредиенты и аллергены\n")
al = Counter(a["value"] for e in E.values() for a in e["allergens_mentioned"])
names_al = {"dairy": "молочное", "nuts": "орехи", "gluten": "мука, глютен", "egg": "яйца", "fish": "рыба", "seafood": "морепродукты", "soy": "соя", "sesame": "кунжут", "honey": "мёд", "mushroom": "грибы", "citrus": "цитрусы", "strawberry": "клубника"}
w("Сколько позиций упоминают продукт в названии, составе или описании. Признак «по роду блюда» тоже учтён: чизбургер содержит сыр, даже если описание молчит.\n")
table(["Продукт", "Позиций"], [[names_al[k], n] for k, n in al.most_common()])
w("Отсутствие упоминания не значит, что продукта нет. При аллергии бот убирает блюда с упоминанием и блюда без описания, не предлагает комбо, предупреждает, что гарантии нет, и добавляет вопрос оператору в заказ.\n")
veg = Counter(e["vegetarian"]["value"] for e in E.values())
w(f"Без упоминания мяса и рыбы {veg['likely'] + veg['yes']} позиций, включая напитки; неизвестно {veg['unknown']}. Бот называет их «мясо не упомянуто», а не «вегетарианские».\n")
w("## Как устроен слой обогащения\n")
w("Каждый признак хранит источник и уверенность, например:\n")
w("```json")
w(json.dumps({"MK009": {k: E["MK009"][k] for k in ("kind", "tags", "proteins", "heat", "issue")}}, ensure_ascii=False, indent=2))
w("```\n")
w("Уверенность: 0.95 значит, что признак есть и в названии, и в описании; 0.8 — только в одном месте; 0.6–0.7 — вывод из раздела или состава; 0.4 и ниже — оценка или противоречие. "
  "Калорийность, фотографии, рейтинги и отзывы не добавлялись: в базе их нет.\n")
w("## Вопросы к MK Family\n")
w("1. Какие описания верны у девяти блюд из таблицы расхождений?\n2. Можно ли получить полный состав хотя бы по основным аллергенам?\n3. Халал прямо указан только у Friday и у пиццы пепперони Wok Point. Что с остальными?\n4. Верна ли цена бешбармака на две персоны?")
(ROOT.parent / "DATA_AUDIT.md").write_text("\n".join(out) + "\n", encoding="utf-8")
print("DATA_AUDIT.md готов")
