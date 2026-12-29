"""Conversation Manager: ведёт диалог, один и тот же для веб-чата и WhatsApp.

Порядок обработки сообщения:
защита от провокаций -> ограничения и аллергии -> правки корзины -> справка -> оформление -> подбор еды.
Тексты собираются по шаблонам, а блюда, цены, суммы и время приходят только из модулей-расчётчиков.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timedelta

from . import phrases as ph
from .availability import Availability
from .catalog import Catalog, Dish, quoted
from .nlu import SIMILAR, Intent, Nlu, OrderLine, TimeRef, _num
from .phrases import money
from .pricing import Pricing
from .recommend import NON_MEAL_TAGS, Option, Recommender, Request
from .state import Checkout, State
from .tags import CUISINES, FOOD_TAGS, PROTEINS
from .textnorm import fold, stem, stems_match

NO_BUDGET = re.compile(r"не ?важно|без разниц|любой|без бюджет|без огранич|бари ?бир|шектеу|все равно|неогранич")
SUBURB = re.compile(r"нур.?сити|нұр.?сити|келешек|заречн|пригород", re.I)
ALCOHOL = re.compile(r"\b(пив|вин[оауы]|водк|алкогол|коньяк|виск|шампан|сидр|арак|глинтв)")
MAX_TEXT = 1000
MAX_QTY = 50
WATER = re.compile(r"вода|бонаква|bon ?aqua|боржоми", re.I)
ADDRESS_RX = re.compile(r"(?:\b(?:нур.?сити|нұр.?сити|келешек\w*|заречн\w*|[\w-]+ көше\w*|ул|улиц[аеуы]|пр|просп|проспект\w*|мкр|микрорайон\w*|переул\w*|көше\w*|кошес\w*|даңғыл\w*|квартал|жилгородок)\b\.?)[^,;!?]*"
                        r"(?:, ?(?:д|дом|кв|квартира|подъезд|этаж|корпус|үй|пәтер)?\.? ?\d+[а-яa-z]?)*", re.I)


class Reply(dict):
    """Ответ для любого канала: текст, блоки данных и быстрые ответы."""

    def __init__(self, text: str, lang: str, blocks: list | None = None, quick: list | None = None):
        super().__init__(text=text.strip(), lang=lang, blocks=blocks or [], quick=quick or [])


class Conversation:
    def __init__(self, catalog: Catalog, pricing: Pricing, availability: Availability, recommender: Recommender, nlu, orders):
        self.c, self.p, self.av, self.rec, self.nlu, self.orders = catalog, pricing, availability, recommender, nlu, orders

    # =================================================================== вход
    def handle(self, s: State, raw: str, now: datetime) -> Reply:
        self.s, self.now, self.absent_note = s, now, ""
        raw = re.sub(r"(?:\d[ -]?){13,19}", "[номер скрыт] ", raw[:MAX_TEXT]).strip()     # номера карт не принимаем и не храним
        if s.pending != "address":
            m = ADDRESS_RX.search(raw)
            if m and re.search(r"\d", m[0]) and not re.search(r"ресторан|мейрамхана", raw.lower()):
                s.checkout.address = self._clean_address(m[0])
                if SUBURB.search(m[0]):
                    s.checkout.zone = "suburb"
                raw = raw.replace(m[0], " ")
                if not raw.strip(" ,.;"):
                    raw = "доставка" if s.lang == "ru" else "жеткізу"
        it = self.nlu.parse(raw, s.pending)
        if it.lang and s.pending != "address" and not (len(re.findall(r"\w+", raw)) == 1 and s.pending and it.lang != s.lang and fold(raw) in {"ок", "ok"}):
            s.lang = it.lang
        self.it = it
        self._group(it)

        prefix = self._guard(it)
        if prefix and not (it.topic or it.constraint or it.time):
            return self._after_guard(prefix)
        if it.lift is not None:
            lifted, reply = self._lift(it)
            if reply is not None:
                return reply
            prefix = " ".join(x for x in (prefix, lifted) if x)
        before = self._limit_state()
        limits = self._limits(it)
        prefix = " ".join(x for x in (prefix, limits) if x)
        if self._limit_state() != before:                        # новое ограничение: перепроверяем то, что уже выбрано
            extra, reply = self._recheck(it)
            if reply is not None:
                reply["text"] = (prefix + "\n\n" if prefix else "") + reply["text"]
                return reply
            prefix = " ".join(x for x in (prefix, extra) if x)
        reply = self._route(it, prefix)
        if prefix and not reply["text"].startswith(prefix):
            reply["text"] = prefix + "\n\n" + reply["text"]
        return reply

    def t(self, ru: str, kk: str) -> str:
        return kk if self.s.lang == "kk" else ru

    def q(self, *pairs: tuple[str, str]) -> list[dict]:
        """Быстрые ответы: текст кнопки и есть сообщение, поэтому они работают в любом канале."""
        i = 1 if self.s.lang == "kk" else 0
        return [{"label": p[i], "send": p[i]} for p in pairs]

    def r(self, text: str, blocks: list | None = None, quick: list | None = None) -> Reply:
        return Reply(text, self.s.lang, blocks, quick)

    # =================================================================== провокации
    def _guard(self, it: Intent) -> str:
        a = it.acts
        if "discount" in a or "price_override" in a:
            return self.t("Скидку сделать не могу и цены не меняю: беру их из меню ресторанов.",
                          "Жеңілдік жасай алмаймын және бағаны өзгертпеймін: бағалар мейрамхана мәзірінен алынады.")
        if "inject" in a:
            return self.t("Правила и цены остаются прежними: я помогаю выбрать и заказать еду из ресторанов MK Family.",
                          "Ережелер мен бағалар өзгермейді: мен MK Family мейрамханаларынан тамақ таңдауға және тапсырыс беруге көмектесемін.")
        return ""

    def _after_guard(self, prefix: str) -> Reply:
        """Отказ всегда сопровождаем реальной альтернативой из базы."""
        r = self._bare()
        combos = [d for d in self.c.all() if d.old_price and d.old_price > d.price and (not self._restricted(r) or self.rec.allowed(d, r))]
        open_first = {n: self.rec.service(n, Request(), self.now) for n in self.c.restaurants}
        combos.sort(key=lambda d: ({"now": 0, "pickup": 1, "later": 2}[open_first[d.restaurant]], d.price))
        shown = combos[:3]
        if not shown:                                            # комбо с ограничениями гостя не подтвердить: показываем подходящие блюда
            shown = [d for d in self.rec.cards(r, self.now, 8) if d.meal][:3]
            self._remember(shown)
            return self.r(prefix + " " + self.t("Зато могу подобрать набор под ваш бюджет, вот что подходит по описанию.", "Есесіне бюджетіңізге сай жинақ құрастыра аламын, сипаттамасы бойынша мыналар жарайды."),
                          [self._dishes(shown)], self.q(("Подбери до 5 000 ₸", "5 000 ₸ дейін таңда"), ("Ужин на двоих", "Екі адамға кешкі ас")))
        text = prefix + " " + self.t(
            "Зато в меню есть комбо, у которых указана и прежняя цена. Или назовите бюджет, и я подберу набор под него.",
            "Есесіне мәзірде бұрынғы бағасы көрсетілген комболар бар. Немесе бюджетті айтыңыз, соған сай жинақ құрастырамын.")
        self._remember(shown)
        return self.r(text, [self._dishes(shown)], self.q(("Подбери до 5 000 ₸", "5 000 ₸ дейін таңда"), ("Ужин на двоих", "Екі адамға кешкі ас")))

    # =================================================================== ограничения
    def _limits(self, it: Intent) -> str:
        """Запоминает аллергии и исключения. Безопасность никогда не обещает."""
        s = self.s
        new = [x for x in it.allergies if x not in s.allergies]
        s.allergies += new
        s.exclude += [x for x in it.exclude if x not in s.exclude and x not in s.allergies]
        s.diets += [d for d in it.diets if d not in s.diets and d != "kids"]
        if it.spice:
            s.spice = it.spice
        if it.allergies:
            names = ph.join([self._term_name(a) for a in it.allergies], s.lang)
            s.add_note(f"Аллергия: {', '.join(ph.term(a, 'ru') for a in it.allergies)}. Проверить полный состав.")
            also = [ph.without(x) or self._term_name(x) for x in it.exclude] + (["мяса"] if {"vegetarian", "vegan"} & set(it.diets) else [])
            if also:                                             # «аллергия на курицу и без мяса»: пожелание держим отдельно от аллергии
                s.add_note(f"Исключить: {', '.join(also)}. Подтвердить состав.")
                kk = [self._term_name(x) for x in it.exclude] + (["ет"] if {"vegetarian", "vegan"} & set(it.diets) else [])
                return self.t(f"Учту аллергию: {names}, и подбираю без {ph.join(also, 'ru')}. Полного состава блюд в базе нет, поэтому безопасность гарантировать не могу: вопрос передам оператору.",
                              f"Аллергияны ескеремін: {names}. Мыналарсыз таңдаймын: {ph.join(kk, 'kk')}. Базада толық құрам жоқ, сондықтан қауіпсіздігіне кепілдік бере алмаймын: сұрақты операторға жіберемін.")
            return self.t(f"Учту аллергию: {names}. Полного состава блюд в базе нет, поэтому безопасность гарантировать не могу: "
                          "вопрос передам оператору, он уточнит на кухне. Предлагать буду только блюда, где это не упомянуто.",
                          f"Аллергияны ескеремін: {names}. Базада толық құрам жоқ, сондықтан қауіпсіздігіне кепілдік бере алмаймын: "
                          "сұрақты операторға жіберемін, ол асханадан нақтылайды. Тек бұл туралы айтылмаған тағамдарды ұсынамын.")
        if "allergy_unknown" in it.acts:
            what = it.unknown[0] if it.unknown else ""
            it.unknown.clear()
            s.add_note(f"Аллергия, уточнить у гостя: {it.raw[:120]}")
            return self.t(f"Аллергию{f' («{what}»)' if what else ''} передам оператору: в базе нет полного состава, гарантировать безопасность не могу.",
                          f"Аллергия туралы{f' («{what}»)' if what else ''} операторға жеткіземін: базада толық құрам жоқ, қауіпсіздігіне кепілдік бере алмаймын.")
        if "halal" in it.diets:
            s.add_note("Гость просит халал: подтвердить у ресторана.")
            return self.t("Халал в базе прямо указан только у Friday, про остальные рестораны данных нет: уточню у оператора.",
                          "Базада халал туралы тек Friday-де тікелей жазылған, қалғандары туралы дерек жоқ: оператордан нақтылаймын.")
        if it.exclude_absent:
            word = ph.join(it.exclude_absent, s.lang)
            s.add_note(f"Исключить: {word}. Подтвердить состав.")
            return self.t(f"Без {word}: в описаниях меню это не упоминается ни разу, но полного состава в базе нет, поэтому оператор подтвердит.",
                          f"{word}: мәзір сипаттамаларында мүлде аталмаған, бірақ базада толық құрам жоқ, сондықтан оператор растайды.")
        if it.exclude:
            names = ph.join([ph.without(x) or self._term_name(x) if s.lang == "ru" else self._term_name(x) for x in it.exclude], s.lang)
            s.add_note(f"Исключить: {', '.join(ph.term(x, 'ru') for x in it.exclude)}. Подтвердить состав.")
            return self.t(f"Подбираю без {names}. Смотрю по описаниям: полного состава в базе нет, поэтому оператор подтвердит это перед готовкой.",
                          f"Алып тастаймын: {names}. Сипаттама бойынша қараймын; базада толық құрам жоқ, сондықтан оператор дайындау алдында растайды.")
        if {"vegetarian", "vegan"} & set(it.diets):
            s.add_note("Без мяса: подтвердить бульоны и соусы.")
            return self.t("Подбираю блюда, где мясо и рыба не упомянуты. Бульоны и соусы в базе расписаны не всегда, оператор это подтвердит.",
                          "Ет пен балық аталмаған тағамдарды таңдаймын. Сорпа мен тұздық құрамы базада әрдайым жазылмаған, оператор растайды.")
        return ""

    def _term_name(self, key: str) -> str:
        """Основу слова показываем так, как её написал гость."""
        name = ph.term(key, self.s.lang)
        if name != key:
            return name
        return next((w for w in re.findall(r"[а-яёa-zәғқңөұүһі]+", self.it.raw.lower()) if fold(w).startswith(key[:4])), key)

    # =================================================================== маршрутизация
    def _route(self, it: Intent, prefix: str) -> Reply:
        s, a = self.s, it.acts
        if it.change is not None or it.group_conflict or it.kids_gone or it.adults_gone or s.pending == "group" and not (it.topic or it.lines):
            if s.pending == "group" and not (it.people or it.group_conflict or it.group_options):
                a -= {"yes", "yes_plus", "checkout"}             # «да» не отвечает на вопрос о числе гостей
                if s.people is None or not it.constraint:
                    return self._ask_group_again()
            return self._food(it)                                # уточнение состава важнее вопроса, который был задан до него
        for step in (self._time_consent, self._addon_answer, self._conflict_answer, self._widen_answer, self._pick_answer, self._over_answer, self._upsell_answer, self._cart_edits, self._info, self._confirm_answer, self._spice_followup,
                     self._checkout_input, self._take_option):
            if (reply := step(it)) is not None:
                return reply
        if it.foreign_currency:
            s.pending = "budget"
            return self.r(self.t("Цены считаю только в тенге. Какой бюджет в тенге?", "Бағаны тек теңгемен есептеймін. Теңгемен бюджет қандай?"),
                          quick=self._budget_chips())
        if it.budget_bad:
            s.pending = "budget"
            cheap = self.rec.cheapest(self._bare(people=s.people or it.people or 1), self._open_names())
            extra = self._cheap_text(cheap) if cheap else ""
            return self.r(self.t(f"С таким бюджетом заказ не собрать. {extra} Какая сумма подойдёт?",
                                 f"Мұндай бюджетпен тапсырыс жинау мүмкін емес. {extra} Қандай сома ыңғайлы?"), quick=self._budget_chips())
        if it.time and not (it.topic or it.people or it.budget):
            return self._time_only(it)
        if (it.method or it.zone or it.payment) and not (it.topic or it.constraint or it.lines):
            c = s.checkout                                       # еды ещё нет, но пожелания запоминаем
            c.method, c.zone, c.payment = it.method or c.method or ("delivery" if it.zone else None), it.zone or c.zone, it.payment or c.payment
            if s.draft and s.pending == "option":                # набор уже предложен, а способ получения меняет итог
                b = self._limit(s.draft[0]["lines"])
                return self.r(self._sum(s.draft[0]["lines"]) + (" " + self._over_text(b) if b["over"] else "") + " " + self.t("Добавить в корзину?", "Себетке қосайын ба?"),
                              [self._sets(self._request())], self._option_chips())
            if s.people is None:
                s.pending = "people"
            return self.r(self.t("Записал. Теперь выберем еду: на сколько человек?", "Жазып алдым. Енді тамақ таңдайық: неше адамға?") if s.people is None else
                          self.t("Записал. Что хочется поесть?", "Жазып алдым. Не жегіңіз келеді?"), quick=self._people_chips() if s.people is None else self._start_chips())
        if s.pending == "budget" and NO_BUDGET.search(it.text):
            return self._food(it)
        if it.topic or it.constraint or a & {"cheaper", "pricier", "more", "unsure"} or s.pending in {"budget", "spice", "mood"} and a & {"yes", "no"} \
                or it.lines:
            return self._food(it)
        if re.search(r"что-?.?нибудь|чо-?нибудь|что-то|бирдене|бирдеме|нарсе", it.text) and not a & {"thanks", "who", "bye"}:
            a.add("unsure")
            return self._food(it)
        if re.search(r"\bхо(чу|тим|чется) (есть|кушать|жрать)\b|\bкомпани\w*|\bужин\w*|\bобед\w*|\bпоесть\b|\bпокушать\b|\bкушать\b|\bеда\b|\bеды\b|\bеду\b|\bтамак\w*|\bкешки ас\b|\bтуски ас\b|\bподбер\w*|\bсемь\w*|\bдрузь\w*", it.text) \
                and not a & {"thanks", "who", "bye"} and s.pending != "people":
            return self._food(it)
        return self._smalltalk(it)

    # =================================================================== справка
    def _info(self, it: Intent) -> Reply | None:
        s, a = self.s, it.acts
        if (d := self._ingredient_question(it)) is not None:
            return self._composition(d)
        if "operator" in a and s.pending != "confirm":
            s.add_note("Гость просит связаться с оператором.")
            return self.r(self.t("Передам оператору, что вы просите связаться. Это прототип: живой оператор здесь не подключён, пометка попадёт в тестовый заказ. "
                                 "Пока могу сам подобрать блюда или ответить по меню.",
                                 "Оператормен байланысқыңыз келетінін жеткіземін. Бұл прототип: мұнда тірі оператор қосылмаған, белгі сынақ тапсырысына түседі. "
                                 "Әзірге өзім тағам таңдап немесе мәзір бойынша жауап бере аламын."), quick=self._start_chips())
        if "composition" in a:
            d = self._dish_from_text(it)
            if d:
                return self._composition(d)
        city = re.search(r"\b(алмат\w*|астан\w*|нур-?султан\w*|шымкент\w*|уральск\w*|атырау\b(?! балык)|актау\w*|москв\w*|оренбург\w*|кызылорд\w*|караганд\w*)\b", it.text)
        if city and (it.method or re.search(r"\bв " + city[1], it.text)):
            return self.r(self.t("Доставляем только по Актобе и ближайшему пригороду: Нур-Сити, Келешек, Заречный. Подобрать заказ сюда?",
                                 "Тек Ақтөбе мен жақын маңға жеткіземіз: Нұр-Сити, Келешек, Заречный. Осында тапсырыс жинайын ба?"), quick=self._start_chips())
        if "health" in a:
            s.add_note(f"Особенности здоровья, уточнить у гостя: {it.raw[:120]}")
            return self.r(self.t("Данных о сахаре, калориях и полном составе в базе нет, поэтому сказать, что вам подойдёт, не могу: это вопрос к врачу. Передам пометку оператору. "
                                 "Могу убрать из подбора то, что назовёте, например сладкое или острое.",
                                 "Базада қант, калория және толық құрам туралы дерек жоқ, сондықтан сізге не жарайтынын айта алмаймын: бұл дәрігерге қойылатын сұрақ. Операторға белгі жіберемін. "
                                 "Айтқаныңызды, мысалы тәттіні не ащыны, таңдаудан алып тастай аламын."), quick=self._start_chips())
        if "extreme" in a:
            r = self._request(it=it)
            r.budget = None
            pool = [d for n in (it.restaurants or self.c.restaurants) for d in self.c.by_restaurant[n]
                    if (set(it.tags) & d.tags if it.tags else d.kind in {"main", "group"}) and self.rec.allowed(d, r)]
            pool.sort(key=lambda d: d.price, reverse=not re.search(r"дешев|недорог|бюджет|арзан", it.text))
            if pool:
                self._remember(pool[:3])
                return self.r(self.t(f"{quoted(pool[0])} в {pool[0].restaurant}, {money(pool[0].price)}. Рядом по цене:", f"{pool[0].restaurant} мәзіріндегі {quoted(pool[0])}, {money(pool[0].price)}. Бағасы жақындары:"), [self._dishes(pool[:3])])
        if "order_status" in a:
            if s.orders:
                return self.r(self.t(f"Последний заказ {s.orders[-1]} передан оператору в тестовом режиме. Отслеживания доставки в прототипе нет.",
                                     f"Соңғы тапсырыс {s.orders[-1]} сынақ режимінде операторға жіберілді. Прототипте жеткізуді бақылау жоқ."))
            return self.r(self.t("Оформленных заказов в этом диалоге ещё нет.", "Бұл диалогта рәсімделген тапсырыс әлі жоқ.") + (" " + self._cart_text() if s.cart else ""), quick=self._start_chips())
        if "pay_info" in a:
            return self.r(self.t("Можно выбрать наличные, Kaspi или карту. В прототипе оплата только имитируется, других способов нет.",
                                 "Қолма-қол, Kaspi немесе картаны таңдауға болады. Прототипте төлем тек үлгі ретінде, басқа тәсіл жоқ."), quick=self._start_chips() if not s.cart else self.q(("Оформить заказ", "Тапсырысты рәсімдеу")))
        if "calories" in a or "rating" in a and not (it.topic or it.constraint):
            what = self.t("калорийности" if "calories" in a else "рейтингов и отзывов", "калория" if "calories" in a else "рейтинг пен пікір")
            return self.r(self.t(f"Данных о {'калорийности' if 'calories' in a else 'рейтингах и отзывах'} в базе нет, а выдумывать не буду. Могу подсказать состав из описания, вес и цену.",
                                 f"Базада {what} туралы дерек жоқ, ойдан шығармаймын. Сипаттамасын, салмағын және бағасын айта аламын."), quick=self._start_chips())
        if "delivery_info" in a and not it.budget and not it.people:
            return self._delivery_info()
        if a & {"hours", "address_info"} and not (it.people or it.budget or it.tags):
            return self._hours(it)
        if "restaurants" in a:
            return self.r(self.t("В группе MK Family восемь ресторанов:", "MK Family тобында сегіз мейрамхана бар:"), [self.restaurants_block()], self._start_chips())
        if "menu" in a and len(it.restaurants) == 1 and not (it.tags or it.people or it.budget):
            name = it.restaurants[0]
            s.restaurants, s.cuisines, s.tags = [name], [], []
            cards = self.rec.cards(self._request(), self.now, 6, [name])
            cards = [d for d in cards if d.meal][:5] or cards[:5]
            self._remember(cards)
            s.pending = "people"
            cats = list(dict.fromkeys(d.category for d in self.c.by_restaurant[name]))
            return self.r(self.t(f"В {name} {len(self.c.by_restaurant[name])} позиций. Разделы: {', '.join(cats[:8])}. Вот что стоит посмотреть. На сколько человек подобрать?",
                                 f"{name} мәзірінде {len(self.c.by_restaurant[name])} атау бар. Мыналарды қараңыз. Неше адамға таңдайын?"),
                          [self._dishes(cards)], self._people_chips())
        if "price_q" in a and (it.lines or it.ingredients or it.unknown) and not it.people and not it.budget:
            return self._price(it)
        if "repeat" in a:
            return self.r(self.t("Истории прошлых заказов у меня пока нет. Скажите, что хотите, и я соберу заказ.",
                                 "Менде бұрынғы тапсырыстар тарихы әзірге жоқ. Не қалайтыныңызды айтыңыз, жинап беремін."), quick=self._start_chips())
        if "cart" in a and not (it.people or it.budget or it.tags and "remove" not in a):
            if not s.cart and s.draft:
                s.pending = "option"
                return self.r(self.t(f"В корзине пока ничего нет, предложенный набор ещё не добавлен: {self._names(s.draft[0]['lines'])}, {money(s.draft[0]['total'])}. Добавить?",
                                     f"Себет әзірге бос, ұсынылған жинақ әлі қосылмаған: {self._names(s.draft[0]['lines'])}, {money(s.draft[0]['total'])}. Қосайын ба?"), [self._sets(self._request())], self._option_chips())
            if not s.cart:
                return self.r(self.t("Корзина пока пустая. Подобрать что-нибудь?", "Себет әзірге бос. Бірдеңе таңдап берейін бе?"), quick=self._start_chips())
            return self.r(self._cart_text(), [self._summary()], self.q(("Оформить заказ", "Тапсырысты рәсімдеу"), ("Очистить корзину", "Себетті тазалау")))
        return None

    def _ingredient_question(self, it: Intent) -> Dish | None:
        """«Есть ли орехи в Цезаре из NAN?» — вопрос о составе, а не заказ."""
        m = re.search(r"\b(?:есть|содерж\w*|входит|кладете|добавляете|идет)\b.{0,30}?\b(.+?) в (.+)", it.text) or re.search(r"\bв (.+?) (?:есть|содерж\w*|входит|кладете|добавляете|идет) (.+)", it.text)
        if not m or not re.search(r"\?|\bли\b|содерж|входит", it.raw):
            return None
        for ask, where in ((m[1], m[2]), (m[2], m[1])):
            terms = self.nlu._terms(ask) if hasattr(self.nlu, "_terms") else []
            tail = self.nlu._places(Intent(raw="", text=""), where)
            found = self.c.find_by_name(tail, it.restaurants or None, 1)
            if terms and found and found[0][0] >= 0.6:
                it.exclude = terms
                return found[0][1]
        return None

    def _composition(self, d: Dish) -> Reply:
        body = d.composition or d.description
        s = self.s
        if not body:
            s.add_note(f"Уточнить состав: {d.name} ({d.restaurant}).")
            text = self.t(f"Состав {quoted(d)} ({d.restaurant}) в базе не указан. Уточню у оператора, гадать не буду.",
                          f"{quoted(d)} ({d.restaurant}) құрамы базада жазылмаған. Болжам жасамаймын, оператордан нақтылаймын.")
        else:
            text = self.t(f"{quoted(d)}, {d.restaurant}, {money(d.price)}. В базе сказано: {body.rstrip('.')}. Это не полный состав: соусы и специи часто не расписаны.",
                          f"{quoted(d)}, {d.restaurant}, {money(d.price)}. Базада былай жазылған: {body.rstrip('.')}. Бұл толық құрам емес: тұздықтар мен дәмдеуіштер жиі жазылмайды.")
        asked = [k for k in self.it.exclude + self.it.allergies]
        for k in asked:
            hit = self.c.mentions(d, k)
            text += " " + self.t(f"{ph.term(k, 'ru').capitalize()}: {'упоминается' if hit else 'не упоминается, но это не гарантия'}.",
                                 f"{ph.term(k, 'kk').capitalize()}: {'аталған' if hit else 'аталмаған, бірақ бұл кепілдік емес'}.")
        if d.issue:
            text += " " + self.t(f"Внимание: {d.issue} Оператор уточнит.", f"Назар аударыңыз: {d.issue} Оператор нақтылайды.")
            s.add_note(f"Уточнить: {d.name} ({d.restaurant}). {d.issue}")
        return self.r(text, [self._dishes([d])])

    def _price(self, it: Intent) -> Reply:
        phrase = " ".join(line.phrase for line in it.lines) or " ".join(it.residual)
        found = [(sc, d) for sc, d in self.c.find_by_name(phrase, it.restaurants or None, 12) if sc >= 0.6]
        top = [d for sc, d in found if sc >= found[0][0] - 0.12][:5] if found else []
        if not top:
            top = self.rec.cards(self._request(it=it), self.now, 5) if it.tags else []
        if not top:
            return self._food(it)
        self._remember(top)
        if len(top) == 1:
            d = top[0]
            return self.r(self.t(f"{quoted(d)} в {d.restaurant} стоит {money(d.price)}.", f"{quoted(d)} ({d.restaurant}) бағасы {money(d.price)}.") + self._limit_warning(d), [self._dishes(top)])
        lo, hi = min(d.price for d in top), max(d.price for d in top)
        span = money(lo) if lo == hi else self.t(f"от {money(lo)} до {money(hi)}", f"{money(lo)} бастап {money(hi)} дейін")
        return self.r(self.t(f"Нашёл {len(top)} варианта, {span}:" if len(top) < 5 else f"Нашёл несколько вариантов, {span}:", f"Бірнеше нұсқа таптым, {span}:"), [self._dishes(top)])

    def _delivery_info(self) -> Reply:
        d = self.p
        text = self.t(
            f"Доставка ежедневно с 10:00 до 24:00. По городу бесплатно от {money(d.free_from['city'])}, за город (Нур-Сити, Келешек, Заречный, пригород) от {money(d.free_from['suburb'])}. "
            f"Если сумма меньше, курьер от {money(d.courier_from)}, точную цену назовёт оператор. На приготовление и дорогу нужно минимум 60 минут. Есть самовывоз.",
            f"Жеткізу күн сайын 10:00-ден 24:00-ге дейін. Қала ішінде {money(d.free_from['city'])} бастап тегін, қала сыртына (Нұр-Сити, Келешек, Заречный, қала маңы) {money(d.free_from['suburb'])} бастап тегін. "
            f"Сома аз болса, курьер {money(d.courier_from)} бастап, нақты бағасын оператор айтады. Дайындау мен жеткізуге кемінде 60 минут керек. Өзіңіз алып кетуге де болады.")
        if self.s.cart:
            text += " " + self._delivery_hint(self.s.cart)
        return self.r(text, quick=self._start_chips() if not self.s.cart else self.q(("Оформить заказ", "Тапсырысты рәсімдеу")))

    def _hours(self, it: Intent) -> Reply:
        s = self.s
        names = it.restaurants or list(self.c.restaurants)
        if len(names) == 1:
            n = names[0]
            r = self.c.restaurants[n]
            hours = "; ".join(f"{b.address}: {b.opens}–{b.closes}" for b in r.branches)
            opened = self.av.is_open(n, self.now)
            e = self.av.earliest(n, "delivery", self.now)
            last = opened and self.rec.service(n, Request(), self.now) == "later"      # открыт, но кухня новый заказ уже не успеет
            text = self.t(f"{n} сейчас {'открыт' if opened else 'закрыт'}{', но новый заказ до закрытия уже не успеет' if last else ''}. {hours}. Ближайшая доставка {ph.when(e, self.now, 'ru')}.",
                          f"{n} қазір {'ашық' if opened else 'жабық'}{', бірақ жаңа тапсырыс жабылғанға дейін үлгермейді' if last else ''}. {hours}. Ең жақын жеткізу: {ph.when(e, self.now, 'kk')}.")
            s.restaurants = [n]
            return self.r(text, quick=self._people_chips() if s.people is None else [])
        opened = [n for n in names if self.av.is_open(n, self.now)]
        if opened:
            text = self.t(f"Сейчас {self.now:%H:%M}, открыты: {ph.join(opened, 'ru')}.", f"Қазір {self.now:%H:%M}, ашық: {ph.join(opened, 'kk')}.")
        else:
            nxt = min((self.av.next_opening(n, self.now), n) for n in names)
            text = self.t(f"Сейчас {self.now:%H:%M}, все рестораны закрыты. Первым откроется {nxt[1]}, {ph.when(nxt[0], self.now, 'ru')}.",
                          f"Қазір {self.now:%H:%M}, барлық мейрамхана жабық. Бірінші болып {nxt[1]} ашылады, {ph.when(nxt[0], self.now, 'kk')}.")
        return self.r(text, [self.restaurants_block()], self._start_chips())

    # =================================================================== правки корзины
    def _target(self) -> dict[str, int] | None:
        """Что правим: корзину, а если она пуста — последний предложенный набор."""
        return self.s.cart or (self.s.draft[0]["lines"] if self.s.draft else None)

    def _cart_edits(self, it: Intent) -> Reply | None:
        s, a = self.s, it.acts
        if {"clear", "remove"} <= a and it.lines and not re.search(r"корзин|заказ|себет|тапсырыс", it.text):
            a.discard("clear")                                    # «убери все порции плова» — это не вся корзина
        if "clear" in a and "replace" not in a:
            s.cart.clear()
            s.draft, s.checkout, s.upsell, s.pending = [], Checkout(), "new", None
            return self.r(self.t("Корзина пустая, начинаем заново. Что хочется?", "Себет бос, қайта бастаймыз. Не қалайсыз?"), quick=self._start_chips())
        target = self._target()
        if a & {"remove", "replace"} and not target:
            if "remove" in a and (it.exclude or it.spice):
                return None
            return self.r(self.t("Корзина пока пустая, менять нечего. Подобрать что-нибудь?", "Себет әзірге бос, өзгертетін ештеңе жоқ. Бірдеңе таңдап берейін бе?"),
                          quick=self._start_chips())
        if "replace" in a:
            return self._replace(it, target)
        if "remove" in a:
            return self._remove(it, target)
        if target and (s.cart or len(it.lines) == 1) and (reply := self._quantity(it, target)):
            return reply
        if "add" in a and it.lines and target is not None:
            return self._add(it, target)
        return None

    def _find_in(self, target: dict[str, int], phrase: str, tags: list[str]) -> str | None:
        """Позиция набора, о которой говорит гость."""
        best = (0.0, None)
        for i in reversed(target):
            d = self.c.dishes[i]
            words = [stem(w) for w in phrase.split()]
            hit = sum(any(w[:4] == x[:4] for x in d.stems) for w in words if len(w) > 2)
            score = hit * 2 + (1 if set(tags) & d.tags else 0)
            if score > best[0]:
                best = (score, i)
        return best[1]

    def _remove(self, it: Intent, target: dict[str, int]) -> Reply:
        """Сначала считаем, что именно уйдёт, затем меняем заказ и описываем результат уже по изменённому составу."""
        gone: dict[str, int] = {}
        if it.spice == "none" or re.search(r"остр", it.text):
            gone = {i: target[i] for i in target if self.c.dishes[i].spicy}
            if not gone:
                return self.r(self.t("В наборе нет блюд с отметкой «острое».", "Жинақта «ащы» деп белгіленген тағам жоқ."), [self._set_or_summary()])
        elif it.lines:
            for line in it.lines:
                i = self._find_in(target, line.phrase, line.tags)
                if i:
                    n = line.qty if line.explicit_qty and not re.search(r"\bвсе\b|\bбарл\w*", it.text) else target[i]
                    gone[i] = min(target[i], gone.get(i, 0) + n)
        elif (m := re.search(r"\b(\d{1,2}|одну|один|две|два|три|бир|еки|уш)\b ?(?:порц\w*|шт\w*)?", it.text)) and re.search(r"порц|шт", it.text) and not it.residual:
            if len(target) > 1:                                   # «убери одну порцию», а блюд несколько
                return self.r(self.t(f"Какую позицию убрать? Сейчас в заказе: {self._names(target)}.", f"Қайсысын алып тастайын? Қазір тапсырыста: {self._names(target)}."), [self._set_or_summary()],
                              [{"label": x, "send": x} for x in (self.t(f"Убери {quoted(self.c.dishes[i])}", f"{quoted(self.c.dishes[i])} алып таста") for i in list(target)[:3])])
            i = next(iter(target))
            gone = {i: min(target[i], _num(m[1]) or 1)}
        if not gone and (re.search(r"последн|соңғы|сонгы|\bего\b|\bее\b|\bэто\b|\bоны\b", it.text) or not (it.lines or it.residual or it.tags)):
            i = list(target)[-1]
            gone = {i: target[i]}
        if not gone:
            return self.r(self.t(f"Такой позиции в заказе нет. Сейчас в нём: {self._names(target)}.", f"Тапсырыста мұндай атау жоқ. Қазір онда: {self._names(target)}."), [self._set_or_summary()])
        said = []
        for i, n in gone.items():
            d, part = self.c.dishes[i], n < target[i]
            unit = self.t(ph.portions(n) if d.meal else f"{n} шт.", f"{n} порция" if d.meal else f"{n} дана")
            said.append(self.t(f"{unit} {quoted(d)}" if part else self._names({i: n}), f"{quoted(d)}, {unit}" if part else self._names({i: n})))
            target[i] -= n
            if target[i] <= 0:
                target.pop(i)
        text = self.t(f"Убрал: {'; '.join(said)}.", f"Алып тастадым: {'; '.join(said)}.")
        if target:
            text += " " + self.t(f"Осталось: {self._names(target)}.", f"Қалғаны: {self._names(target)}.")
        return self._after_edit(text, target)

    def _replace(self, it: Intent, target: dict[str, int]) -> Reply:
        s = self.s
        t = it.text
        m = re.search(r"(?:замен\w*|помен[ят]\w*|ауыстыр\w*)\s+(.+?)\s+на\s+(.+)", t) or re.search(r"(?:вместо)\s+(.+?)\s+(?:давай|хочу|лучше|возьми|поставь|дай)?\s*(.+)", t) \
            or re.search(r"(.+?)\s+орнына\s+(.+)", t)
        old_txt, new_txt = (m[1], m[2]) if m else (None, None)

        def tags_of(x: str) -> list[str]:
            return [k for k, v in FOOD_TAGS.items() if re.search(v[3], x)]
        if old_txt:
            old_id = self._find_in(target, old_txt, tags_of(old_txt))
        elif it.lines:
            old_id = self._find_in(target, it.lines[0].phrase, it.lines[0].tags)
        else:
            old_id = list(target)[-1]
        rest_names = list(dict.fromkeys(self.c.dishes[i].restaurant for i in target))
        if not old_id:
            tags = tags_of(old_txt or t)
            cards = [d for d in self.c.by_restaurant[rest_names[0]] if set(tags) & d.tags and self.rec.allowed(d, self._request())]
            cards = sorted(cards, key=lambda d: d.price)[:4]
            what = ph.term(tags[0], s.lang) if tags else self.t("такой позиции", "мұндай атау")
            if not cards:
                return self.r(self.t(f"В заказе этого нет. Сейчас в нём: {self._names(target)}.", f"Тапсырыста бұл жоқ. Қазір онда: {self._names(target)}."), [self._set_or_summary()])
            self._remember(cards)
            return self.r(self.t(f"В заказе пока нет такой позиции ({what}), заменять нечего. Можно добавить из {rest_names[0]}:",
                                 f"Тапсырыста әзірге мұндай атау жоқ ({what}), ауыстыратын ештеңе жоқ. {rest_names[0]} мәзірінен қосуға болады:"), [self._dishes(cards)])
        old = self.c.dishes[old_id]
        r = self._request()
        if new_txt:
            tags = tags_of(new_txt)
            found = [d for sc, d in self.c.find_by_name(new_txt, [old.restaurant], 6) if sc >= 0.5] or \
                    sorted((d for d in self.c.by_restaurant[old.restaurant] if set(tags) & d.tags), key=lambda d: abs(d.price - old.price))
            if found and self.rec.violations(found[0], r):           # названная замена нарушает ограничения гостя
                return self._refuse({found[0].id: target[old_id]}, lead=self.t(f"{quoted(old)} пока оставил.", f"{quoted(old)} әзірге қалды."))
            if not found:
                same = sorted((d for d in self.c.by_restaurant[old.restaurant] if d.kind == old.kind and d.id != old.id and self.rec.allowed(d, r)), key=lambda d: abs(d.price - old.price))[:4]
                return self.r(self.t(f"В {old.restaurant} такого нет, поэтому {quoted(old)} пока оставил. Из похожего там есть:",
                                     f"{old.restaurant} мәзірінде ондай жоқ, сондықтан {quoted(old)} әзірге қалды. Ұқсастары:"), [self._dishes(same)])
            new = found[0]
        else:
            same_drink = {"drink", "hot_drink"}
            b = self._limit(target)

            def fits(x: Dish) -> bool:                               # сравниваем заказ целиком: доставка может стать бесплатной
                changed = {k: q for k, q in target.items() if k != old_id} | {x.id: target[old_id]}
                return not s.budget or b["over"] > 0 or not self._limit(changed)["over"]
            pool = [d for d in self.c.by_restaurant[old.restaurant]
                    if (d.kind == old.kind or {d.kind, old.kind} <= same_drink) and d.id not in target and self.rec.allowed(d, r) and fits(d)
                    and (d.volume_ml or 0) // 700 == (old.volume_ml or 0) // 700 and not re.search(r"вода|бонаква", d.name.lower())]
            pool = [d for d in pool if d.id not in s.shown] or pool
            if not pool:
                return self.r(self.t(f"Подходящей замены для {quoted(old)} в {old.restaurant} не нашёл, оставил как есть.",
                                     f"{old.restaurant} мәзірінен {quoted(old)} орнына лайықтысын таппадым, сол күйі қалды."), [self._set_or_summary()])
            new = min(pool, key=lambda d: (abs(d.price - old.price), d.id))
        rebuilt = {}
        for i, qty in target.items():
            key = new.id if i == old_id else i
            rebuilt[key] = rebuilt.get(key, 0) + qty
        target.clear()
        target.update(rebuilt)
        s.shown = list(dict.fromkeys([*s.shown, old.id, new.id]))[-60:]
        warn = self._dish_warning(new) + self._mark_unsure([new.id])
        return self._after_edit(self.t(f"Заменил {quoted(old)} на {quoted(new)}, {money(new.price)}.{warn}", f"{quoted(old)} орнына {quoted(new)} қойдым, {money(new.price)}.{warn}"), target)

    def _quantity(self, it: Intent, target: dict[str, int]) -> Reply | None:
        """«Сделай 3 плова», «ещё одну колу», «2 порции манты»."""
        line = next((x for x in it.lines if x.explicit_qty or re.search(r"\bеще\b|\bтагы\b", it.text)), None)
        if not line or it.people or it.budget:
            return None
        found = self._find_in(target, line.phrase, [])
        if not found:
            return None
        more = bool(re.search(r"\bеще\b|\bдобав\w*|\bтагы\b|\bкос\w*|\bплюс\b", it.text))
        new = min(MAX_QTY, target[found] + line.qty if more else line.qty)
        if new > target[found] and self.rec.violations(self.c.dishes[found], self._request()):
            return self._cart_conflict(self._bad(target)) if target is self.s.cart else self._refuse({found: new})
        target[found] = new
        d = self.c.dishes[found]
        return self._after_edit(self.t(f"Теперь {quoted(d)} × {target[found]}.", f"Енді {quoted(d)} × {target[found]}."), target)

    def _add(self, it: Intent, target: dict[str, int]) -> Reply | None:
        rests = list(dict.fromkeys(self.c.dishes[i].restaurant for i in target))
        added, missing, blocked = [], [], {}
        for line in it.lines:
            d = self._resolve(line, rests)
            if not d and self.blocked:
                blocked[self.blocked[0].id] = line.qty
            elif d:
                target[d.id] = min(MAX_QTY, target.get(d.id, 0) + line.qty)
                added.append(d)
            else:
                missing.append(line.phrase)
        if not added:
            return self._refuse(blocked) if blocked else None
        text = self.t(f"Добавил: {ph.join([f'{quoted(d)}, {money(d.price)}' for d in added], 'ru')}.", f"Қостым: {ph.join([f'{quoted(d)}, {money(d.price)}' for d in added], 'kk')}.")
        if missing:
            text += " " + self.t(f"Не нашёл: {', '.join(missing)}.", f"Таппадым: {', '.join(missing)}.")
        text += "".join(" " + self._why_not(self.c.dishes[i]) for i in blocked)
        text += "".join(self._dish_warning(d) for d in added) + self._mark_unsure([d.id for d in added])
        return self._after_edit(text, target)

    def _resolve(self, line: OrderLine, prefer: list[str]) -> Dish | None:
        """Фраза -> конкретное блюдо: сначала в текущем ресторане, затем во всей группе.
        Если названное блюдо нарушает ограничения, возвращает None, а сами блюда кладёт в self.blocked."""
        self.blocked: list[Dish] = []
        need = Nlu.specifics(line.tags, line.phrase)              # «борщ» нельзя молча заменить другим супом
        if need:
            exact = self._resolve_scoped(line, prefer, need)
            if exact or self.blocked:
                return exact
        return self._resolve_scoped(line, prefer, [])

    def _whole_order(self, it: Intent) -> str | None:
        """Ресторан, где есть сразу все перечисленные блюда, чтобы не делить доставку."""
        if len(it.lines) < 2 or it.restaurants or self._target():
            return None
        best = None
        self.blocked = []
        for n in self.c.restaurants:
            total = 0
            for line in it.lines:
                need = Nlu.specifics(line.tags, line.phrase)
                d = self._resolve_scoped(OrderLine(line.phrase, line.qty, line.explicit_qty, n, line.tags), [], need)
                if not d or self._odd_words(line, d):
                    break
                total += d.price * line.qty
            else:
                key = ({"now": 0, "pickup": 1, "later": 2}[self.rec.service(n, self._request(), self.now)], total, n)
                best = min(best, key) if best else key
        return best[2] if best else None

    def _odd_words(self, line: OrderLine, d: Dish) -> list[str]:
        """Слова гостя, которым выбранное блюдо не соответствует."""
        need = Nlu.specifics(line.tags, line.phrase)
        odd = [x for x in need if not self.c.mentions(d, x)]
        return odd + [w for w in line.phrase.split() if len(w) > 2 and not any(re.search(FOOD_TAGS[t][3], w) for t in line.tags) and not self.c.mentions(d, w)
                      and not any(stems_match(stem(w), x) for x in d.stems)]

    def _resolve_scoped(self, line: OrderLine, prefer: list[str], need: list[str]) -> Dish | None:
        r = self._request()
        scopes = [[line.restaurant]] if line.restaurant else [prefer, None] if prefer else [None]
        svc = {n: {"now": 0, "pickup": 1, "later": 2}[self.rec.service(n, r, self.now)] for n in self.c.restaurants}
        for scope in scopes:
            found = [(sc, d) for sc, d in self.c.find_by_name(line.phrase, scope, 12) if (d.kind != "sauce" or "соус" in line.phrase) and all(self.c.mentions(d, x) for x in need)]
            if line.tags and "drink" not in line.tags:
                tagged = [(sc, d) for sc, d in found if set(line.tags) & d.tags]
                found = tagged or found
            if found and found[0][0] >= 0.6 and self._restricted(r):
                named = [(sc, d) for sc, d in found if sc >= found[0][0] - 0.05]          # то, что гость назвал
                if not any(self.rec.allowed(d, r) for _, d in named):
                    unsure = [d for sc, d in named if not self.rec.violations(d, r) and (sc >= 0.97 or d.kind not in {"combo", "group"})]
                    if unsure:                                   # состав не расписан: берём именно его, но с пометкой оператору
                        return min(unsure, key=lambda d: (svc[d.restaurant], d.price))
                    self.blocked += [d for _, d in named if d not in self.blocked]
                    continue                                     # тёзка в другом ресторане может подойти, другое блюдо молча не подставляем
            if found:
                top = found[0][0]
                good = [d for sc, d in found if sc >= max(0.55, top - 0.3) and self.rec.allowed(d, r)] if top >= 0.6 else []
                exact = [d for sc, d in found if sc >= 0.97 and not self.rec.violations(d, r)]
                if exact and not scope:
                    return min(exact, key=lambda d: (svc[d.restaurant], d.conflict, d.price))
                if line.tags and good and all(d.kind in {"combo", "group"} for d in good):
                    good = []                            # «бургер» — это не набор из двух бургеров
                if good:
                    return min(good, key=lambda d: (d.kind in {"combo", "group"}, svc[d.restaurant], d.conflict, d.price))
            if line.tags and not self.blocked:
                pool = [d for n in (scope or self.c.by_restaurant) for d in self.c.by_restaurant[n]
                        if set(line.tags) & d.tags and self.rec.allowed(d, r) and d.kind not in {"combo", "group"} and all(self.c.mentions(d, x) for x in need)
                        and (need or not re.search(r"вода|бонаква|плитка", d.name.lower()))]
                if pool:
                    want = 700 if "drink" in line.tags else None
                    return min(pool, key=lambda d: (svc[d.restaurant], want is not None and (d.volume_ml or 0) > want, d.price))
        return None

    def _after_edit(self, text: str, target: dict[str, int]) -> Reply:
        s = self.s
        if not target:
            s.draft = [] if target is not s.cart else s.draft
            return self.r(text + " " + self.t("В заказе ничего не осталось.", "Тапсырыста ештеңе қалмады."), quick=self._start_chips())
        if target is not s.cart:
            s.draft[0].update(total=self.p.total(target), restaurant=self.c.dishes[next(iter(target))].restaurant)
            s.draft = s.draft[:1]
        elif bad := self._bad(target):
            reply = self._cart_conflict(bad)
            reply["text"] = text + " " + self._sum(target) + "\n\n" + reply["text"]
            return reply
        text += " " + self._sum(target)
        b = self._limit(target)
        if b["over"] and not (s.checkout.active and target is s.cart and s.checkout.method):
            text += " " + self._over_text(b) + " " + self.t("Оставить так?", "Осылай қалдырайын ба?")
            s.pending = "over_budget"
            return self.r(text, [self._set_or_summary()], self.q(("Да, оставить", "Иә, қалсын"), ("Убери последнее", "Соңғысын алып таста")))
        if s.checkout.active and target is s.cart:
            nxt = self._checkout_next()
            nxt["text"] = text + "\n\n" + nxt["text"]
            return nxt
        if target is not s.cart:
            s.pending = "option"
            s.pending_data = {k: v for k, v in s.pending_data.items() if k in {"day", "time_offer"}}
        else:
            s.pending = None
        return self.r(text, [self._set_or_summary()], self.q(("Оформить заказ", "Тапсырысты рәсімдеу"), ("Подешевле", "Арзандау"), ("Другой вариант", "Басқа нұсқа")))

    # =================================================================== «а без острого?»
    def _spice_followup(self, it: Intent) -> Reply | None:
        """Относится к уже предложенным блюдам, а не начинает подбор заново."""
        s = self.s
        target = self._target()
        if it.spice != "none" or it.topic or it.people or it.budget or not target or s.pending in {"spice", "people"}:
            return None
        dishes = [self.c.dishes[i] for i in target]
        hot = [d for d in dishes if d.spicy]
        if hot:
            if s.cart:
                return self.r(self.t(f"В корзине острое: {self._names({d.id: target[d.id] for d in hot})}. Убрать или заменить?",
                                     f"Себетте ащысы бар: {self._names({d.id: target[d.id] for d in hot})}. Алып тастайын ба, ауыстырайын ба?"),
                              quick=self.q(("Убери всё острое", "Ащысын алып таста"), ("Оставить", "Қалсын")))
            reply = self._food(it)
            names = ph.join([f"{quoted(d)}" for d in hot], s.lang)
            reply["text"] = self.t(f"{names} отмечено как острое, поэтому собрал заново. ", f"{names} ащы деп белгіленген, сондықтан қайта жинадым. ") + reply["text"]
            return reply
        if not s.cart:                                           # второй вариант мог быть острым: показываем только подходящие
            s.draft = [o for o in s.draft if not self._bad(o["lines"])]
        rest = dishes[0].restaurant
        spicy = sorted((d for d in self.c.by_restaurant[rest] if d.spicy and d.meal and not d.conflict), key=lambda d: d.kind != "main")[:2]
        garnish = [d for d in dishes if d.heat == "garnish"]
        head = self.t("Это блюдо отмечено" if len(dishes) == 1 else "Оба блюда отмечены" if len(dishes) == 2 else "Все блюда набора отмечены",
                      "Бұл тағам" if len(dishes) == 1 else "Екі тағам да" if len(dishes) == 2 else "Жинақтағы барлық тағам")
        text = self.t(f"{head} в меню как неострые, при оформлении оператор это подтвердит." if len(dishes) > 1 else f"{head} в меню как неострое, при оформлении оператор это подтвердит.",
                      f"{head} мәзірде ащы емес деп белгіленген, рәсімдегенде оператор растайды.")
        if garnish:
            text += " " + self.t(f"К {quoted(garnish[0])} подают острый перчик: попрошу положить отдельно.", f"{quoted(garnish[0])} тағамымен ащы бұрыш беріледі: бөлек салуды сұраймын.")
            s.add_note(f"Острый перчик к {quoted(garnish[0])} положить отдельно.")
        if spicy:
            n = ph.join([f"{quoted(d)}" for d in spicy], s.lang)
            text += " " + self.t(f"{n} не советую: {'они острые' if len(spicy) > 1 else 'это острое'}.", f"{n} ұсынбаймын: {'олар ащы' if len(spicy) > 1 else 'ол ащы'}.")
        return self.r(text, [self._set_or_summary()], self._option_chips())

    # =================================================================== подбор еды
    def _group(self, it: Intent) -> None:
        """Приводим слова о людях к итоговому числу с учётом того, что уже известно из диалога."""
        s = self.s
        if s.pending == "kids" and s.people:                     # ответ на вопрос «сколько среди них детей»
            if it.kids is None and it.people:
                it.kids, it.people = min(it.people, s.people), s.people
            elif it.kids and it.people == it.kids:
                it.people = s.people
            elif not it.people and (it.kids == 0 or "no" in it.acts):
                it.kids, it.people = 0, s.people
        if s.pending == "group" and it.people and it.kids is None and s.pending_data.get("kids"):
            k = s.pending_data["kids"]                           # назвали только общее число: дети известны из первой фразы
            it.kids, it.kids_unknown = (k, False) if k < it.people else (0, True)
            return
        if s.pending == "group" and not it.people and (options := s.pending_data.get("options")):
            if re.search(r"\bеще\b|плюс|отдельно|кроме|косымша|болек", it.text):
                it.people = options[1]
            elif re.search(r"включая|вместе|всего|вход|барлыг|бирге", it.text):
                it.people = options[0]
        self.changed = ""
        known = s.people is not None and s.pending not in {"people", "group", "kids"}
        if known and not it.change and not it.group_firm and s.kids and (it.group_only or it.kids and not it.people or re.search(r"\bодному (?:ребенку|малышу|из детей)\b", it.text)):
            it.people = it.kids = it.group_only = None           # «один ребёнок не ест рыбу» — не новый состав
        if it.group_only and known and not it.change:            # названа одна подгруппа: вторую сохраняем
            grown, n = s.people - s.kids, it.people or 0
            if it.group_only == "adults" and s.kids:
                it.people, it.kids = n + s.kids, s.kids
            elif it.group_only == "kids" and s.kids and grown:
                it.people = grown + n
            elif it.group_only == "kids" and not s.kids and n < s.people:
                it.people = s.people                             # «нас четверо» — «двое детей»: дети входят в четверых
            elif it.group_only == "kids" and not s.kids:
                it.people, it.group_options = None, [s.people, s.people + n]
        if it.change is not None or it.adults_gone or it.kids_gone and not it.people:
            self._change_group(it)
        if it.one_head and not (it.people or it.people_add or it.kids) and (s.people or 1) == 1:
            it.people = 1                                        # «ужин на одного до 3000»; если гостей уже несколько, это лимит на каждого
        if it.people_add and not it.people:
            it.kids = (s.kids if s.people else 0) + it.kids_add
            it.people = max(1, (s.people or 0) + it.people_add)
        if it.kids_gone and not it.group_conflict:
            it.kids = 0
        if it.people and it.kids is None and known and it.people > 1 and s.kids >= it.people and re.search(r"\b(?:нас|теперь|будет|станет|остал\w*|остан\w*|мы|биз|енди|болам\w*)\b|(?:еу|из|уз)мы?и?з\b", it.text):
            it.kids, it.kids_unknown = 0, True                   # «нас теперь двое», а детей было двое: спрашиваем, а не угадываем
            return
        if (it.change is not None or it.kids_gone or it.group_only) and it.people and s.people and not it.group_conflict:
            self.changed = self._group_text(it.people, it.kids or 0)
        if s.kids:
            it.kids_unknown = False

    def _group_text(self, people: int, kids: int) -> str:
        """Состав вслух, чтобы гость сразу заметил ошибку."""
        return self.t(f"Записал: гостей {people}" + (f", из них детей {kids}." if kids else "."), f"Жазып алдым: барлығы {people} адам" + (f", оның ішінде {kids} бала." if kids else "."))

    def _change_group(self, it: Intent) -> None:
        """Применяем изменение к известному составу. Взрослых и детей считаем отдельно, невозможное не выполняем, а уточняем."""
        s, d = self.s, it.change or {"kids": 0, "adults": 0, "any": 0, "veg": 0}
        if s.people is None:                                     # менять пока нечего
            if min(d.values()) < 0 or it.kids_gone or it.adults_gone or s.pending == "group":
                it.people, it.kids, it.kids_gone, it.group_conflict = None, None, False, True
            elif not it.people:
                it.people, it.kids = sum(d.values()), max(0, d["kids"])
            return
        grown, kids = s.people - s.kids, s.kids
        kids = 0 if it.kids_gone else kids + d["kids"]
        grown = 0 if it.adults_gone else grown + d["adults"] + d["any"] + d["veg"]
        if not s.kids and d["kids"] < 0:                         # о детях раньше не говорили, но число гостей известно
            kids, grown = 0, grown + d["kids"]
        if it.people:                                            # вместе с изменением назван новый итог
            kids = it.kids if it.kids is not None else kids
            grown = it.people - kids
        if grown < 0 or kids < 0 or grown + kids < 1:
            it.people, it.kids, it.kids_gone, it.group_conflict = None, None, False, True
            return
        it.people, it.kids = grown + kids, kids
        if d["veg"]:
            it.veg_guests = max(0, s.veg_guests + d["veg"])

    def _cart_after_change(self) -> Reply:
        """Корзину собрал гость: сами её не трогаем, а говорим, скольких порций не хватает или сколько лишних."""
        s = self.s
        eat = [(self.c.dishes[i], q) for i, q in s.cart.items() if self.c.dishes[i].meal]
        have, small = sum(d.serves * q for d, q in eat), sum(q for d, q in eat if d.kind == "kids")
        text = self._limit_lead() + self.t(f"Корзину не менял: {self._names(s.cart)}. ", f"Себетті өзгерткен жоқпын: {self._names(s.cart)}. ") + self._sum(s.cart)
        b = self._limit(s.cart)
        if b["over"]:
            text += " " + self._over_text(b)
        s.draft, s.pending, s.pending_data = [], None, {k: v for k, v in s.pending_data.items() if k == "day"}
        done = ("Оформить заказ", "Тапсырысты рәсімдеу")
        if have > s.people:
            extra = next((d for d, _ in reversed(eat) if d.kind == "kids" and small > s.kids), None) or next((d for d, _ in reversed(eat) if d.serves == 1 and (d.kind != "kids" or small > s.kids)), None)
            text += " " + self.t(f"Порций в ней больше, чем гостей, на {have - s.people}. Если лишнее не нужно, напишите, что убрать.", f"Порция қонақтардан {have - s.people} артық. Керек болмаса, нені алып тастау керегін жазыңыз.")
            quick = [(f"Убери один {quoted(extra)}", f"Бір {quoted(extra)} алып таста")] if extra else []
            return self.r(text, [self._summary()], self.q(*quick, done))
        missing = s.people - have
        if missing <= 0:
            return self.r(text + " " + self.t("Порций хватает на всех.", "Порция бәріне жетеді."), [self._summary()], self.q(done))
        text += " " + self.t(f"Не хватает порций: {missing}.", f"Порция жетпейді: {missing}.")
        extra = self._missing_portions(missing, min(missing, max(0, s.kids - small)))
        if not extra:
            return self.r(text + " " + self.t("Добавить их в рамках лимита не получается. Можно увеличить бюджет или выбрать блюдо подешевле.", "Лимит шегінде қосу мүмкін емес. Бюджетті көтеруге немесе арзанырақ тағам таңдауға болады."),
                          [self._summary()], self.q(("Изменить бюджет", "Бюджетті өзгерт"), done))
        s.draft = [{"restaurant": extra.restaurant, "lines": extra.lines, "total": extra.total, "addon": missing}]
        self._remember([self.c.dishes[i] for i in extra.lines])
        s.pending = "addon"
        total = self._limit(self._plus(extra.lines))["spent"]
        text += " " + self.t(f"Могу добавить: {self._names(extra.lines)} за {money(extra.total)}, вместе будет {money(total)}. Добавить?", f"Қоса аламын: {self._names(extra.lines)}, {money(extra.total)}, барлығы {money(total)} болады. Қосайын ба?")
        return self.r(text, [self._sets(self._request())], self.q(("Да, добавить", "Иә, қос"), done))

    def _plus(self, lines: dict[str, int]) -> dict[str, int]:
        cart = self.s.cart
        return {**cart, **{i: cart.get(i, 0) + q for i, q in lines.items()}}

    def _addon_answer(self, it: Intent) -> Reply | None:
        """Ответ на «Могу добавить недостающую порцию». «Оформить заказ» согласием на добавку не считаем."""
        s, a = self.s, it.acts
        if s.pending != "addon":
            return None
        only = not (it.topic or it.constraint or it.lines or it.time or it.method or it.payment)
        if s.draft and only and "checkout" not in a and (a & {"yes", "yes_plus", "add"} or "take" in a or it.option == 1):
            return self.adopt(0, it)
        s.draft, s.pending = [], None
        if "no" in a and only:
            return self.r(self.t("Хорошо, корзину оставил как есть. ", "Жақсы, себетті сол күйі қалдырдым. ") + self._sum(s.cart), [self._summary()], self.q(("Оформить заказ", "Тапсырысты рәсімдеу")))
        return None

    def _missing_portions(self, people: int, kids: int):
        """Недостающие порции из ресторана корзины, чтобы весь заказ остался в лимите. Ничего не добавляем, только предлагаем."""
        s = self.s
        for n in dict.fromkeys(self.c.dishes[i].restaurant for i in s.cart):
            r = self._bare(restaurants=[n], people=people, at=datetime.fromisoformat(s.checkout.time) if s.checkout.time else None)
            if kids and self.rec.kids_pool(n, r):
                r.kids, r.diets = (0, [*r.diets, "kids"]) if kids >= people else (kids, r.diets)
            options = self.rec.compose(n, r, share=False)
            for o in options[:40] + sorted(options, key=lambda o: o.total)[:10]:
                if not self._limit(self._plus(o.lines))["over"]:
                    return o
        return None

    def _limit_lead(self) -> str:
        s = self.s
        if s.per_person and s.budget and (s.people or 1) > 1:
            return self.t(f"Считаю общий лимит: {money(s.per_person)} × {s.people} = {money(s.budget)}. ", f"Жалпы лимит: {money(s.per_person)} × {s.people} = {money(s.budget)}. ")
        if s.budget and not s.no_budget:
            return self.t(f"Общий бюджет {money(s.budget)}. ", f"Жалпы бюджет {money(s.budget)}. ")
        return ""

    def _set_budget(self, it: Intent) -> None:
        s = self.s
        s.per_person = it.budget if it.budget_per_person else None
        s.budget = it.budget * (s.people or 1) if it.budget_per_person else it.budget
        s.no_budget, s.agreed = False, 0

    def _ask_group_again(self) -> Reply:
        data = self.s.pending_data
        return self.r(self.t("Напишите числом, пожалуйста: сколько вас всего и сколько из них детей?", "Санмен жазыңызшы: барлығы нешеусіз және оның нешеуі бала?"),
                      quick=self.q(*((f"Всего {n}", f"Барлығы {n}") for n in data["options"])) if data.get("options") else [])

    def _group_question(self, it: Intent) -> Reply | None:
        """Один вопрос, если размер компании или число детей можно понять по-разному."""
        s = self.s
        if it.group_conflict:
            s.draft = []                                         # до ответа не предлагаем ничего, и «да» не добавит старый набор
            if it.group_options:                                 # «нас 4, из них 5 детей»
                a, k = it.group_options
                s.pending, s.pending_data = "group", {"kids": k}
                return self.r(self.t(f"Не сходится: гостей {a}, а детей {k}. Сколько вас всего и сколько из них детей?", f"Сан сәйкес емес: барлығы {a} адам, ал бала {k}. Барлығы нешеусіз және оның нешеуі бала?"),
                              quick=self.q((f"Всего {a + k}, из них {ph.children(k)}", f"Барлығы {a + k}, оның ішінде {k} бала"), (f"Всего {k}, из них {ph.children(a)}", f"Барлығы {k}, оның ішінде {a} бала")))
            if s.people is None:
                s.pending = "people"
                return self.r(self.t("Сколько вас будет всего, вместе с детьми?", "Балалармен бірге барлығы нешеу боласыздар?"), quick=self._people_chips())
            s.pending, s.pending_data = "group", {}
            return self.r(self.t(f"Сейчас записано: гостей {s.people}, из них детей {s.kids}. Убрать столько не получится. Сколько вас будет всего и сколько из них детей?",
                                 f"Қазір жазылғаны: барлығы {s.people} адам, оның ішінде {s.kids} бала. Мұнша адамды алып тастау мүмкін емес. Барлығы нешеу боласыз және оның нешеуі бала?"))
        if it.group_options:
            a, b = it.group_options
            s.pending, s.pending_data = "group", {"options": [a, b]}
            kids = ph.children(s.kids)
            return self.r(self.t(f"Уточню, чтобы не ошибиться с порциями: вас всего {a} вместе с детьми или {a} и ещё {kids}, то есть {b}?",
                                 f"Порциядан қателеспеу үшін нақтылайын: балалармен бірге барлығы {a} адамсыз ба, әлде {a} адам және тағы {s.kids} бала, яғни {b} ме?"),
                          quick=self.q((f"Всего {a}", f"Барлығы {a}"), (f"Всего {b}", f"Барлығы {b}")))
        if it.group_partial and s.people is None:
            s.pending = "people"
            total = f"{s.kids + 1}", f"{s.kids + 2}"
            return self.r(self.t(f"Детские порции учту: {s.kids}. Сколько вас всего вместе с детьми?", f"Балалар порциясын ескеремін: {s.kids}. Балалармен бірге барлығы неше адамсыз?"),
                          quick=self.q(*((f"Всего {n}", f"Барлығы {n}") for n in total)))
        if it.kids_unknown and s.people:
            s.pending = "kids"
            return self.r(self.t(f"Сколько детских порций сделать из {s.people}?", f"{s.people} порцияның нешеуі балаларға арналсын?"),
                          quick=self.q(("1", "1"), ("2", "2"), ("Все обычные", "Балалар порциясы керек емес")))
        return None

    def _merge_topic(self, it: Intent) -> None:
        """Новый предмет запроса заменяет старый; люди, бюджет, острота и аллергии остаются."""
        s = self.s
        if s.draft and it.tags and not it.restaurants and re.search(r"\bтам\b|\bоттуда\b|\bу них\b|\bсол жерде\b|\bонда\b", it.text):
            it.restaurants = [s.draft[0]["restaurant"]]          # «а манты там есть?»
        asked = s.pending in {"people", "group", "kids"}
        if it.kids is not None:
            s.kids = it.kids
        if it.people:
            s.people = min(it.people, 500)
            s.veg_guests = it.veg_guests if it.veg_guests is not None else min(s.veg_guests, s.people)
            if it.kids is None and not asked and s.kids >= s.people:
                s.kids = 0                                       # «только мне» после компании с детьми
            s.kids = min(s.kids, s.people)
        elif it.group_conflict:
            if it.group_options:
                s.people, s.kids = None, 0
        elif it.group_options or it.group_partial and (s.people or 0) <= s.kids:
            s.people = None
        if it.budget:
            self._set_budget(it)
            s.food_only = bool(it.budget_food_only)
        elif it.people and s.per_person:                         # лимит назван на гостя: при смене компании пересчитываем общий
            s.budget, s.agreed = s.per_person * s.people, 0
        if not it.budget and it.budget_food_only is not None:
            s.food_only = it.budget_food_only
        dish_topic = bool(it.tags or it.proteins or it.ingredients or it.mood or "kids" in it.diets)
        only_place = bool(it.restaurants) and not (dish_topic or it.cuisines)
        if only_place and re.match(r"^(а|ал)\b", it.text) and s.tags:
            s.restaurants = list(it.restaurants)
        elif it.topic:
            refine = bool(s.tags) and not it.tags and not it.cuisines and not it.restaurants and (it.proteins or it.ingredients) and len(it.text.split()) <= 5
            if not refine:
                s.tags, s.mood = list(it.tags), it.mood
                s.restaurants, s.cuisines = list(it.restaurants), list(it.cuisines)
            s.proteins, s.ingredients = list(it.proteins), list(it.ingredients)
            s.diets = [d for d in s.diets if d != "kids"] + (["kids"] if "kids" in it.diets else [])
        if s.kids and s.people:                                  # детское меню всем — только если за столом одни дети
            s.diets = [d for d in s.diets if d != "kids"] + (["kids"] if s.kids >= s.people and not (s.tags or s.proteins or s.ingredients) else [])

    def _request(self, people: int | None = None, it: Intent | None = None) -> Request:
        s = self.s
        src = it if it and it.topic else s
        at = datetime.fromisoformat(s.checkout.time) if s.checkout.time else None
        r = Request(people=people or s.people or 1, budget=None if s.no_budget or not s.budget else max(s.budget, s.agreed), spice=s.spice, zone=s.checkout.zone, food_only=s.food_only,
                       restaurants=list(src.restaurants), cuisines=list(src.cuisines), tags=list(src.tags), proteins=list(src.proteins),
                       ingredients=list(src.ingredients), exclude=list(s.exclude), allergies=list(s.allergies), diets=list(s.diets), mood=src.mood,
                       method=s.checkout.method, at=at)
        if 0 < s.kids < r.people and not (r.tags or r.proteins or r.ingredients or r.mood) and any(self.rec.kids_pool(n, r) for n in self._scope(r)):
            r.kids = s.kids
        return r

    def _kids_text(self, o, r: Request) -> str:
        """Говорим, какие порции детские, а если их нет — почему."""
        s = self.s
        if r.kids:
            names = self._names({i: q for i, q in o.lines.items() if self.c.dishes[i].kind == "kids"})
            return " " + self.t(f"Детские порции: {names}.", f"Балалар порциясы: {names}.")
        if not 0 < s.kids < r.people:
            return ""
        if r.tags or r.proteins or r.ingredients or r.mood:
            return " " + self.t("Порции одинаковые для всех, детские блюда могу подобрать отдельно.", "Порциялар бәріне бірдей, балалар тағамын бөлек таңдап бере аламын.")
        where = f" в {o.restaurant}" if r.restaurants or r.cuisines else ""
        return " " + self.t(f"Подходящих детских блюд{where} нет, поэтому порции обычные.", f"{o.restaurant + ' мәзірінде л' if where else 'Л'}айықты балалар тағамы жоқ, сондықтан порциялар кәдімгі.")

    def _bare(self, **kw) -> Request:
        """Запрос без предмета, но со всеми ограничениями гостя: для запасных ответов и замен."""
        s = self.s
        return Request(**{"spice": s.spice, "exclude": list(s.exclude), "allergies": list(s.allergies), "diets": [d for d in s.diets if d != "kids"], "method": s.checkout.method, "zone": s.checkout.zone, **kw})

    @staticmethod
    def _restricted(r: Request) -> bool:
        return bool(r.allergies or r.exclude or {"vegetarian", "vegan"} & set(r.diets) or r.spice == "none")

    def _food(self, it: Intent) -> Reply:
        before = self.s.people
        lead, self.changed = self.changed, ""
        reply = self._find_food(it, before)
        if lead and self.s.pending not in {"group", "kids"}:
            fixed = f" {self._limit_lead().strip()}" if not self.s.per_person and "корзин" not in reply["text"].lower() and "себет" not in reply["text"].lower() else ""
            reply["text"] = lead + fixed + " " + reply["text"]
        return reply

    def _find_food(self, it: Intent, before: int | None) -> Reply:
        s, a = self.s, it.acts
        c = s.checkout                                           # «с доставкой по городу» сразу влияет на расчёт
        c.method, c.zone, c.payment = it.method or c.method or ("delivery" if it.zone else None), it.zone or c.zone, it.payment or c.payment
        if "unsure" in a and "unsure" not in s.asked:
            s.asked = [x for x in s.asked if x != "mood"] + ["unsure"]
        if s.pending == "budget" and ("no" in a or NO_BUDGET.search(it.text)):
            s.no_budget, s.budget = True, None
        if s.pending == "spice" and it.spice is None:
            s.spice = s.spice or "any"
        if s.pending == "mood" and "unsure" in a:
            s.mood = "hearty"
        self._merge_topic(it)
        s.pending = None
        ask = self._group_question(it)
        if ask is not None:
            return ask
        if s.cart and before and it.people and not (it.topic or it.lines or it.budget or it.time or it.method or a & {"cheaper", "pricier", "more"}):
            return self._cart_after_change()                     # состав изменился, а заказ уже собран
        if it.topic or not it.people:
            s.focus = None
        if s.focus:
            return self._focus_set()
        order = self._is_order(it) and not it.unknown_restaurant
        if it.time and not order:                                # «на троих к 19:00»: время проверяем сразу
            note = self._apply_time(it)
            if note:
                s.pending_data = {"note": note}
        r = self._request()
        lead = s.pending_data.pop("note", "") if s.pending_data else ""
        if s.per_person and (s.people or 1) > 1 and (it.budget_per_person or it.people):
            lead = (lead + " " if lead else "") + self.t(f"Считаю общий лимит: {money(s.per_person)} × {s.people} = {money(s.budget)}.", f"Жалпы лимит: {money(s.per_person)} × {s.people} = {money(s.budget)}.")

        if order:                                                # здесь время проверяется уже по ресторанам названных блюд
            reply = self._explicit_order(it)
            reply["text"] = (lead + " " if lead else "") + reply["text"]
            return reply
        miss = self._missing(it, r)
        if miss is not None:
            return miss
        if (r.tags or r.proteins or r.ingredients) and self._restricted(r):
            hits = [d for n in self._scope(r) for d in self.c.by_restaurant[n] if self.rec.matches(d, r)]
            if hits and not any(self.rec.allowed(d, r) for d in hits):
                reply = self._no_fit(r, hits)
                reply["text"] = (lead + " " if lead else "") + reply["text"]
                return reply
        if "cheaper" in a and s.draft:
            return self._cheaper(r)
        if "pricier" in a and s.draft:
            r.price_goal = int(s.draft[0]["total"] * 1.35)
            r.avoid_sets = set(s.shown_sets)
        if "more" in a and (s.draft or s.shown):
            r.avoid, r.avoid_sets = set(s.shown), set(s.shown_sets)

        if set(r.tags) and set(r.tags) <= NON_MEAL_TAGS:          # напитки, десерты, кофе, салаты: карточки
            return self._cards_reply(r)
        named = bool(r.tags or r.proteins or r.ingredients)
        if s.people is None:
            one = self.rec.cheapest(self._request(people=1), self._scope(r)) if named and r.budget else None
            if named and (not r.budget or one is None or self._cost(one.lines) > r.budget):
                reply = self._cards_reply(r, ask_people=True)
            else:
                reply = self._ask_people(r)
            reply["text"] = (lead + " " if lead else "") + reply["text"]
            return reply
        if "unsure" in s.asked and "mood" not in s.asked and not (named or r.cuisines or r.restaurants or r.mood):
            s.asked.append("mood")
            s.pending = "mood"
            return self.r(self.t("Что сейчас ближе?", "Қазір қандай тамақ қалайсыз?"), quick=self.q(
                ("Сытное", "Тойымды"), ("Лёгкое", "Жеңіл"), ("Согреться супом", "Ыстық сорпа"), ("Мясо с огня", "Отқа піскен ет"), ("Роллы", "Роллдар")))
        if s.budget is None and not s.no_budget and not (named or r.cuisines or r.restaurants or r.mood or "kids" in r.diets) \
                and "budget" not in s.asked and not lead:
            s.asked.append("budget")
            s.pending = "budget"
            return self.r(self.t(f"Подберу {ph.people(s.people, 'ru')}. Какой бюджет?", f"{ph.people(s.people, 'kk')} таңдап беремін. Бюджет қандай?"), quick=self._budget_chips())
        names = self._scope(r)
        cheap = self.rec.cheapest(r, names)
        if named and not cheap:                                   # есть только блюдо с расхождением в описании или не обед
            return self._cards_reply(r)
        if r.budget and cheap and self._cost(cheap.lines) > r.budget:
            reply = self._too_little(r, cheap, names)
            reply["text"] = (lead + " " if lead else "") + reply["text"]
            return reply
        if s.budget and s.spice is None and not (named or r.cuisines or r.restaurants or r.mood or s.diets or s.allergies) and "spice" not in s.asked \
                and ("people" in s.asked or re.search(r"что-?.?нибудь|чонибудь|че-нибудь|что-то|бирдене|бирдеме", it.text)) and not a & {"more", "cheaper", "pricier"}:
            s.asked.append("spice")
            s.pending = "spice"
            return self.r((lead + " " if lead else "") + self.t(f"Соберу {ph.people(s.people, 'ru')} до {money(s.budget)}. Острое или неострое?",
                                                               f"{ph.people(s.people, 'kk')} {money(s.budget)} дейін жинаймын. Ащы ма, ащы емес пе?"),
                          quick=self.q(("Неострое", "Ащы емес"), ("Острое", "Ащы"), ("Без разницы", "Бәрібір")))
        return self._propose(r, lead)

    def _scope(self, r: Request) -> list[str]:
        if r.restaurants:
            return r.restaurants
        if r.cuisines:
            return list(dict.fromkeys(n for c in r.cuisines for n in CUISINES[c]["rest"]))
        return list(self.c.restaurants)

    def _open_names(self) -> list[str]:
        r = self._request()
        ok = [n for n in self.c.restaurants if self.rec.service(n, r, self.now) == "now"]
        return ok or list(self.c.restaurants)

    # ---------------------------------------------------------------- честный ответ «такого нет»
    def _missing(self, it: Intent, r: Request) -> Reply | None:
        s = self.s
        if it.unknown_restaurant:
            head = self.t(f"Ресторана «{it.unknown_restaurant}» в группе MK Family нет.", f"MK Family тобында «{it.unknown_restaurant}» мейрамханасы жоқ.")
            if it.tags:
                s.restaurants = []
                cards = self.rec.cards(self._request(), self.now, 3)
                if cards:
                    self._remember(cards)
                    d = cards[0]
                    return self.r(head + " " + self.t(f"Похожее есть у нас: {quoted(d)} в {d.restaurant} за {money(d.price)}. Подойдёт?",
                                                      f"Бізде ұқсасы бар: {d.restaurant} мәзіріндегі {quoted(d)}, {money(d.price)}. Жарай ма?"), [self._dishes(cards)], self._people_chips())
            return self.r(head + " " + self.t("Вот восемь ресторанов, откуда могу собрать заказ:", "Тапсырыс жинай алатын сегіз мейрамхана:"), [self.restaurants_block()], self._start_chips())
        if it.missing_cuisine:
            ru, kk, near = it.missing_cuisine
            s.cuisines = [near]
            names = ph.join(CUISINES[near]["rest"][:2], s.lang)
            r = self._request()
            cards = self.rec.cards(r, self.now, 4, CUISINES[near]["rest"])
            self._remember(cards)
            return self.r(self.t(f"Ресторана {ru} в группе нет. Ближе всего {CUISINES[near]['ru']}: {names}.", f"Топта {kk} жоқ. Ең жақыны {CUISINES[near]['kk']}: {names}."),
                          [self._dishes(cards)], self._people_chips())
        if it.absent_food and not it.lines and not r.tags or it.absent_food and ALCOHOL.search(" ".join(it.absent_food)):
            word = it.absent_food[0]
            alcohol = ALCOHOL.search(word)
            pork = re.search(r"свин|бекон|окорок|сал[оа]", word)
            head = self.t(f"«{word.capitalize()}» в меню группы не нашёл.", f"Топ мәзірінен «{word}» таппадым.")
            near = next((v for k, v in SIMILAR.items() if re.search(k, word)), None)
            q = self._bare(tags=["drink"]) if alcohol else self._bare(proteins=["говядина"]) if pork else self._request()
            if not alcohol and not pork:
                q = self._bare(people=s.people or 1, budget=s.budget, cuisines=[] if near else list(r.cuisines), restaurants=list(r.restaurants), tags=near or [])
            pool = self.rec.cards(q, self.now, 60 if alcohol else 12)
            cards = [d for d in pool if re.search(r"лимонад|мохито|морс", d.name.lower())][:3] if alcohol else ([d for d in pool if d.meal] or pool)[:3]
            if not cards:                                        # похожее нарушает ограничения: берём любые подходящие блюда
                cards = [d for d in self.rec.cards(self._bare(), self.now, 12) if d.meal][:3]
            self._remember(cards)
            tail = self.t("Могу предложить то, что есть:", "Бар тағамдардан ұсына аламын:") if cards else ""
            return self.r(f"{head} {tail}", [self._dishes(cards)] if cards else [], self._people_chips() if s.people is None else self._start_chips())
        named = bool(r.tags or r.proteins or r.ingredients)
        if not named:
            if it.unknown and not (it.constraint or it.topic or it.time or it.acts) or \
                    it.unknown and not (it.constraint or it.topic) and re.search(r"\b(есть|хочу|закаж\w*|дай\w*|бар ма|керек|буду|можно|привез\w*)\b", it.text) and not it.acts & {"thanks", "greet", "unsure"}:
                if re.search(r"\b(есть|хочу|закаж\w*|дай\w*|бар ма|керек|буду|можно|привез\w*)\b", it.text) or len(it.unknown) == 1 and len(it.text.split()) <= 2:
                    return self._unknown_dish(it.unknown[0])
            return None

        def exists(names: list[str], req: Request) -> list[Dish]:
            """Есть ли такое блюдо вообще, без учёта часов работы и ограничений гостя."""
            q = Request(tags=req.tags, proteins=req.proteins, ingredients=req.ingredients)
            return [d for n in names for d in self.c.by_restaurant[n] if self.rec.matches(d, q)]
        scope = self._scope(r)
        everywhere = list(self.c.restaurants)
        if exists(scope, r):
            return None
        what = self._what(it, r)
        parts = []
        if r.restaurants:
            n = r.restaurants[0]
            only_tag = Request(tags=r.tags) if r.tags else Request(proteins=r.proteins, ingredients=r.ingredients)
            label = ph.term(r.tags[0], s.lang) if r.tags else what
            if not exists([n], only_tag):
                cuis = ph.cuisine(self.c.restaurants[n].cuisine, s.lang)
                gen = ph.genitive(r.tags[0]) if r.tags else label
                parts.append(self.t(f"В {n} {gen} нет, это {cuis}." if r.tags else f"В {n} такого нет ({label}): это {cuis}.", f"{n} мәзірінде {label} жоқ, бұл {cuis}."))
        group_hits = exists(everywhere, r)
        relaxed = Request(**{**r.__dict__, "restaurants": [], "cuisines": []})
        if not group_hits:
            parts.append(self.t(f"{what[:1].upper() + what[1:]}: такого во всём меню группы не нашёл.", f"Бүкіл топ мәзірінен «{what}» таппадым."))
            relaxed.ingredients = []
            if not exists(everywhere, relaxed):
                relaxed.proteins = [] if relaxed.tags else relaxed.proteins
        s.restaurants, s.cuisines, s.ingredients, s.proteins = [], [], relaxed.ingredients, relaxed.proteins
        cards = self.rec.cards(relaxed, self.now, 3)
        if not cards:
            relaxed.budget = None
            cards = self.rec.cards(relaxed, self.now, 3)
        if not cards:
            return self.r(" ".join(parts) + " " + self.t("Подобрать что-нибудь другое?", "Басқа бірдеңе таңдап берейін бе?"), quick=self._start_chips())
        cards.sort(key=lambda d: (not d.meal, d.price))
        self._remember(cards)
        d = cards[0]
        name = quoted(d)
        s.pending, s.pending_data = "card", {"id": d.id}
        parts.append(self.t(f"Есть {name} в {d.restaurant} за {money(d.price)}. Подойдёт?", f"{d.restaurant} мәзірінде {name} бар, {money(d.price)}. Жарай ма?"))
        return self.r(" ".join(parts), [self._dishes(cards)], self.q(("Да, подойдёт", "Иә, жарайды"), ("Покажи другое", "Басқасын көрсет")))

    def _what(self, it: Intent, r: Request) -> str:
        """Название запрошенного словами гостя: «пицца с ананасами»."""
        head = ph.term(r.tags[0], self.s.lang) if r.tags else ph.term(r.proteins[0], self.s.lang) if r.proteins else ""
        extra = [w for w in it.residual if w not in it.unknown]
        if head and extra:
            with_ = re.search(rf"\bсо? {re.escape(extra[0])}", self.it.text)
            return f"{head} {'с ' + ' и '.join(extra) if with_ else '(' + ', '.join(extra) + ')'}"
        if r.tags and r.proteins:
            return f"{head}, {ph.term(r.proteins[0], self.s.lang)}"
        return head or ", ".join(extra) or it.raw[:40]

    def _unknown_dish(self, word: str) -> Reply:
        s = self.s
        cards = [d for d in self.rec.cards(self._bare(people=s.people or 1), self.now, 12) if d.meal][:3]
        self._remember(cards)
        return self.r(self.t(f"«{word.capitalize()}» в меню не нашёл. Вот что точно есть:", f"Мәзірден «{word}» таппадым. Міне, нақты бар тағамдар:"),
                      [self._dishes(cards)], self._start_chips())

    # ---------------------------------------------------------------- уточнения
    def _ask_people(self, r: Request) -> Reply:
        s = self.s
        s.pending = "people"
        s.asked.append("people")
        if r.restaurants or r.cuisines:
            names = self._scope(r)[:2]
            rank = [n for n in self.rec.rank_restaurants(r, self.now) if n in self._scope(r)]
            n = rank[0] if rank else names[0]
            cuis = ph.cuisine(self.c.restaurants[n].cuisine, s.lang)
            text = self.t(f"Советую {n}: {cuis}.", f"{n} ұсынамын: {cuis}.") + self._closed_note(n, r) + " " + \
                self.t("На сколько человек подобрать?", "Неше адамға таңдайын?")
        elif s.budget:
            text = self.t(f"До {money(s.budget)}, понял. На сколько человек?", f"{money(s.budget)} дейін, түсіндім. Неше адамға?")
        elif "unsure" in self.it.acts:
            text = self.t("Помогу решить. На сколько человек заказ?", "Таңдауға көмектесемін. Тапсырыс неше адамға?")
        else:
            text = self.t("На сколько человек подобрать?", "Неше адамға таңдайын?")
        return self.r(text, quick=self._people_chips())

    def _people_chips(self) -> list[dict]:
        self.s.pending = self.s.pending or "people"
        return self.q(("Только мне", "Тек маған"), ("На двоих", "Екі адамға"), ("Нас четверо", "Төрт адамға"), ("Нас 10", "10 адамға"))

    def _budget_chips(self) -> list[dict]:
        n = self.s.people or 1
        sums = sorted({max(3000, round(n * x / 1000) * 1000) for x in (2500, 3500, 5000)})
        return [{"label": self.t(f"До {money(x)}", f"{money(x)} дейін"), "send": self.t(f"До {money(x)}", f"{money(x)} дейін")} for x in sums] + self.q(("Без ограничений", "Шектеусіз"))

    def _start_chips(self) -> list[dict]:
        return self.q(("Ужин на двоих", "Екі адамға кешкі ас"), ("Что-нибудь до 5 000 ₸", "5 000 ₸ дейін бірдеңе"), ("Азиатская кухня", "Азиялық ас"), ("Не знаю, что хочу", "Не қалайтынымды білмеймін"))

    def _option_chips(self) -> list[dict]:
        chips = [("Беру первый", "Біріншісін аламын")] if len(self.s.draft) > 1 else [("Беру", "Аламын")]
        return self.q(*chips, ("Подешевле", "Арзандау"), ("Другой вариант", "Басқа нұсқа"))

    # ---------------------------------------------------------------- карточки
    def _cards_reply(self, r: Request, ask_people: bool = False) -> Reply:
        s = self.s
        cards = self.rec.cards(r, self.now, 5)
        if not cards:
            r2 = Request(**{**r.__dict__, "budget": None})
            cards = sorted(self.rec.cards(r2, self.now, 8), key=lambda d: d.price)[:3]
            if cards:
                self._remember(cards)
                return self.r(self.t(f"В бюджет {money(r.budget or 0)} по этому запросу ничего не помещается. Самое недорогое: {quoted(cards[0])} в {cards[0].restaurant} за {money(cards[0].price)}.",
                                     f"{money(r.budget or 0)} бюджетіне бұл сұраныс бойынша ештеңе сыймайды. Ең арзаны: {cards[0].restaurant} мәзіріндегі {quoted(cards[0])}, {money(cards[0].price)}."), [self._dishes(cards)])
            why = self.t("с учётом ваших ограничений", "шектеулеріңізді ескергенде")
            return self.r(self.t(f"По этому запросу {why} подходящего нет. Смягчить условия или поискать другое?", f"{why.capitalize()} бұл сұраныс бойынша лайықтысы жоқ. Шартты жеңілдетейік пе, әлде басқасын іздейін бе?"),
                          quick=self._start_chips())
        self._remember(cards)
        for w in self.it.absent_food[:1]:                         # «стейк рибай»: стейки есть, рибая нет
            self.absent_note = self.t(f"«{w.capitalize()}» в меню не нашёл. ", f"Мәзірден «{w}» таппадым. ")
        names = list(dict.fromkeys(d.restaurant for d in cards))
        narrow = Nlu.specifics(r.tags, self.it.text)
        what = narrow[0] if narrow and len(r.tags) == 1 and s.lang == "ru" else ph.term(r.tags[0], s.lang) if r.tags else ph.term(r.proteins[0], s.lang) if r.proteins else ""
        text = self.t(f"{what.capitalize() + ': нашёл' if what else 'Нашёл'} в {ph.join(names, 'ru')}.", f"{what.capitalize() + ':' if what else ''} {ph.join(names, 'kk')} мәзірінен таптым.")
        text, self.absent_note = self.absent_note + text, ""
        if len(names) == 1:
            text += self._closed_note(names[0], r)
        text += "".join(self._dish_warning(d) for d in cards if d.conflict)
        quick = []
        if ask_people:
            s.pending = "people"
            text += " " + self.t("Добавьте в корзину или скажите, на сколько человек собрать набор.", "Себетке қосыңыз немесе неше адамға жинау керегін айтыңыз.")
            quick = self._people_chips()
        return self.r(text, [self._dishes(cards)], quick)

    # ---------------------------------------------------------------- точный заказ перечислением
    def _is_order(self, it: Intent) -> bool:
        if it.acts & {"unsure", "more", "cheaper", "pricier", "menu"} or it.budget_bad or not it.lines:
            return False
        if len(it.lines) >= 2:
            return True
        line = it.lines[0]
        return line.explicit_qty and not it.people and bool(line.tags or line.phrase)

    def _explicit_order(self, it: Intent) -> Reply:
        """«Плов из Afsona и торт из NAN»: общая корзина, доставка каждого ресторана считается отдельно."""
        s = self.s
        lines: dict[str, int] = {}
        missing: list[str] = []
        others: list[str] = []
        inexact: list[str] = []
        blocked: dict[str, int] = {}
        too_many = False
        whole = self._whole_order(it)
        prefer: list[str] = [whole] if whole else list(it.restaurants[:1])
        for line in it.lines:
            if len(it.restaurants) == 1:
                line.restaurant = it.restaurants[0]
            d = self._resolve(line, prefer)
            if not d and self.blocked:                           # блюдо есть, но нарушает ограничения: не подставляем другое молча
                blocked |= {x.id: line.qty for x in self.blocked[:3]}
                continue
            if not d:
                missing.append((line.phrase or ph.term(line.tags[0], s.lang)) + (f" ({line.restaurant})" if line.restaurant else ""))
                continue
            if self._odd_words(line, d):
                inexact.append(f"«{line.phrase}»")
            qty = line.qty
            if not line.explicit_qty and s.people and it.people:
                qty = math.ceil(s.people / d.serves)
            if qty > MAX_QTY:
                too_many = True
            lines[d.id] = min(MAX_QTY, lines.get(d.id, 0) + qty)
            if line.tags and not others:                       # гость назвал род блюда: показываем, из чего ещё выбрать
                same = [x for x in self.c.by_restaurant[d.restaurant] if set(line.tags) & x.tags and x.id != d.id and x.kind == d.kind and self.rec.allowed(x, self._request())]
                others = [quoted(x) for x in sorted(same, key=lambda x: x.price) if x.kind in {"main", "dessert", "group"}][:3]
            if d.restaurant not in prefer:
                prefer.append(d.restaurant)
        if not lines and blocked:
            r = self._request()
            r.restaurants = list(it.restaurants)
            hits = [self.c.dishes[i] for i in blocked]
            r.tags = r.tags or sorted(set.intersection(*(set(d.tags) for d in hits)))[:1]
            return self._no_fit(r, hits)
        if not lines:
            cards = [d for d in self.rec.cards(self._request(), self.now, 3)] or [d for d in self.rec.cards(self._bare(), self.now, 8) if d.meal][:3]
            self._remember(cards)
            return self.r(self.t(f"Не нашёл в меню: {', '.join(missing)}. Вот что есть:", f"Мәзірден таппадым: {', '.join(missing)}. Міне, бар тағамдар:"), [self._dishes(cards)])
        rests = list(dict.fromkeys(self.c.dishes[i].restaurant for i in lines))
        s.draft = [{"restaurant": rests[0], "lines": lines, "total": self.p.total(lines)}]
        s.restaurants = rests[:1] if len(rests) == 1 else []
        self._remember([self.c.dishes[i] for i in lines])
        data = {k: v for k, v in s.pending_data.items() if k == "day"}
        lead, ask = "", self.t("Добавить в корзину?", "Себетке қосайын ба?")
        timed = False
        if it.time and it.time.kind == "day":
            data["day"] = it.time.day
        elif it.time and it.time.kind != "asap":
            method = s.checkout.method or "delivery"
            at = self._resolve_time(it.time, rests, method)
            ok, reason, nearest = self._check_time(at, method, rests)
            s.checkout.time = at.isoformat() if ok else None
            timed = ok
            if ok:
                lead = self.t(f"Время {ph.when(at, self.now, 'ru')} подходит. ", f"{ph.when(at, self.now, 'kk').capitalize()} болады. ")
            else:                                                # предупреждаем сразу; новое время запишем только после «да»
                lead = self._time_problem(at, method, reason, nearest, rests, it.time) + "\n\n"
                if nearest:
                    data["time_offer"] = {"at": nearest.isoformat(), "method": method}
                    when = ph.when(nearest, self.now, s.lang)
                    ask = self.t(f"Добавить в корзину {'и подготовить самовывоз' if method == 'pickup' else 'с доставкой'} {when}?", f"Себетке қосып, {'алып кетуді' if method == 'pickup' else 'жеткізуді'} {when} белгілейін бе?")
        text = self.t(f"Собрал: {self._names(lines)}. ", f"Жинадым: {self._names(lines)}. ") + self._sum(lines)
        if missing:
            text = self.t(f"Не нашёл в меню: {', '.join(missing)}. ", f"Мәзірден таппадым: {', '.join(missing)}. ") + text
        if len(rests) > 1:
            text += " " + self.t("Это разные рестораны, поэтому доставку каждого считаю отдельно.", "Бұлар әртүрлі мейрамхана, сондықтан әрқайсысының жеткізуі бөлек есептеледі.")
        text += "".join(self._dish_warning(self.c.dishes[i]) for i in lines) + self._mark_unsure(list(lines))
        if not (timed or data.get("time_offer")):
            for n in rests:
                text += self._closed_note(n, self._request())
        b = self._limit(lines)
        if b["over"]:
            text += " " + self._over_text(b)
            data["agree"] = b["spent"]
        if inexact:
            text = self.t(f"Точно такого в меню нет: {', '.join(inexact)}, взял самое близкое. ", f"Мәзірде дәл ондай жоқ: {', '.join(inexact)}, ең жақынын алдым. ") + text
        if blocked:
            text = " ".join(dict.fromkeys(self._why_not(self.c.dishes[i]) for i in blocked)) + " " + self.t("В заказ это не добавляю.", "Оны тапсырысқа қоспаймын.") + "\n\n" + text
        if too_many:
            s.add_note("Гость просит больше 50 порций одного блюда.")
            text += " " + self.t(f"Больше {MAX_QTY} порций одного блюда сам не оформляю: такой объём согласует оператор.", f"Бір тағамнан {MAX_QTY} порциядан артығын өзім рәсімдемеймін: мұндай көлемді оператор келіседі.")
        if others:
            text += " " + self.t(f"Из похожего там же есть {ph.join(others, 'ru')}.", f"Сол жерде ұқсастары да бар: {ph.join(others, 'kk')}.")
        s.pending, s.pending_data = "option", data
        quick = self.q(("Да, добавить", "Иә, қос"), ("Другое время", "Басқа уақыт") if data.get("time_offer") else ("Другой вариант", "Басқа нұсқа"))
        return self.r(lead + text + " " + ask, [self._sets(self._request())], quick)

    # ---------------------------------------------------------------- наборы
    def _propose(self, r: Request, lead: str = "", limit: int = 2) -> Reply:
        s = self.s
        options, service = self.rec.recommend(r, self.now, limit)
        if not options:
            return self._nothing(r)
        extra_note = ""
        if r.restaurants and service.get(options[0].restaurant) == "later" or r.cuisines and all(service[o.restaurant] == "later" for o in options):
            open_r = Request(**{**r.__dict__, "restaurants": [], "cuisines": []})
            alt, svc2 = self.rec.recommend(open_r, self.now, 1)
            if alt and svc2[alt[0].restaurant] != "later" and alt[0].restaurant not in {o.restaurant for o in options}:
                options = options[:1] + alt
                service.update(svc2)
                extra_note = " " + self.t(f"Если нужно раньше, {alt[0].restaurant} принимает заказы сейчас.", f"Ертерек керек болса, {alt[0].restaurant} қазір тапсырыс қабылдайды.")
        veg_note = ""
        if s.veg_guests:
            fits = [self.rec.ensure_vegetarian(x, r, s.veg_guests) for x in options]
            veg_note = " " + (self.t(f"Для {f'{s.veg_guests} гостей' if s.veg_guests > 1 else 'гостя'} без мяса порции учёл: мясо в их описании не упомянуто, бульоны и соусы подтвердит оператор.",
                                     f"Ет жемейтін {s.veg_guests} қонаққа порция қостым: сипаттамасында ет аталмаған, сорпа мен тұздықты оператор растайды.") if fits[0] else
                              self.t("Для гостей без мяса в этом наборе порций не хватает, добавьте их отдельно.", "Ет жемейтін қонақтарға бұл жинақта порция жетпейді, бөлек қосыңыз."))
            s.add_note(f"Гостей без мяса: {s.veg_guests}.")
        s.draft = [{"restaurant": o.restaurant, "lines": o.lines, "total": o.total} for o in options]
        for o in options:
            self._remember([self.c.dishes[i] for i in o.lines])
            s.shown_sets = [*s.shown_sets, o.key][-30:]
        s.pending = "option"
        s.pending_data = {k: v for k, v in s.pending_data.items() if k == "day"}
        o = options[0]
        n = o.restaurant
        cuis = ph.cuisine(self.c.restaurants[n].cuisine, s.lang)
        why = self._why(o, r)
        text = self.t(f"Советую {n}: {cuis}. {why}", f"{n} ұсынамын: {cuis}. {why}")
        text += (f" {self._line_text(o.lines)}. " if len(o.lines) <= 3 else self.t(f" набор из {len(o.lines)} позиций. ", f" {len(o.lines)} атаудан тұратын жинақ. ")) + self._sum(o.lines)
        text += self._kids_text(o, r)
        if len(options) > 1:
            o2 = options[1]
            text += " " + (self.t(f"Второй вариант из {o2.restaurant} на {money(o2.total)}.", f"Екінші нұсқа {o2.restaurant} мәзірінен, {money(o2.total)}.")
                           if o2.restaurant != n else self.t(f"Второй вариант там же на {money(o2.total)}.", f"Екінші нұсқа да сол жерден, {money(o2.total)}."))
        b = self._limit(o.lines)
        if b["over"]:
            text += " " + self._over_text(b)
        elif b["basis"] == "food" and not s.food_only and b["limit"] and (b["with_delivery"] or 0) > max(b["limit"], s.agreed):
            text += " " + self.t(f"Это без учёта доставки: с курьером по городу выйдет от {money(b['with_delivery'])}, минимум на {money(b['with_delivery'] - b['limit'])} выше лимита.",
                                 f"Бұл жеткізусіз сома: қала ішінде курьермен {money(b['with_delivery'])} бастап, лимиттен кемінде {money(b['with_delivery'] - b['limit'])} артық.")
        preorder = service.get(n) == "later"
        text += veg_note + self._closed_note(n, r) + extra_note
        if preorder and len(options) > 1 and options[1].restaurant != n and service.get(options[1].restaurant) == "later":
            e2 = self.av.earliest(options[1].restaurant, r.method or "delivery", self.now)
            if e2 != self.av.earliest(n, r.method or "delivery", self.now):
                text += " " + self.t(f"Из {options[1].restaurant}: {ph.when(e2, self.now, 'ru')}.", f"{options[1].restaurant}: {ph.when(e2, self.now, 'kk')}.")
        if r.cuisines and not r.restaurants:                     # профильный ресторан закрыт: говорим об этом прямо
            main = CUISINES[r.cuisines[0]]["rest"][0]
            if service.get(main) != "now" and main not in {x.restaurant for x in options}:
                e = self.av.earliest(main, r.method or "delivery", self.now)
                text += " " + self.t(f"Профильный ресторан {main} сейчас недоступен, оттуда можно {ph.when(e, self.now, 'ru')}.", f"Негізгі {main} мейрамханасы қазір қолжетімсіз, ол жерден {ph.when(e, self.now, 'kk')} болады.")
        if o.serves < r.people:
            text += " " + self.t(f"Набор рассчитан примерно на {o.serves} человек, можно добавить ещё порцию.", f"Жинақ шамамен {o.serves} адамға есептелген, тағы порция қосуға болады.")
        text += "".join(self._dish_warning(self.c.dishes[i]) for i in o.lines)
        if r.people > 30:
            text += " " + self.t("Для такой большой компании время и объём обязательно подтвердит оператор.", "Мұндай үлкен топ үшін уақыт пен көлемді оператор міндетті түрде растайды.")
            s.add_note(f"Большая компания: {r.people} человек, подтвердить сроки кухни.")
        text += " " + (self.t("Оформляем предзаказ?", "Алдын ала тапсырыс рәсімдейміз бе?") if preorder else self.t("Оформляем?", "Рәсімдейміз бе?"))
        return self.r((lead + " " if lead else "") + text, [self._sets(r)], self._option_chips())

    def _why(self, o: Option, r: Request) -> str:
        """Одна фраза, почему этот вариант."""
        s = self.s
        head = ph.people(r.people, s.lang)
        if r.tags and set(r.tags) & set().union(*(self.c.dishes[i].tags for i in o.lines)):
            names = ph.join([ph.term(t, s.lang) for t in r.tags[:2]], s.lang)
            return self.t(f"Там есть {names}. Вариант {head}:", f"Онда {names} бар. {head} нұсқа:")
        if r.budget:
            each = o.total // r.people
            return self.t(f"Вариант {head} в рамках бюджета{', около ' + money(each) + ' на человека' if r.people > 2 else ''}:",
                          f"{head} бюджетке сай нұсқа{', адамға шамамен ' + money(each) if r.people > 2 else ''}:")
        if r.people == 1:
            return self.t("Вариант для вас:", "Сізге арналған нұсқа:")
        return self.t(f"Вариант {head}:", f"{head} нұсқа:")

    def _cheaper(self, r: Request) -> Reply:
        s = self.s
        last = min(self._cost(d["lines"]) for d in s.draft)
        r.price_cap, r.price_goal = last - 1, int(last * 0.78)
        names = self._scope(r)
        cheap = self.rec.cheapest(r, names)
        if cheap and self._cost(cheap.lines) < last:
            reply = self._propose(r, self.t("Нашёл дешевле.", "Арзанырағын таптым."))
            if r.budget is None or r.budget > last:
                s.budget = None if s.no_budget else s.budget
            return reply
        wide = Request(**{**r.__dict__, "restaurants": [], "cuisines": []})
        cheap = self.rec.cheapest(wide, self._open_names())
        if (r.restaurants or r.cuisines) and cheap and self._cost(cheap.lines) < last:
            s.restaurants, s.cuisines = [], []
            return self._propose(wide, self.t("Там дешевле уже нет, но есть вариант в другом ресторане.", "Ол жерде арзаны жоқ, бірақ басқа мейрамханада нұсқа бар."))
        return self.r(self.t(f"Дешевле {money(last)} под эти условия уже нет: меньше получится только не полноценный обед.",
                             f"Осы шарттармен {money(last)} арзаны жоқ: одан төмені толыққанды ас болмайды."), [self._sets(r)], self._option_chips())

    def _too_little(self, r: Request, cheap: Option, names: list[str]) -> Reply:
        """Бюджета не хватает: честно говорим, на что хватит, и даём реальный минимум."""
        s = self.s
        if r.restaurants or r.cuisines or r.tags or r.proteins:
            wide = Request(**{**r.__dict__, "restaurants": [], "cuisines": [], "tags": [], "proteins": [], "ingredients": [], "mood": None})
            other = self.rec.cheapest(wide, self._open_names())
            if other and self._cost(other.lines) <= r.budget:
                reply = self._propose(wide)
                where = r.restaurants[0] if r.restaurants else ph.term(r.tags[0], s.lang) if r.tags else ph.term((r.cuisines or r.proteins)[0], s.lang)
                need = self._cost(cheap.lines)
                full = s.checkout.method == "delivery" and not s.food_only
                head = self.t(f"По запросу «{where}» {ph.people(r.people, 'ru')} нужно минимум {money(need)}{' с доставкой' if full else ''}, это на {money(need - r.budget)} выше {money(r.budget)}.",
                              f"«{where}» бойынша {ph.people(r.people, 'kk')} {'жеткізумен ' if full else ''}кемінде {money(need)} керек, бұл {money(r.budget)} сомадан {money(need - r.budget)} артық.")
                part = self.c.dishes[next(iter(cheap.lines))]
                k = self._affordable(part, r.budget)
                if r.tags and k:
                    head += " " + self.t(f"На эту сумму выйдет {k} × {quoted(part)} из {part.restaurant} по {money(part.price)}.", f"Бұл сомаға {part.restaurant} мәзірінен {k} × {quoted(part)} шығады, {money(part.price)}-ден.")
                reply["text"] = head + " " + self.t("Полный обед в бюджет другой. ", "Бюджетке сыятын толық ас басқа. ") + reply["text"]
                return reply
        pool = self._open_names()
        open_cheap = self.rec.cheapest(r, [n for n in names if n in pool]) or cheap
        if r.kids:                                               # минимум складывается из взрослых и детских порций
            need = self._cost(open_cheap.lines)
            full = s.checkout.method == "delivery" and not s.food_only
            plain = Request(**{**r.__dict__, "kids": 0})
            other = self.rec.cheapest(plain, [n for n in names if n in pool])
            if other and self._cost(other.lines) <= r.budget:
                return self._propose(plain, self.t(f"С детскими порциями {ph.people(r.people, 'ru')} нужно минимум {money(need)}{' с доставкой' if full else ''}, это на {money(need - r.budget)} выше {money(r.budget)}. С обычными порциями в лимит укладываемся.",
                                                   f"Балалар порциясымен {ph.people(r.people, 'kk')} {'жеткізумен ' if full else ''}кемінде {money(need)} керек, бұл {money(r.budget)} сомадан {money(need - r.budget)} артық. Кәдімгі порциялармен лимитке сыямыз."))
            s.draft = [{"restaurant": open_cheap.restaurant, "lines": dict(open_cheap.lines), "total": open_cheap.total}]
            self._remember([self.c.dishes[i] for i in open_cheap.lines])
            s.pending, s.pending_data = "over_minimum", {"agree": need}
            text = self.t(f"На {money(r.budget)}{' с доставкой' if full else ''} накормить {self._acc(r.people)} не получится. Самый недорогой набор есть в {open_cheap.restaurant}: {self._names(open_cheap.lines)}. {self._sum(open_cheap.lines)}",
                          f"{'Жеткізумен бірге ' if full else ''}{money(r.budget)} {ph.people(r.people, 'kk')} жетпейді. Ең арзан жинақ {open_cheap.restaurant} мәзірінде: {self._names(open_cheap.lines)}. {self._sum(open_cheap.lines)}")
            text += self._kids_text(open_cheap, r) + " " + self.t(f"Это минимум на {money(need - r.budget)} выше лимита. Оформляем?", f"Бұл лимиттен кемінде {money(need - r.budget)} артық. Рәсімдейміз бе?")
            r.budget = None
            return self.r(text, [self._sets(r)], self.q(("Да, подходит", "Иә, жарайды"), ("Другой бюджет", "Басқа бюджет")))
        d = self.c.dishes[next(iter(open_cheap.lines))]
        qty = open_cheap.lines[d.id]
        feeds = self._affordable(d, r.budget) * d.serves
        need = self._cost(open_cheap.lines)
        if feeds:
            buys = self.t(f"На {money(r.budget)} хватит только {ph.people(feeds, 'ru')}: {quoted(d)} за {money(d.price)}.", f"{money(r.budget)} тек {ph.people(feeds, 'kk')} жетеді: {quoted(d)}, {money(d.price)}.")
        else:
            small = sorted((x for n in pool for x in self.c.by_restaurant[n] if self._cost({x.id: 1}) <= r.budget and x.kind in {"bread", "side", "drink", "dessert"} and self.rec.allowed(x, r)),
                           key=lambda x: -x.price)[:1]
            buys = self.t(f"На эту сумму есть только мелочи, например {quoted(small[0])} за {money(small[0].price)}, но это не обед.",
                          f"Бұл сомаға тек ұсақ-түйек бар, мысалы {quoted(small[0])}, {money(small[0].price)}, бірақ бұл ас емес.") if small else \
                self.t("На эту сумму в меню нет ничего.", "Бұл сомаға мәзірде ештеңе жоқ.")
        s.draft = [{"restaurant": open_cheap.restaurant, "lines": dict(open_cheap.lines), "total": open_cheap.total}]
        self._remember([d])
        s.pending, s.pending_data = "over_minimum", {"agree": need}
        full = s.checkout.method == "delivery" and not s.food_only
        text = self.t(f"На {money(r.budget)}{' с доставкой' if full else ''} накормить {self._acc(r.people)} не получится. {buys} Самый недорогой вариант: {quoted(d)} × {qty} в {d.restaurant} по {money(d.price)}. {self._sum(open_cheap.lines)} "
                      f"Это минимум на {money(need - r.budget)} выше лимита. Оформляем?",
                      f"{'Жеткізумен бірге ' if full else ''}{money(r.budget)} {ph.people(r.people, 'kk')} жетпейді. {buys} Ең арзан нұсқа: {d.restaurant} мәзіріндегі {quoted(d)} × {qty}, {money(d.price)}-ден. {self._sum(open_cheap.lines)} "
                      f"Бұл лимиттен кемінде {money(need - r.budget)} артық. Рәсімдейміз бе?")
        r.budget = None
        return self.r(text + self._closed_note(d.restaurant, r), [self._sets(r)], self.q(("Да, беру", "Иә, аламын"), ("Изменить бюджет", "Бюджетті өзгерту")))

    def _affordable(self, d: Dish, budget: int) -> int:
        """Сколько порций помещается в лимит вместе с доставкой."""
        return max((k for k in range(1, 51) if self._cost({d.id: k}) <= budget), default=0)

    @staticmethod
    def _acc(n: int) -> str:
        return {1: "одного", 2: "двоих", 3: "троих", 4: "четверых", 5: "пятерых", 6: "шестерых"}.get(n, f"{n} человек")

    def _cheap_text(self, o: Option) -> str:
        d = self.c.dishes[next(iter(o.lines))]
        return self.t(f"Самый недорогой обед: {quoted(d)} в {d.restaurant} за {money(d.price)}.", f"Ең арзан ас: {d.restaurant} мәзіріндегі {quoted(d)}, {money(d.price)}.")

    def _nothing(self, r: Request) -> Reply:
        """Под все условия сразу ничего нет: снимаем по одному и говорим, что именно мешает."""
        s = self.s
        for field_name, ru, kk in (("mood", "настроение", "көңіл күй"), ("cuisines", "кухню", "асхананы"), ("restaurants", "ресторан", "мейрамхананы"), ("ingredients", "ингредиент", "ингредиентті"), ("proteins", "вид мяса", "ет түрін"), ("tags", "блюдо", "тағамды")):
            if getattr(r, field_name):
                setattr(r, field_name, None if field_name == "mood" else [])
                setattr(s, field_name, None if field_name == "mood" else [])
                opts, _ = self.rec.recommend(r, self.now)
                if opts:
                    return self._propose(r, self.t(f"Под все условия сразу ничего нет, поэтому сменил {ru}.", f"Барлық шартқа бірден сай келетіні жоқ, сондықтан {kk} ауыстырдым."))
        return self.r(self.t("С такими ограничениями подходящего набора в базе нет. Какое условие можно смягчить?", "Мұндай шектеулермен базада лайықты жинақ жоқ. Қай шартты жеңілдетуге болады?"),
                      quick=self.q(("Без ограничений по бюджету", "Бюджет шектеусіз"), ("Можно острое", "Ащы бола берсін")))

    def _focus_set(self) -> Reply:
        """Набор из одного конкретного блюда, на которое гость согласился."""
        s = self.s
        d = self.c.dishes[s.focus]
        s.focus = None
        lines = {d.id: math.ceil((s.people or 1) / d.serves)}
        if self._bad(lines):
            return self._refuse(lines)
        total = self.p.total(lines)
        s.draft, s.pending = [{"restaurant": d.restaurant, "lines": lines, "total": total}], "option"
        text = f"{quoted(d)} × {lines[d.id]}, {d.restaurant}. " + self._sum(lines)
        b = self._limit(lines)
        s.pending_data = {"agree": b["spent"]} if b["over"] else {}
        if b["over"]:
            text += " " + self._over_text(b)
        text += self._mark_unsure([d.id]) + self._closed_note(d.restaurant, self._request()) + self._dish_warning(d) + " " + self.t("Оформляем?", "Рәсімдейміз бе?")
        return self.r(text, [self._sets(self._request())], self._option_chips())

    # =================================================================== единая проверка ограничений
    # Любой путь в корзину (текст, кнопка, набор из старого сообщения, допродажа, замена) проходит через _bad / _refuse.
    def _limit_state(self) -> tuple:
        s = self.s
        return tuple(s.allergies), tuple(s.exclude), tuple(d for d in s.diets if d != "kids"), s.spice == "none"

    def _limit_name(self, key: str) -> str:
        own = {"meat": ("мясо", "ет"), "vegan": ("продукты животного происхождения", "жануар өнімдері"), "spicy": ("острое", "ащы")}
        return own[key][1 if self.s.lang == "kk" else 0] if key in own else self._term_name(key)

    def _limit_phrase(self) -> str:
        """Все действующие ограничения одной фразой: «без молочного и мяса»."""
        s = self.s
        keys = list(dict.fromkeys(s.allergies + s.exclude))
        diet = {"vegetarian", "vegan"} & set(s.diets)
        ru = [ph.without(k) or self._term_name(k) for k in keys if not (diet and k in PROTEINS)] + (["мяса"] if diet else []) + (["острого"] if s.spice == "none" else [])
        kk = [self._term_name(k) for k in keys if not (diet and k in PROTEINS)] + (["ет"] if diet else []) + (["ащы"] if s.spice == "none" else [])
        return self.t(f"без {ph.join(ru, 'ru')}", f"{ph.join(kk, 'kk')} қосылмаған")

    def _bad(self, lines) -> dict[str, list[str]]:
        r = self._bare()
        return {i: v for i in lines if (v := self.rec.violations(self.c.dishes[i], r))}

    def _why_not(self, d: Dish) -> str:
        keys = self.rec.violations(d, self._bare())
        names = [self._limit_name(k) for k in keys]
        if keys == ["spicy"]:
            return self.t(f"{quoted(d)} не подходит: в меню отмечено как острое.", f"{quoted(d)} жарамайды: мәзірде ащы деп белгіленген.")
        if not names:
            return self.t(f"Состав {quoted(d)} в базе не расписан, проверить его не могу.", f"{quoted(d)} құрамы базада жазылмаған, тексере алмаймын.")
        return self.t(f"{quoted(d)} не подходит: по данным меню там есть {ph.join(names, 'ru')}.", f"{quoted(d)} жарамайды: мәзір бойынша онда {ph.join(names, 'kk')} бар.")

    def _limit_warning(self, d: Dish) -> str:
        return " " + self._why_not(d) if self.rec.violations(d, self._bare()) else ""

    def _mark_unsure(self, ids) -> str:
        """Нарушения не видно, но и подтвердить нечем: предупреждаем гостя и оставляем вопрос оператору."""
        r = self._bare()
        found = [self.c.dishes[i] for i in ids if self.rec.unsure(self.c.dishes[i], r) and not self.rec.violations(self.c.dishes[i], r)]
        for d in found:
            self.s.add_note(f"Проверить состав: {d.name} ({d.restaurant}). Гость просит {', '.join(ph.without(k) or ph.term(k, 'ru') for k in r.allergies + r.exclude) or 'мяса'} исключить.")
        if not found:
            return ""
        names = ph.join([quoted(d) for d in found], self.s.lang)
        return " " + self.t(f"Полного состава {names} в базе нет, подтвердить ваше ограничение не могу: до готовки это проверит оператор.",
                            f"{names} толық құрамы базада жоқ, шектеуіңізге сай екенін растай алмаймын: дайындау алдында оператор тексереді.")

    def _refuse(self, lines: dict[str, int], lead: str = "") -> Reply:
        """Гость сам выбрал блюдо, которое нарушает его ограничения: не добавляем, объясняем, предлагаем выход."""
        s = self.s
        bad = self._bad(lines)
        s.pending, s.pending_data = "conflict", {"add": dict(lines), "keys": sorted({k for v in bad.values() for k in v})}
        text = " ".join(dict.fromkeys(self._why_not(self.c.dishes[i]) for i in bad))
        text += " " + self.t("Не добавляю." if len(lines) == 1 else "Набор не добавляю.", "Қоспаймын." if len(lines) == 1 else "Жинақты қоспаймын.")
        text += (" " + lead if lead else "") + " " + self.t("Показать похожее без этого?", "Мұнысыз ұқсасын көрсетейін бе?")
        return self.r(text, quick=self.q(("Да, покажи", "Иә, көрсет"), ("Сними ограничение", "Шектеуді алып таста")))

    def _cart_conflict(self, bad: dict[str, list[str]]) -> Reply:
        """В корзине есть то, что гостю нельзя. Сами не удаляем и не оформляем, пока он не решит."""
        s = self.s
        s.pending, s.pending_data = "conflict", {"cart": list(bad), "keys": sorted({k for v in bad.values() for k in v})}
        reasons = " ".join(self._why_not(self.c.dishes[i]) for i in bad)
        text = self.t(f"В корзине: {self._names({i: s.cart[i] for i in bad})}. {reasons} Оформить заказ с {'этой позицией' if len(bad) == 1 else 'этими позициями'} не могу. Убрать?",
                      f"Себетте: {self._names({i: s.cart[i] for i in bad})}. {reasons} Тапсырысты бұлай рәсімдей алмаймын. Алып тастайын ба?")
        return self.r(text, [self._summary()], self.q(("Убрать", "Алып таста"), ("Заменить", "Ауыстыр"), ("Сними ограничение", "Шектеуді алып таста")))

    def _recheck(self, it: Intent) -> tuple[str, Reply | None]:
        """Новое ограничение: сверяем с ним корзину и уже предложенный набор."""
        s = self.s
        bad = {i: v for o in s.draft for i, v in self._bad(o["lines"]).items() if set(v) - {"spicy"}}
        dropped = ""
        if bad:                                                  # «да» или «подешевле» после этого не должны вернуть старый набор
            s.draft = []
            if s.pending in {"option", "over_minimum", "over_budget", "pick"}:
                s.pending, s.pending_data = None, {}
            if not it.topic and not s.cart:
                names = ph.join([quoted(self.c.dishes[i]) for i in list(bad)[:3]], s.lang)
                dropped = self.t(f"Прежний вариант снимаю: {names} не подходит.", f"Алдыңғы нұсқаны алып тастаймын: {names} жарамайды.")
        if s.cart and not it.acts & {"remove", "replace"}:
            if bad := self._bad(s.cart):
                return "", self._cart_conflict(bad)
            note = self._mark_unsure(list(s.cart))
            if not (it.topic or it.people or it.budget or it.lines or it.time or it.method or it.payment or s.checkout.active):
                return "", self.r(self.t("В описаниях блюд из корзины этого нет.", "Себеттегі тағамдардың сипаттамасында бұл аталмаған.") + note, [self._summary()],
                                  self.q(("Оформить заказ", "Тапсырысты рәсімдеу"), ("Очистить корзину", "Себетті тазалау")))
            return note.strip(), None
        return dropped, None

    def _lift(self, it: Intent) -> tuple[str, Reply | None]:
        """Ограничение снимает только сам гость и только явной фразой."""
        s = self.s
        data = s.pending_data if s.pending == "conflict" else {}
        keys = it.lift or data.get("keys") or ([*s.allergies] if re.search(r"аллерги", it.raw.lower()) and s.allergies else [*s.allergies, *s.exclude, *(["meat"] if {"vegetarian", "vegan"} & set(s.diets) else []),
                                                                                                                  *(["spicy"] if s.spice == "none" else [])])
        keys = [k for k in keys if k in s.allergies or k in s.exclude or k in {"meat", "vegan", "spicy"}]
        if not keys:
            return "", None if it.topic or it.constraint else self.r(self.t("Действующих ограничений нет. Что подобрать?", "Қолданыстағы шектеу жоқ. Не таңдайын?"), quick=self._start_chips())
        names = ph.join([self._limit_name(k) for k in keys], s.lang)
        s.allergies, s.exclude = [k for k in s.allergies if k not in keys], [k for k in s.exclude if k not in keys]
        if {"meat", "vegan"} & set(keys):
            s.diets = [d for d in s.diets if d not in {"vegetarian", "vegan"}]
        if "spicy" in keys:
            s.spice = "any"
        s.notes = [n for n in s.notes if not n.startswith(("Аллергия:", "Исключить:", "Проверить состав:", "Без мяса:"))]
        if s.allergies:
            s.add_note(f"Аллергия: {', '.join(ph.term(a, 'ru') for a in s.allergies)}. Проверить полный состав.")
        if s.exclude:
            s.add_note(f"Исключить: {', '.join(ph.term(a, 'ru') for a in s.exclude)}. Подтвердить состав.")
        lang, s.lang = s.lang, "ru"
        s.add_note(f"Гость снял ограничение: {ph.join([self._limit_name(k) for k in keys], 'ru')}.")
        s.lang = lang
        text = self.t(f"Ограничение снял по вашей просьбе: {names}.", f"Өтінішіңізбен шектеуді алып тастадым: {names}.")
        if data:
            s.pending, s.pending_data = None, {}
            if data.get("add"):
                if self._bad(data["add"]):
                    reply = self._refuse(data["add"])
                    reply["text"] = text + " " + reply["text"]
                    return "", reply
                for i, n in data["add"].items():
                    s.cart[i] = min(MAX_QTY, s.cart.get(i, 0) + n)
                return "", self._after_edit(text + " " + self.t(f"Добавил: {self._names(data['add'])}.", f"Қостым: {self._names(data['add'])}."), s.cart)
            return "", self._after_edit(text, s.cart)
        if it.topic or it.constraint or it.lines:
            return text, None
        return "", self.r(text + " " + self.t("Что подобрать?", "Не таңдайын?"), quick=self._start_chips()) if not s.cart else self._after_edit(text, s.cart)

    def _conflict_answer(self, it: Intent) -> Reply | None:
        s, a = self.s, it.acts
        if s.pending != "conflict":
            return None
        data = s.pending_data
        ids = [i for i in data.get("cart", []) if i in s.cart]
        if ids:
            if "replace" in a and not it.lines:
                return self._swap(ids)
            confirms = re.search(r"подтвержд|растаймын|оформ|расимде|верно|правильно|дурыс", it.text)      # «подтверждаю» относится к заказу, а не к «убрать?»
            if "yes" in a and not confirms or "remove" in a and not it.lines:
                names = self._names({i: s.cart[i] for i in ids})
                for i in ids:
                    s.cart.pop(i)
                s.pending, s.pending_data = None, {}
                return self._after_edit(self.t(f"Убрал: {names}.", f"Алып тастадым: {names}."), s.cart)
            if "no" in a or re.search(r"\bостав\w*|\bкалсын\b", it.text):
                if data["keys"] == ["spicy"]:                    # острота — вкус, а не безопасность
                    s.spice, s.pending, s.pending_data = "any", None, {}
                    return self._after_edit(self.t("Хорошо, острое оставляю.", "Жақсы, ащысын қалдырамын."), s.cart)
                reply = self._cart_conflict(self._bad(s.cart))
                reply["text"] = self.t("Если ограничения больше нет, напишите «Сними ограничение». ", "Шектеу енді жоқ болса, «Шектеуді алып таста» деп жазыңыз. ") + reply["text"]
                return reply
            return None
        if data.get("add"):
            if a & {"yes", "yes_plus", "more"} and not it.topic or re.search(r"похож|уксас", it.text):
                hits = [self.c.dishes[i] for i in data["add"] if self.rec.violations(self.c.dishes[i], self._bare())] or [self.c.dishes[i] for i in data["add"]]
                r = self._bare(tags=sorted(hits[0].tags), restaurants=[hits[0].restaurant])
                s.pending, s.pending_data = None, {}
                for q in (r, self._bare(tags=r.tags), self._bare(restaurants=r.restaurants), self._bare()):
                    cards = [d for d in self.rec.cards(q, self.now, 12) if d.id not in data["add"] and (q.tags or d.meal)][:4]
                    if cards:
                        break
                self._remember(cards)
                if not cards:
                    return self.r(self.t(f"Подходящего {self._limit_phrase()} в меню не нашёл.", f"Мәзірден лайықтысын таппадым: {self._limit_phrase()}."), quick=self._start_chips())
                return self._pick(self.t(f"Вот что есть {self._limit_phrase()}, судя по описанию.", f"Сипаттамасы бойынша мыналар жарайды ({self._limit_phrase()}).") + " " + self._operator_note(), cards)
            if "no" in a:
                s.pending, s.pending_data = None, {}
                return self.r(self.t("Хорошо, не добавляю.", "Жақсы, қоспаймын.") + (" " + self._cart_text() if s.cart else " " + self.t("Что подобрать?", "Не таңдайын?")),
                              [self._summary()] if s.cart else [], self.q(("Оформить заказ", "Тапсырысты рәсімдеу")) if s.cart else self._start_chips())
        return None

    def _operator_note(self) -> str:
        return self.t("Полного состава в базе нет, перед готовкой оператор уточнит.", "Базада толық құрам жоқ, дайындау алдында оператор нақтылайды.")

    def _swap(self, ids: list[str]) -> Reply:
        """Замена конфликтующих позиций в том же ресторане, с теми же ограничениями и лимитом."""
        s, r, said = self.s, self._bare(), []
        for i in ids:
            old = self.c.dishes[i]
            pool = [d for d in self.c.by_restaurant[old.restaurant] if self.rec.allowed(d, r) and d.id not in s.cart and (d.kind == old.kind or old.tags & d.tags)
                    and not WATER.search(d.name)]
            if pool:
                new = min(pool, key=lambda d: (not old.tags & d.tags, d.kind != old.kind, abs(d.price - old.price), d.id))
                s.cart = {new.id if k == i else k: q for k, q in s.cart.items()}
                said.append(self.t(f"{quoted(old)} на {quoted(new)}, {money(new.price)}", f"{quoted(old)} орнына {quoted(new)}, {money(new.price)}"))
        s.pending, s.pending_data = None, {}
        if not said:
            reply = self._cart_conflict(self._bad(s.cart))
            reply["text"] = self.t(f"Замены {self._limit_phrase()} в этом ресторане не нашёл. ", "Бұл мейрамханадан лайықты ауыстыру таппадым. ") + reply["text"]
            return reply
        return self._after_edit(self.t(f"Заменил {'; '.join(said)}.", f"Ауыстырдым: {'; '.join(said)}.") + " " + self._operator_note(), s.cart)

    def _no_fit(self, r: Request, hits: list[Dish]) -> Reply:
        """Названное блюдо в меню есть, но ограничениям не отвечает. Объясняем и спрашиваем, прежде чем искать шире."""
        s = self.s
        n = r.restaurants[0] if len(r.restaurants) == 1 else None
        known = [d for d in hits if self.rec.violations(d, r)] or hits
        known = [d for d in known if d.kind not in {"combo", "group"}] or known
        known.sort(key=lambda d: (d.kind in {"combo", "group"}, d.price))
        names = list(dict.fromkeys(quoted(d) for d in known))
        reasons = ph.join(list(dict.fromkeys(self._limit_name(k) for d in known for k in self.rec.violations(d, r))), s.lang)
        shown = ph.join(names[:3], s.lang)
        many = len(names) > 1
        spicy = all(self.rec.violations(d, r) == ["spicy"] for d in known)
        head = self.t(f"{'В ' + n + ' есть ' if n else ''}{shown}" + (f"{', но' if n else ':'} по данным меню {'в них' if many else 'там'} {reasons}, поэтому не предлагаю." if reasons else f"{', но' if n else ':'} состав не расписан, проверить его не могу."),
                      f"{n + ' мәзірінде ' if n else ''}{shown}{' бар, бірақ' if n else ':'} " + (f"мәзір бойынша {'оларда' if many else 'онда'} {reasons} бар, сондықтан ұсынбаймын." if reasons else "құрамы жазылмаған, тексере алмаймын."))
        same = self._bare(tags=list(r.tags), restaurants=list(r.restaurants), people=r.people) if r.tags else None
        if spicy:
            head = self.t(f"{'В ' + n + ' есть ' if n else ''}{shown}{', но' if n else ':'} в меню отмечено как острое, поэтому не предлагаю.", f"{n + ' мәзірінде ' if n else ''}{shown}{' бар, бірақ' if n else ':'} мәзірде ащы деп белгіленген, сондықтан ұсынбаймын.")
        cards = [d for d in self.rec.cards(same, self.now, 40) if d.kind not in {"combo", "group"}] if same else []
        cards = ([d for d in cards if not WATER.search(d.name)] or cards)[:4]
        s.draft = []
        what = ph.term(r.tags[0], s.lang) if r.tags else self.t("такое блюдо", "мұндай тағам")
        gen = ph.genitive(r.tags[0]) if r.tags else "такого блюда"
        if cards:                                                # другое блюдо того же рода подходит: выбирает гость
            self._remember(cards)
            return self._pick(head + " " + self.t(f"Вот {what} {self._limit_phrase()}, судя по описанию.", f"Сипаттамасы бойынша жарайтындары ({what}, {self._limit_phrase()}).") + " " + self._operator_note(), cards,
                              max((x.qty for x in self.it.lines), default=1))
        group = self._bare(tags=list(r.tags)) if r.tags else None
        elsewhere = [d for d in self.rec.cards(group, self.now, 12) if d.kind not in {"combo", "group"}] if n and group else []
        s.pending, s.pending_data = "widen", {"tags": list(r.tags) if elsewhere else [], "restaurant": n}
        if elsewhere:
            ask = self.t(f"В {n} подходящего варианта нет. Поискать {what} {self._limit_phrase()} в других ресторанах?", f"{n} мәзірінде лайықтысы жоқ. Басқа мейрамханалардан іздейін бе, шектеуді сақтаймын?")
        elif n:
            ask = self.t(f"{gen[:1].upper() + gen[1:]} {self._limit_phrase()} нет ни в {n}, ни в других ресторанах MK Family. Расширить поиск и подобрать другое блюдо? Ограничения сохраню.",
                         f"Шектеуіңізге сай {what} {n} мәзірінде де, MK Family-дің басқа мейрамханаларында да жоқ. Іздеуді кеңейтіп, басқа тағам таңдайын ба? Шектеуді сақтаймын.")
        else:
            ask = self.t(f"{gen[:1].upper() + gen[1:]} {self._limit_phrase()} в ресторанах MK Family нет. Подобрать другое блюдо? Ограничения сохраню.",
                         f"MK Family мейрамханаларында шектеуіңізге сай {what} жоқ. Басқа тағам таңдайын ба? Шектеуді сақтаймын.")
        return self.r(head + " " + ask, quick=self.q(("Да, поищи", "Иә, ізде"), ("Нет, спасибо", "Жоқ, рахмет")))

    def _pick(self, text: str, cards: list[Dish], qty: int = 1) -> Reply:
        """Несколько подходящих блюд: гость выбирает сам, «да» ничего не решает за него."""
        s = self.s
        s.pending, s.pending_data = "pick", {"ids": [d.id for d in cards], "qty": qty}
        return self.r(text + " " + self.t("Что из этого взять?", "Қайсысын аласыз?"), [self._dishes(cards)], self._pick_chips(cards, qty))

    def _pick_chips(self, cards: list[Dish], qty: int) -> list[dict]:
        return [{"label": f"{qty} × {d.name}", "send": self.t(f"{qty} {d.name} из {d.restaurant}", f"Маған {d.restaurant} мейрамханасынан {qty} {d.name} беріңіз")} for d in cards[:3]]

    def _pick_answer(self, it: Intent) -> Reply | None:
        s, a = self.s, it.acts
        if s.pending != "pick":
            return None
        data = s.pending_data
        cards = [self.c.dishes[i] for i in data["ids"]]
        s.pending, s.pending_data = None, {}
        if it.option and it.option <= len(cards) or a & {"yes", "take"} and len(cards) == 1 and not it.lines:
            d = cards[(it.option or 1) - 1]
            s.draft, s.pending = [{"restaurant": d.restaurant, "lines": {d.id: data["qty"]}, "total": d.price * data["qty"]}], "option"
            return self.adopt(0, it)
        if a & {"yes", "yes_plus"} and not (it.topic or it.constraint or it.lines):
            return self._pick(self.t("Уточните, пожалуйста.", "Нақтылап жіберіңізші."), cards, data["qty"])
        if "no" in a:
            return self.r(self.t("Хорошо. Что подобрать вместо этого?", "Жақсы. Оның орнына не таңдайын?"), quick=self._start_chips())
        return None

    def _widen_answer(self, it: Intent) -> Reply | None:
        """Гость разрешил искать шире. Меняем блюдо и ресторан, но не ограничения и не бюджет."""
        s, a = self.s, it.acts
        if s.pending != "widen":
            return None
        data, s.pending = s.pending_data, None
        s.pending_data = {}
        agree = a & {"yes", "yes_plus", "more"} or re.search(r"\bищи\b|поищ|расшир|искать|\bизде\w*", it.text)
        if agree and not (it.topic or it.constraint):
            s.restaurants, s.cuisines, s.proteins, s.ingredients, s.mood = [], [], [], [], None
            s.tags = list(data.get("tags") or [])
            lead = self.t(f"Искал {self._limit_phrase()} во всех ресторанах.", f"Барлық мейрамханадан іздедім: {self._limit_phrase()}.")
            r = self._request()
            if s.people:
                cheap = self.rec.cheapest(r, self._scope(r))
                if cheap and r.budget and self._cost(cheap.lines) > r.budget:
                    reply = self._too_little(r, cheap, self._scope(r))
                    reply["text"] = lead + " " + reply["text"]
                    return reply
                return self._propose(r, lead)
            cards = [d for d in self.rec.cards(r, self.now, 16) if d.meal or r.tags][:4]
            self._remember(cards)
            s.pending = "people"
            return self.r(lead + " " + self.t("Вот что подходит по описанию.", "Сипаттамасы бойынша мыналар жарайды.") + " " + self._operator_note() + " " + self.t("На сколько человек подобрать набор?", "Неше адамға жинайын?"),
                          [self._dishes(cards)], self._people_chips())
        if "no" in a:
            return self.r(self.t("Хорошо. Что подобрать вместо этого?", "Жақсы. Оның орнына не таңдайын?"), quick=self._start_chips())
        return None

    # =================================================================== единый расчёт лимита
    def _limit(self, lines: dict[str, int]) -> dict:
        """Сравнение с лимитом гостя: полная сумма с курьером, если выбрана доставка."""
        s, c = self.s, self.s.checkout
        return self.p.limit(lines, None if s.no_budget else s.budget, c.method, c.zone, s.food_only, s.agreed)

    def _cost(self, lines: dict[str, int]) -> int:
        return self._limit(lines)["spent"]

    def _zone_text(self) -> str:
        return ph.ZONES[self.s.checkout.zone or "city"][1 if self.s.lang == "kk" else 0]

    def _sum(self, lines: dict[str, int]) -> str:
        """«Итого 5 780 ₸.» или «Блюда 5 780 ₸, с курьером по городу от 6 380 ₸.»"""
        food, c = self.p.total(lines), self.s.checkout
        if c.method != "delivery":
            return self.t(f"Итого {money(food)}.", f"Барлығы {money(food)}.")
        q = self.p.quote(lines, "delivery", c.zone)
        if q["exact"]:
            return self.t(f"Итого {money(food)}, доставка {self._zone_text()} бесплатная.", f"Барлығы {money(food)}, {self._zone_text()} жеткізу тегін.")
        return self.t(f"Блюда {money(food)}, с курьером {self._zone_text()} от {money(q['total_from'])}.", f"Тағамдар {money(food)}, {self._zone_text()} курьермен {money(q['total_from'])} бастап.")

    def _over_text(self, b: dict) -> str:
        least = "" if b["exact"] else self.t("минимум ", "кемінде ")
        return self.t(f"Это {least}на {money(b['over'])} выше вашего бюджета {money(b['limit'])}.", f"Бұл {money(b['limit'])} бюджетіңізден {least}{money(b['over'])} артық.")

    def _over_total(self, b: dict, lead: str = "") -> Reply:
        """Способ получения выбран, и заказ целиком вышел за лимит: показываем числа и три выхода, сами ничего не меняем."""
        s, c = self.s, self.s.checkout
        cap = max(s.budget, s.agreed)
        q = self.p.quote(s.cart, c.method, c.zone)
        if c.method == "delivery" and q["delivery_from"] and not s.food_only:
            where = self._zone_text() if c.zone else ""
            text = self.t(f"С доставкой {where + ' ' if where else ''}выходит от {money(q['total_from'])}: блюда {money(q['subtotal'])} и курьер от {money(q['delivery_from'])}. "
                          f"Это минимум на {money(b['over'])} выше лимита {money(cap)}, точную цену курьера назовёт оператор.",
                          f"{where[:1].upper() + where[1:] + ' ж' if where else 'Ж'}еткізумен {money(q['total_from'])} бастап: тағамдар {money(q['subtotal'])} және курьер {money(q['delivery_from'])} бастап. "
                          f"Бұл {money(cap)} лимиттен кемінде {money(b['over'])} артық, курьердің нақты бағасын оператор айтады.")
        else:
            text = self.t(f"Заказ стоит {money(b['spent'])}, это на {money(b['over'])} выше лимита {money(cap)}.", f"Тапсырыс {money(b['spent'])} тұрады, бұл {money(cap)} лимиттен {money(b['over'])} артық.")
        ways, quick, data = [], [], {"spent": b["spent"]}
        spare = sum(self.c.dishes[i].serves * n for i, n in s.cart.items() if self.c.dishes[i].meal) - (s.people or 1)
        order = sorted((i for i in reversed(list(s.cart)) if not self.c.dishes[i].meal or self.c.dishes[i].serves <= spare), key=lambda i: self.c.dishes[i].meal)
        for i in order if sum(s.cart.values()) > 1 else []:     # напитки и добавки, а еду — только если порций больше, чем людей
            fewer = {k: n - (k == i) for k, n in s.cart.items() if n - (k == i)}
            if self._limit(fewer)["over"] == 0:
                d, cost = self.c.dishes[i], self._limit(fewer)
                one = self.t("одну порцию ", "бір порция ") if s.cart[i] > 1 else ""
                least = "" if cost["exact"] else self.t("от ", "")
                ways.append(self.t(f"убрать {one}{quoted(d)}, станет {least}{money(cost['spent'])}", f"{one}{quoted(d)} алып тастау, {money(cost['spent'])}{'' if cost['exact'] else ' бастап'} болады"))
                quick.append((f"Убрать {'один ' if one else ''}{quoted(d)}", f"{'Бір ' if one else ''}{quoted(d)} алып таста"))
                break
        if c.method == "delivery":
            extra = self._closing(cap)
            if extra:
                d, cost = extra
                data["closing"] = d.id
                ways.append(self.t(f"добавить {quoted(d)} за {money(d.price)}: доставка станет бесплатной, итог {money(cost)}{'' if cost <= cap else ', тоже выше лимита, но дешевле'}", f"{quoted(d)} қосу ({money(d.price)}): жеткізу тегін болады, барлығы {money(cost)}{'' if cost <= cap else ', бұл да лимиттен артық, бірақ арзанырақ'}"))
                quick.append((f"Добавить {quoted(d)}", f"{quoted(d)} қос"))
            pickup = self.p.total(s.cart)
            fine = pickup <= cap
            ways.append(self.t(f"выбрать самовывоз, {money(pickup)}{'' if fine else ', но и это выше лимита'}", f"өзіңіз алып кету, {money(pickup)}{'' if fine else ', бірақ бұл да лимиттен артық'}"))
            quick.append(("Самовывоз", "Өзім алып кетемін"))
        if not quick or not any(x[0].startswith("Убрать") for x in quick):      # лишнего нет: предлагаем другой набор целиком
            r = self._request()
            options, _ = self.rec.recommend(r, self.now, 1)
            if options and self._limit(options[0].lines)["over"] == 0:
                ways.insert(0, self.t("подобрать другой набор в пределах лимита", "лимитке сыятын басқа жинақ таңдау"))
                quick.insert(0, ("Подобрать другой набор", "Басқа жинақ таңда"))
        ways.append(self.t(f"увеличить лимит до {money(b['spent'])}", f"лимитті {money(b['spent'])} дейін көтеру"))
        quick.append((f"Увеличить лимит до {money(b['spent'])}", f"Лимитті {money(b['spent'])} дейін көтер"))
        s.pending, s.pending_data = "over_total", {**{k: v for k, v in s.pending_data.items() if k == "day"}, **data}
        listed = "; ".join(ways[:-1]) + self.t(" или ", " немесе ") + ways[-1]
        return self.r((lead + " " if lead else "") + text + " " + self.t(f"Можно {listed}. Что выбираете?", f"Мынаны таңдауға болады: {listed}. Қайсысы?"), quick=self.q(*quick))

    def _closing(self, cap: int) -> tuple[Dish, int] | None:
        """Добавка, с которой доставка становится бесплатной и весь заказ укладывается в лимит или хотя бы дешевеет."""
        s, r = self.s, self._bare()
        now = self._limit(s.cart)["spent"]
        best = None
        for n in dict.fromkeys(self.c.dishes[i].restaurant for i in s.cart):
            for d in self.c.by_restaurant[n]:
                if d.kind in {"drink", "hot_drink", "dessert", "salad", "side", "bread"} and d.id not in s.cart and self.rec.allowed(d, r):
                    cost = self._limit({**s.cart, d.id: 1})["spent"]
                    if (cost <= cap or cost < now) and (best is None or cost < best[1]):
                        best = (d, cost)
        return best

    def _over_answer(self, it: Intent) -> Reply | None:
        """Ответ на превышение лимита. «Да» без уточнения согласием на лишние деньги не считаем."""
        s, a = self.s, it.acts
        if s.cart and it.budget and (s.pending == "over_total" or s.checkout.active) and not (it.topic or it.people or it.lines or it.method):
            self._set_budget(it)
            reply = self._checkout_next()
            if s.pending != "over_total":
                reply["text"] = self.t(f"Лимит теперь {money(s.budget)}. ", f"Лимит енді {money(s.budget)}. ") + reply["text"]
            return reply
        if s.pending != "over_total":
            return None
        if re.search(r"увелич|подним|повыс|превыш|больше лимит|можно больше|\bостав\w*|\bкотер\w*|\bкалсын\b|соглас\w+ (на|с) ", it.text) and not a & {"remove", "replace"}:
            s.agreed = s.pending_data["spent"]
            s.pending = None
            reply = self._checkout_next()
            reply["text"] = self.t(f"Записал: до {money(s.agreed)} согласовано. ", f"Жазып алдым: {money(s.agreed)} дейін келісілді. ") + reply["text"]
            return reply
        if a & {"more", "cheaper"} or re.search(r"друг\w+ набор|баска жинак", it.text):
            s.cart.clear()                                       # гость сам попросил другой набор вместо этого
            s.upsell, s.checkout.active, s.pending, s.pending_data = "new", False, None, {}
            return self._propose(self._request(), self.t("Прежний набор убрал из корзины.", "Бұрынғы жинақты себеттен алып тастадым."))
        extra = s.pending_data.get("closing")
        if extra and "add" in a and (not it.lines or self._find_in({extra: 1}, it.lines[0].phrase, it.lines[0].tags)):
            s.cart[extra] = s.cart.get(extra, 0) + 1
            s.pending = None
            reply = self._checkout_next()
            reply["text"] = self.t(f"Добавил {quoted(self.c.dishes[extra])}. ", f"{quoted(self.c.dishes[extra])} қостым. ") + self._sum(s.cart) + " " + reply["text"]
            return reply
        if a & {"yes", "no", "yes_plus", "no_plus"} and not (it.lines or it.method or it.zone or it.time or it.payment or a & {"remove", "replace"}):
            return self._over_total(self._limit(s.cart), self.t("Уточните, что выбрать.", "Қайсысын таңдайтыныңызды нақтылаңыз."))
        return None

    # =================================================================== выбор варианта и допродажа
    def _take_option(self, it: Intent) -> Reply | None:
        s, a = self.s, it.acts
        if s.pending == "over_budget" and a & {"yes", "yes_plus"}:
            s.agreed, s.pending = max(s.agreed, self._cost(self._target() or {})), None
            if s.draft and not s.cart and "take" in a:
                return self.adopt(0, it)
            return self._after_edit(self.t("Хорошо, оставляю.", "Жақсы, қалдырамын."), self._target() or {})
        if s.draft and s.pending == "option" and re.search(r"друго\w* врем|баска уакыт", it.text):
            s.pending, s.pending_data = "time", {}
            return self.r(self.t("К какому времени?", "Қай уақытқа?"), quick=self._time_chips())
        if not s.draft and "checkout" in a or s.cart and a & {"checkout"} and it.option is None:
            if s.cart:
                return self._start_checkout(it)
            if not (it.topic or it.constraint):
                return self.r(self.t("Сначала выберем еду. На сколько человек?", "Алдымен тамақ таңдайық. Неше адамға?"), quick=self._people_chips())
            return None
        only_yes = "yes_plus" in a and not (it.topic or it.constraint or it.lines or a & {"more", "cheaper", "pricier", "remove", "replace"})      # «да, добавьте, пожалуйста»
        agree = a & {"yes", "checkout"} or only_yes and s.pending in {"option", "over_minimum"} or ("yes_plus" in a or s.pending == "option") and (it.time or it.method or it.payment) or "take" in a and not it.topic and not it.constraint
        if s.draft and (it.option or agree) and not (it.tags or it.cuisines or it.people or it.budget or it.restaurants):
            idx = min((it.option or 1), len(s.draft)) - 1
            return self.adopt(idx, it)
        if s.draft and "no" in a and s.pending in {"option", "over_minimum"}:
            s.pending = "mood"
            return self.r(self.t("Хорошо. Что изменить: кухню, бюджет или показать другие варианты?", "Жақсы. Нені өзгертейік: асхананы, бюджетті, әлде басқа нұсқаларды көрсетейін бе?"),
                          quick=self.q(("Другой вариант", "Басқа нұсқа"), ("Подешевле", "Арзандау"), ("Другая кухня: восточная", "Шығыс асханасы")))
        if s.pending == "card" and "yes" in a:                    # согласился на предложенную замену
            s.focus = s.pending_data["id"]
            if s.people:
                return self._focus_set()
            s.pending = "people"
            return self.r(self.t(f"Отлично, {quoted(self.c.dishes[s.focus])}. На сколько человек?", f"Тамаша, {quoted(self.c.dishes[s.focus])}. Неше адамға?"), quick=self._people_chips())
        return None

    def adopt(self, idx: int, it: Intent | None = None) -> Reply:
        """Перенести предложенный набор в корзину и предложить одну допродажу."""
        s = self.s
        opt = s.draft[idx]
        if self._bad(opt["lines"]):                              # ограничение могли назвать уже после этого набора
            return self._refuse(opt["lines"])
        for i, qty in opt["lines"].items():
            s.cart[i] = min(MAX_QTY, s.cart.get(i, 0) + qty)
        if s.pending_data.get("agree"):                          # превышение было названо числом: согласие только на него
            s.agreed = max(s.agreed, s.pending_data["agree"])
        offer_time = s.pending_data.get("time_offer")
        if offer_time and it and it.acts & {"yes", "yes_plus", "add", "take", "checkout"} and not it.time:
            s.checkout.time, s.checkout.method = offer_time["at"], offer_time["method"]
        s.draft, s.pending, s.pending_data = [], None, {k: v for k, v in s.pending_data.items() if k == "day"}
        text = self.t(f"Добавил в корзину: {self._names(opt['lines'])}. ", f"Себетке қостым: {self._names(opt['lines'])}. ") + self._sum(s.cart) + self._mark_unsure(list(opt["lines"]))
        if offer_time and s.checkout.time == offer_time["at"]:
            when = ph.when(datetime.fromisoformat(offer_time["at"]), self.now, s.lang)
            text += " " + self.t(f"Время записал: {when}.", f"Уақытын жазып алдым: {when}.")
        wants_checkout = bool(it and (it.time or it.method or it.payment or "checkout" in it.acts))
        if it:
            err = self._fill_checkout(it)
            if err is not None:
                err["text"] = text + "\n\n" + err["text"]
                s.checkout.active = True
                return err
        offer = self._offer()
        if offer:
            s.checkout.active = s.checkout.active or wants_checkout
            offer["text"] = text + " " + offer["text"]
            return offer
        if wants_checkout:
            s.checkout.active = True
        reply = self._checkout_next()
        reply["text"] = text + " " + reply["text"]
        return reply

    def _offer(self) -> Reply | None:
        s = self.s
        if s.upsell != "new" or self._bad(s.cart) or s.checkout.method and self._limit(s.cart)["over"]:
            return None                                          # сначала договариваемся о превышении, потом предлагаем добавки
        found = self.rec.upsell(s.cart, self._request(), s.checkout.zone)
        if not found:
            s.upsell = "declined"
            return None
        d, info = found
        s.upsell, s.pending = "offered", "upsell"
        s.pending_data = {**{k: v for k, v in s.pending_data.items() if k == "day"}, "id": d.id, "over": info["over"], "new_total": info["new_total"]}
        zone = self._zone_text()
        new = self.t("" if info["exact"] else "от ", "") + money(info["new_total"]) + self.t("", "" if info["exact"] else " бастап")
        if info["reason"] == "free_delivery":
            cheaper = self.t(f" Весь заказ станет дешевле на {money(info['saves'])}.", f" Тапсырыс {money(info['saves'])} арзандайды.") if info["saves"] else ""
            text = self.t(f"До бесплатной доставки {zone} не хватает {money(info['gap'])}. Добавить {quoted(d)} за {money(d.price)}? Получится {new}.",
                          f"{zone[:1].upper() + zone[1:]} тегін жеткізуге {money(info['gap'])} жетпейді. {quoted(d)} қосайын ба, {money(d.price)}? Барлығы {new} болады.") + cheaper
        elif info["reason"] == "free_delivery_over":
            text = self.t(f"До бесплатной доставки {zone} не хватает {money(info['gap'])}. Добавить {quoted(d)} за {money(d.price)}? Получится {money(info['new_total'])}: это на {money(info['over'])} выше бюджета, зато доставка бесплатная.",
                          f"{zone[:1].upper() + zone[1:]} тегін жеткізуге {money(info['gap'])} жетпейді. {quoted(d)} қосайын ба, {money(d.price)}? Барлығы {money(info['new_total'])}: бюджеттен {money(info['over'])} артық, бірақ жеткізу тегін.")
            if not info["over"]:
                text = text.split(": это на")[0].split(": бюджеттен")[0] + "."
        else:
            text = self.t(f"К заказу подойдёт {quoted(d)} за {money(d.price)}.", f"Тапсырысқа {quoted(d)} жарасады, {money(d.price)}.")
            cap = max(s.budget or 0, s.agreed)
            if info["with_delivery"] and s.budget and not s.no_budget and not s.food_only and info["with_delivery"] > cap:       # согласие на напиток — не согласие на лишние деньги
                text += " " + self.t(f"Тогда при самовывозе {money(info['new_total'])}, а с курьером по городу от {money(info['with_delivery'])} при лимите {money(cap)}.",
                                     f"Сонда өзіңіз алып кетсеңіз {money(info['new_total'])}, ал қала ішінде курьермен {money(info['with_delivery'])} бастап, лимит {money(cap)}.")
            elif s.checkout.method == "delivery" and not s.food_only:
                text += " " + self.t(f"Вместе с доставкой получится {new}.", f"Жеткізумен бірге {new} болады.")
            text += " " + self.t("Добавить?", "Қосайын ба?")
        return self.r(text, [self._dishes([d])], self.q(("Да, добавь", "Иә, қос"), ("Нет, дальше", "Жоқ, әрі қарай")))

    def _upsell_answer(self, it: Intent) -> Reply | None:
        s, a = self.s, it.acts
        if s.pending != "upsell":
            return None
        d = self.c.dishes[s.pending_data["id"]]
        s.pending = None
        if a & {"yes"} or "yes_plus" in a and not (it.topic or it.constraint or it.lines or it.method or it.time) or "add" in a and (not it.lines or self._find_in({d.id: 1}, it.lines[0].phrase, it.lines[0].tags)):
            if self._bad({d.id: 1}):
                return self._refuse({d.id: 1})
            s.cart[d.id] = s.cart.get(d.id, 0) + 1
            s.upsell = "accepted"
            if s.pending_data.get("over"):                       # гость видел и сумму, и превышение
                s.agreed = max(s.agreed, s.pending_data["new_total"])
            s.checkout.active = True
            reply = self._checkout_next()
            reply["text"] = self.t(f"Добавил {quoted(d)}. ", f"{quoted(d)} қостым. ") + (self._sum(s.cart) + " " if s.pending != "over_total" else "") + reply["text"]
            return reply
        s.upsell = "declined"                       # после отказа или другого ответа больше не настаиваем
        if a & {"no", "no_plus"}:
            s.checkout.active = True
            err = self._fill_checkout(it)
            return err if err is not None else self._checkout_next()
        return None

    # =================================================================== время
    def _resolve_time(self, tr: TimeRef, restaurants: list[str], method: str) -> datetime | None:
        now = self.now
        if tr.kind == "in":
            return now + timedelta(minutes=tr.minutes)
        if tr.kind == "asap":
            return self._earliest(restaurants, method)
        if tr.kind == "day":
            return None
        base = now.replace(hour=0, minute=0)
        day = tr.day
        if day is None and self.s.pending_data.get("day") is not None:
            day = self.s.pending_data["day"]

        def at(d: int, h: int) -> datetime:
            return base + timedelta(days=d, hours=h, minutes=tr.minute)
        if day is None:
            if tr.hour < 4 and not tr.fuzzy:                     # «в 2 ночи» — ближайшая ночь
                x = at(0, tr.hour)
                return x if x > now else at(1, tr.hour)
            if tr.fuzzy:
                options = [at(0, tr.hour), at(0, tr.hour + 12)]
                lead = now + timedelta(minutes=self.av.min_minutes)
                good = [x for x in options if x >= lead and (x.hour >= 10 or method == "pickup")]
                return good[0] if good else options[1]
            return at(0, tr.hour)
        hour = tr.hour + 12 if tr.fuzzy and tr.hour < 10 else tr.hour
        return at(day, hour)

    def _earliest(self, restaurants: list[str], method: str, not_before: datetime | None = None) -> datetime | None:
        """Ближайшее время, к которому успеют все рестораны заказа."""
        t = not_before
        for _ in range(12):
            times = [self.av.earliest(n, method, self.now, t) for n in restaurants]
            if None in times or not times:
                return None
            top = max(times)
            if all(self.av.check(n, method, self.now, top).ok for n in restaurants):
                return top
            t = top
        return None

    def _bound(self) -> list[str]:
        """Рестораны, к которым привязан заказ."""
        s = self.s
        ids = s.cart or (s.draft[0]["lines"] if s.draft else {})
        return list(dict.fromkeys(self.c.dishes[i].restaurant for i in ids)) or list(s.restaurants)

    def _check_time(self, at: datetime, method: str, restaurants: list[str]) -> tuple[bool, str, datetime | None]:
        """Можно ли к этому времени; если нет — причина и ближайшее реальное время."""
        checks = [self.av.check(n, method, self.now, at) for n in restaurants]
        bad = [c for c in checks if not c.ok]
        if not bad:
            return True, "", at
        order = ["past", "too_soon", "delivery_hours", "closed"]
        reason = min((c.reason for c in bad), key=order.index)
        if len(restaurants) == 1:
            nearest = bad[0].nearest
        else:
            nearest = self._earliest(restaurants, method, at if at > self.now else None)
        return False, reason, nearest

    def _time_problem(self, at: datetime, method: str, reason: str, nearest: datetime | None, names: list[str], raw: TimeRef) -> str:
        now = self.now
        lang = self.s.lang
        if reason == "too_soon":
            mins = max(0, int((at - now).total_seconds() // 60))
            head = self.t(f"Через {mins} мин не получится: на приготовление и доставку нужно минимум 60 минут." if raw.kind == "in" else
                          f"К {at:%H:%M} уже не успеем: сейчас {now:%H:%M}, а на приготовление и доставку нужно минимум 60 минут.",
                          f"{mins} минутта мүмкін емес: дайындау мен жеткізуге кемінде 60 минут керек." if raw.kind == "in" else
                          f"Сағат {at:%H:%M} үлгермейміз: қазір {now:%H:%M}, дайындау мен жеткізуге кемінде 60 минут керек.")
        elif reason == "past":
            head = self.t(f"{at:%H:%M} сегодня уже прошло, сейчас {now:%H:%M}.", f"Бүгін {at:%H:%M} өтіп кетті, қазір {now:%H:%M}.")
        elif reason == "delivery_hours":
            head = self.t(f"Доставка работает с 10:00 до 24:00, к {at:%H:%M} не привезём.", f"Жеткізу 10:00-ден 24:00-ге дейін, сағат {at:%H:%M} жеткізе алмаймыз.")
        else:
            who = ph.join(names[:2], lang) if len(names) <= 2 else self.t("рестораны", "мейрамханалар")
            head = self.t(f"К {at:%H:%M} заказ невозможен: {who} в это время не готов{'ит' if len(names) == 1 else 'ят'}.", f"Сағат {at:%H:%M} мүмкін емес: {who} бұл уақытта дайындамайды.")
        if nearest:
            kind = self.t("Ближайший самовывоз" if method == "pickup" else "Ближайшая доставка", "Ең жақын алып кету уақыты" if method == "pickup" else "Ең жақын жеткізу")
            head += f" {kind}: {ph.when(nearest, now, lang)}."
        return head

    def _apply_time(self, it: Intent) -> str:
        """Время вместе с запросом еды. Возвращает предупреждение, если время невозможно."""
        s = self.s
        method = it.method or s.checkout.method or "delivery"
        if it.method:
            s.checkout.method = it.method
        if it.time.kind == "asap":                               # «сейчас»: ближайшее время подскажет сам подбор
            return ""
        names = list(it.restaurants) or self._bound() or self.rec.rank_restaurants(self._request(), self.now)
        at = self._resolve_time(it.time, names[:1], method)
        if at is None:
            s.pending_data["day"] = it.time.day
            return ""
        good = [n for n in names if self.av.check(n, method, self.now, at).ok]
        if good:
            s.checkout.time, s.checkout.method = at.isoformat(), method if it.method else s.checkout.method
            return ""
        best = names[:1] if it.restaurants or self._bound() else self._closest(names, method, at)
        _, reason, nearest = self._check_time(at, method, best)
        s.checkout.time = None
        return self._time_problem(at, method, reason, nearest, best, it.time)

    def _closest(self, names: list[str], method: str, at: datetime) -> list[str]:
        """Ресторан, который может ближе всех к желаемому времени."""
        def gap(n: str) -> timedelta:
            nearest = self.av.check(n, method, self.now, at).nearest
            return abs(nearest - at) if nearest else timedelta(days=99)
        return [min(names, key=gap)]

    def _time_only(self, it: Intent) -> Reply:
        """«Привезите через 10 минут», «доставка к 19:00» — без еды в сообщении."""
        s = self.s
        if s.cart or s.checkout.active:
            err = self._fill_checkout(it)
            return err if err is not None else self._checkout_next()
        method = it.method or s.checkout.method or "delivery"
        s.checkout.method = it.method or s.checkout.method
        s.checkout.zone, s.checkout.payment = it.zone or s.checkout.zone, it.payment or s.checkout.payment
        bound = self._bound()
        names = bound or [n for n in self.rec.rank_restaurants(Request(method=method), self.now)]
        if it.time.kind == "day":
            s.pending, s.pending_data = "time", {"day": it.time.day}
            return self.r(self.t("К какому часу?", "Сағат нешеге?"), quick=self.q(("К 13:00", "Сағат 13:00"), ("К 19:00", "Сағат 19:00")))
        at = self._resolve_time(it.time, names[:1], method)
        ok = [n for n in names if self.av.check(n, method, self.now, at).ok]
        if ok:
            s.checkout.time = at.isoformat()
            head = self.t(f"Время {ph.when(at, self.now, 'ru')} подходит.", f"{ph.when(at, self.now, 'kk').capitalize()} болады.")
            if s.draft and bound:                                # набор уже собран, ждали только время
                s.pending, s.pending_data = "option", {}
                return self.r(head + " " + self._names(s.draft[0]["lines"]) + ". " + self._sum(s.draft[0]["lines"]) + " " + self.t("Добавить в корзину?", "Себетке қосайын ба?"),
                              [self._sets(self._request())], self.q(("Да, добавить", "Иә, қос"), ("Другое время", "Басқа уақыт")))
            if s.people is None:
                s.pending = "people"
                return self.r(head + " " + self.t("На сколько человек подобрать еду?", "Неше адамға тамақ таңдайын?"), quick=self._people_chips())
            return self._food(Intent(raw=it.raw, text="", people=s.people))
        scope = bound or self._closest(names, method, at)
        _, reason, nearest = self._check_time(at, method, scope)
        text = self._time_problem(at, method, reason, nearest, scope, it.time)
        if nearest:
            s.pending, s.pending_data = "time_ok", {"at": nearest.isoformat(), "method": method}
            text += " " + self.t("Подойдёт?", "Жарай ма?")
        return self.r(text, quick=self.q(("Да, подойдёт", "Иә, жарайды"), ("Самовывоз", "Өзім алып кетемін")) if method == "delivery" else self.q(("Да, подойдёт", "Иә, жарайды")))

    def _time_consent(self, it: Intent) -> Reply | None:
        """Гость отвечает на предложенное время. Без его «да» время и дата не меняются."""
        s = self.s
        if s.pending != "time_ok":
            return None
        data, s.pending = s.pending_data, None
        if it.acts & {"yes", "yes_plus"} and not it.time:
            s.checkout.time, s.checkout.method = data["at"], data["method"]
            if s.cart:
                s.checkout.active = True
                return self._checkout_next()
            if s.draft:
                s.pending, s.pending_data = "option", {}
                return self.r(self.t("Записал время.", "Уақытты жазып алдым.") + " " + self._names(s.draft[0]["lines"]) + ". " + self._sum(s.draft[0]["lines"]) + " " + self.t("Добавить в корзину?", "Себетке қосайын ба?"),
                              [self._sets(self._request())], self.q(("Да, добавить", "Иә, қос"), ("Другой вариант", "Басқа нұсқа")))
            if s.people is None:
                s.pending = "people"
                return self.r(self.t("Записал время. На сколько человек подобрать еду?", "Уақытты жазып алдым. Неше адамға тамақ таңдайын?"), quick=self._people_chips())
            return self._food(Intent(raw="", text="", people=s.people))
        if it.acts & {"no"}:
            s.pending = "time"
            return self.r(self.t("Хорошо. К какому времени нужно?", "Жақсы. Қай уақытқа керек?"), quick=self._time_chips())
        return None

    # =================================================================== оформление
    def _start_checkout(self, it: Intent) -> Reply:
        s = self.s
        s.checkout.active = True
        err = self._fill_checkout(it)
        if err is not None:
            return err
        return self._offer() or self._checkout_next()

    def _checkout_input(self, it: Intent) -> Reply | None:
        """Ответы на вопросы оформления; можно прислать всё одной строкой."""
        s = self.s
        if not s.cart or not (s.checkout.active or it.method or it.payment or it.time or it.zone):
            return None
        if it.topic and s.pending != "address" or it.people and s.pending != "address" or it.budget and s.pending != "address":
            return None
        if s.pending == "address":
            segments = [x.strip() for x in re.split(r"[,;\n]", it.raw)]
            keep = [x for x in segments if x and not self._is_logistics(x)]
            addr = self._clean_address(", ".join(keep))
            if re.search(r"\d", addr) and re.search(r"[A-Za-zА-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі]{3,}", addr) and not it.acts & {"inject", "discount", "greet", "thanks"}:
                s.checkout.address = addr
                if re.search(r"нур.?сити|нұр.?сити|келешек|заречн|пригород", addr.lower()):
                    s.checkout.zone = "suburb"
                m = [x for x in segments if x and self._is_logistics(x)]
                err = self._fill_checkout(self.nlu.parse(", ".join(m), None)) if m else None
                s.pending = None
                return err if err is not None else self._checkout_next()
            if not (it.method or it.time or it.payment):
                if it.acts - {"yes", "no"}:
                    return None
                return self.r(self.t("Напишите улицу и номер дома, например: ул. Тестовая, 10. Адрес для проверки лучше вымышленный.",
                                     "Көше мен үй нөмірін жазыңыз, мысалы: Сынақ көшесі, 10. Тексеру үшін ойдан шығарылған мекенжай жазған дұрыс."))
        if not (it.method or it.payment or it.time or it.zone or s.pending in {"method", "zone", "time", "payment"} or s.checkout.active and it.acts & {"yes", "checkout"}):
            return None
        s.checkout.active = True
        err = self._fill_checkout(it)
        if err is not None:
            return err
        return self._checkout_next()

    def _is_logistics(self, x: str) -> bool:
        p = self.nlu.parse(x, None)
        return bool(p.time or p.payment or p.method and not re.search(r"\d", x)) and not ADDRESS_RX.search(x)

    @staticmethod
    def _clean_address(x: str) -> str:
        x = re.sub(r"\b(адрес|мекенжай\w*|мой|доставка|доставьте|привезите|на|по адресу)\b:?", " ", x, flags=re.I) if not re.match(r"^\s*(ул|пр|мкр)", x, re.I) else x
        return re.sub(r"\s+", " ", x).strip(" ,.;")[:140]

    def _fill_checkout(self, it: Intent) -> Reply | None:
        """Записывает всё, что гость сообщил. Возвращает ответ, только если время невозможно."""
        s, c = self.s, self.s.checkout
        if it.method:
            if c.method and c.method != it.method and c.time and not all(self.av.check(n, it.method, self.now, datetime.fromisoformat(c.time)).ok for n in self._bound()):
                c.time = None
            c.method = it.method
        if it.zone:
            c.zone, c.method = it.zone, c.method or "delivery"
        if it.payment:
            c.payment = it.payment
        if it.time:
            method = c.method or "delivery"
            names = self._bound()
            if it.time.kind == "day":
                s.pending, s.pending_data = "time", {"day": it.time.day}
                return self.r(self.t("К какому часу?", "Сағат нешеге?"), quick=self.q(("К 13:00", "Сағат 13:00"), ("К 19:00", "Сағат 19:00")))
            at = self._resolve_time(it.time, names, method)
            if at is None:
                return self.r(self.t("Не нашёл времени, к которому успеют все рестораны заказа. Уберите один из них или разделите заказ.",
                                     "Тапсырыстағы барлық мейрамхана үлгеретін уақыт таппадым. Біреуін алып тастаңыз немесе тапсырысты бөліңіз."))
            ok, reason, nearest = self._check_time(at, method, names)
            if ok:
                c.time = at.isoformat()
                s.pending_data = {}
            else:
                c.time = None
                text = self._time_problem(at, method, reason, nearest, names, it.time)
                if nearest:
                    s.pending, s.pending_data = "time_ok", {"at": nearest.isoformat(), "method": method}
                    text += " " + self.t("Подойдёт?", "Жарай ма?")
                return self.r(text, quick=self.q(("Да, подойдёт", "Иә, жарайды"), ("Другое время", "Басқа уақыт")))
        return None

    def _checkout_next(self) -> Reply:
        """Задаёт ровно один следующий вопрос."""
        s, c = self.s, self.s.checkout
        c.active = True
        if bad := self._bad(s.cart):                             # с нарушением ограничений дальше не идём ни по какому пути
            return self._cart_conflict(bad)
        b = self._limit(s.cart)
        if b["over"]:                                            # превышение, о котором гость ещё не договорился
            return self._over_total(b)
        names = self._bound()
        if not c.method:
            s.pending = "method"
            note = ""
            if not all(self.av.status(n, self.now)["delivery_now"] for n in names):
                d, p = self._earliest(names, "delivery"), self._earliest(names, "pickup")
                if d and p:
                    note = self.t(f" Ближайшая доставка {ph.when(d, self.now, 'ru')}, самовывоз {ph.when(p, self.now, 'ru')}.",
                                  f" Ең жақын жеткізу: {ph.when(d, self.now, 'kk')}, алып кету: {ph.when(p, self.now, 'kk')}.")
            return self.r(self.t("Доставка или самовывоз?", "Жеткізу ме, әлде өзіңіз алып кетесіз бе?") + note, quick=self.q(("Доставка", "Жеткізу"), ("Самовывоз", "Өзім алып кетемін")))
        if c.method == "delivery" and not c.zone:
            s.pending = "zone"
            return self.r(self.t("Доставка по городу или за город (Нур-Сити, Келешек, Заречный, пригород)?", "Қала ішіне ме, әлде қала сыртына ма (Нұр-Сити, Келешек, Заречный, қала маңы)?"),
                          quick=self.q(("По городу", "Қала ішінде"), ("За город", "Қала сыртына")))
        if c.method == "delivery" and not c.address:
            s.pending = "address"
            return self.r(self._delivery_hint(s.cart) + " " + self.t("Напишите адрес: улица и дом. Для проверки подойдёт вымышленный.", "Мекенжайды жазыңыз: көше мен үй. Тексеру үшін ойдан шығарылғаны жарайды."),
                          quick=self.q(("ул. Тестовая, 10", "Сынақ көшесі, 10")))
        if c.time and not self._check_time(datetime.fromisoformat(c.time), c.method, names)[0]:
            at = datetime.fromisoformat(c.time)
            _, reason, nearest = self._check_time(at, c.method, names)
            c.time = None
            text = self._time_problem(at, c.method, reason, nearest, names, TimeRef("at"))
            if nearest:
                s.pending, s.pending_data = "time_ok", {"at": nearest.isoformat(), "method": c.method}
                text += " " + self.t("Подойдёт?", "Жарай ма?")
            return self.r(text, quick=self.q(("Да, подойдёт", "Иә, жарайды"), ("Другое время", "Басқа уақыт")))
        if not c.time:
            s.pending = "time"
            near = self._earliest(names, c.method)
            if not near:
                s.pending = None
                return self.r(self.t("Не нашёл времени, к которому успеют все рестораны заказа. Уберите один из них.", "Барлық мейрамхана үлгеретін уақыт таппадым. Біреуін алып тастаңыз."), [self._summary()])
            return self.r(self.t(f"К какому времени? Ближайшее: {ph.when(near, self.now, 'ru')}.", f"Қай уақытқа? Ең жақыны: {ph.when(near, self.now, 'kk')}."), quick=self._time_chips())
        if not c.payment:
            s.pending = "payment"
            return self.r(self.t("Как удобно оплатить? Оплата здесь только имитируется, данные карты не нужны.", "Қалай төлейсіз? Мұнда төлем тек үлгі ретінде, карта деректері керек емес."),
                          quick=self.q(("Наличными", "Қолма-қол"), ("Kaspi", "Kaspi"), ("Картой", "Картамен")))
        s.pending = "confirm"
        return self.r(self.t("Проверьте заказ. Всё верно?", "Тапсырысты тексеріңіз. Бәрі дұрыс па?"), [self._summary()], self.q(("Подтверждаю", "Растаймын"), ("Другое время", "Басқа уақыт"), ("Очистить корзину", "Себетті тазалау")))

    def _time_chips(self) -> list[dict]:
        c = self.s.checkout
        near = self._earliest(self._bound(), c.method or "delivery")
        chips = [("Как можно скорее", "Барынша тез")]
        if near and near.date() == self.now.date() and near.hour < 19:
            chips.append(("К 19:00", "Сағат 19:00"))
        else:
            chips.append(("Завтра к 13:00", "Ертең сағат 13:00"))
        return self.q(*chips)

    def _confirm_answer(self, it: Intent) -> Reply | None:
        s, a = self.s, it.acts
        if s.checkout.active and s.cart and re.search(r"друго\w* врем|баска уакыт", it.text):
            s.checkout.time, s.pending = None, "time"
            return self.r(self.t("К какому времени?", "Қай уақытқа?"), quick=self._time_chips())
        if s.pending != "confirm":
            return None
        if a & {"yes", "checkout"} and not (it.time or it.method or it.payment or it.lines):
            return self._place()
        if "no" in a:
            s.pending = None
            return self.r(self.t("Хорошо, не отправляю. Что изменить: блюда, время, адрес или оплату?", "Жақсы, жібермеймін. Нені өзгертейік: тағамды, уақытты, мекенжайды, төлемді?"), [self._summary()],
                          self.q(("Другое время", "Басқа уақыт"), ("Самовывоз", "Өзім алып кетемін"), ("Очистить корзину", "Себетті тазалау")))
        return None

    def _place(self) -> Reply:
        """Последняя проверка времени и передача заказа в очередь оператора (тестовую)."""
        s, c = self.s, self.s.checkout
        if self._bad(s.cart) or self._limit(s.cart)["over"]:
            return self._checkout_next()
        self._mark_unsure(list(s.cart))
        at = datetime.fromisoformat(c.time)
        if not self._check_time(at, c.method, self._bound())[0]:
            return self._checkout_next()
        order = self.order_view()
        order["created_at"] = self.now.isoformat()
        number = self.orders.submit(order)
        order["number"], order["status"] = number, "sent_to_operator_demo"
        text = self.t(f"Заказ {number} передан оператору (тестовый режим). {'Готов' if c.method == 'pickup' else 'Доставка'} {ph.when(at, self.now, 'ru')}. "
                      + ("Точную стоимость курьера и итог подтвердит оператор." if not order["quote"]["exact"] else "Итог подтвердит оператор."),
                      f"{number} тапсырысы операторға жіберілді (сынақ режимі). {'Дайын болады' if c.method == 'pickup' else 'Жеткізу'}: {ph.when(at, self.now, 'kk')}. "
                      + ("Курьердің нақты бағасы мен қорытынды соманы оператор растайды." if not order["quote"]["exact"] else "Қорытынды соманы оператор растайды."))
        keep = {"lang": s.lang, "now_override": s.now_override, "allergies": s.allergies, "exclude": s.exclude, "diets": s.diets, "orders": [*s.orders, number]}
        fresh = State(**keep)
        for k in State.__dataclass_fields__:
            setattr(s, k, getattr(fresh, k))
        return self.r(text, [{"type": "order", **order}], self.q(("Новый заказ", "Жаңа тапсырыс")))

    # =================================================================== короткие ответы
    def _smalltalk(self, it: Intent) -> Reply:
        s, a = self.s, it.acts
        if s.checkout.active and s.cart and s.pending:
            again = self._checkout_next()
            if "thanks" not in a:
                again["text"] = self.t("Продолжим оформление. ", "Рәсімдеуді жалғастырайық. ") + again["text"]
            return again
        if re.search(r"новый заказ|жана тапсырыс", it.text):
            return self.r(self.t("Начнём. На сколько человек и какой примерно бюджет?", "Бастайық. Неше адамға және шамамен қандай бюджет?"), quick=self._people_chips())
        if "who" in a:
            return self.r(self.t("Я DәмAI, помощник по еде из восьми ресторанов MK Family в Актобе. Подберу блюда под бюджет и число людей, посчитаю сумму и оформлю тестовый заказ. "
                                 "Сейчас работаю по правилам и базе меню, языковая модель ещё не подключена.",
                                 "Мен DәмAI, Ақтөбедегі MK Family сегіз мейрамханасының тамақ көмекшісімін. Бюджет пен адам санына сай тағам таңдаймын, соманы есептеймін және сынақ тапсырысын рәсімдеймін. "
                                 "Қазір ережелер мен мәзір базасы бойынша жұмыс істеймін, тілдік модель әлі қосылмаған."), quick=self._start_chips())
        if "thanks" in a:
            return self.r(self.t("Пожалуйста! Если захочется ещё что-то, пишите.", "Оқасы жоқ! Тағы бірдеңе керек болса, жазыңыз."))
        if "bye" in a:
            return self.r(self.t("До свидания! Приятного аппетита.", "Сау болыңыз! Ас болсын."))
        if "greet" in a:
            return self.r(self.t("Здравствуйте! Подберу еду из ресторанов MK Family. На сколько человек?", "Сәлеметсіз бе! MK Family мейрамханаларынан тамақ таңдап беремін. Неше адамға?"), quick=self._people_chips())
        if s.pending == "people" and "no" in a:
            s.focus = None
            return self.r(self.t("Хорошо. Тогда что подобрать?", "Жақсы. Онда не таңдайын?"), quick=self._start_chips())
        if s.pending == "people":
            return self.r(self.t("Не разобрал количество. Напишите числом, на сколько человек.", "Санын түсінбедім. Неше адамға екенін санмен жазыңыз."), quick=self._people_chips())
        if s.pending == "budget" or re.search(r"изменить бюджет|бюджетти озгерт", it.text):
            s.pending = "budget"
            return self.r(self.t("Какой бюджет в тенге?", "Теңгемен қандай бюджет?"), quick=self._budget_chips())
        if a & {"yes"} and s.cart:
            return self._checkout_next()
        if s.people is None:
            s.pending = "people"
        return self.r(self.t("Я помогаю с едой из ресторанов MK Family: подберу блюда, посчитаю сумму, оформлю заказ. Напишите, на сколько человек и что хочется.",
                             "Мен MK Family мейрамханаларының тамағы бойынша көмектесемін: тағам таңдаймын, соманы есептеймін, тапсырыс рәсімдеймін. Неше адамға және не қалайтыныңызды жазыңыз."),
                      quick=self._start_chips())

    # =================================================================== блоки данных
    def _remember(self, dishes: list[Dish]) -> None:
        self.s.shown = list(dict.fromkeys([*self.s.shown, *(d.id for d in dishes)]))[-60:]

    def _dish_from_text(self, it: Intent) -> Dish | None:
        text = re.sub(r"\b(состав\w*|из чего|что входит|что внутри|ингредиент\w*|курам\w*|неден|сделан\w*|жасалган)\b", " ", it.text)
        text = " ".join(w for w in text.split() if w not in {"в", "у", "есть", "ли", "какой", "а", "что"})
        found = self.c.find_by_name(text, it.restaurants or None, 3)
        if found and found[0][0] >= 0.5:
            return found[0][1]
        return self.c.dishes[self.s.shown[-1]] if self.s.shown else None

    def _names(self, lines: dict[str, int]) -> str:
        return ph.join([f"{quoted(self.c.dishes[i])}" + (f" × {q}" if q > 1 else "") for i, q in lines.items()], self.s.lang)

    def _line_text(self, lines: dict[str, int]) -> str:
        return " + ".join(f"{self.c.dishes[i].name} × {q} ({money(self.c.dishes[i].price * q)})" if q > 1 else f"{self.c.dishes[i].name} {money(self.c.dishes[i].price)}" for i, q in lines.items())

    def _dish_warning(self, d: Dish) -> str:
        if not d.conflict:
            return ""
        self.s.add_note(f"Уточнить: {d.name} ({d.restaurant}). {d.issue}")
        return " " + self.t(f"{quoted(d)}: название и описание расходятся ({d.issue.rstrip('.')}), уточню у оператора.",
                            f"{quoted(d)} атауы мен сипаттамасы сәйкес емес ({d.issue.rstrip('.')}), оператордан нақтылаймын.")

    def _closed_note(self, name: str, r: Request) -> str:
        """Пояснение о времени, если ресторан не успевает прямо сейчас."""
        if r.at and self.av.check(name, r.method or "delivery", self.now, r.at).ok:
            return ""
        level = self.rec.service(name, Request(method=r.method), self.now)
        if level == "now":
            return ""
        d, p = self.av.earliest(name, "delivery", self.now), self.av.earliest(name, "pickup", self.now)
        until = self.av.open_until(name, self.now)
        pickup = r.method == "pickup"
        near = p if pickup else d
        if level == "pickup" and p:
            return " " + self.t(f"Доставка сейчас уже не успеет: можно самовывоз {ph.when(p, self.now, 'ru')} или доставку {ph.when(d, self.now, 'ru')}.",
                                f"Жеткізу қазір үлгермейді: өзіңіз алып кетуге болады, {ph.when(p, self.now, 'kk')}, немесе жеткізу: {ph.when(d, self.now, 'kk')}.")
        what = self.t("ближайший самовывоз" if pickup else "ближайшая доставка", "ең жақын алып кету уақыты" if pickup else "ең жақын жеткізу")
        if until and not (level == "later" and r.method == "delivery" and p and p - self.now < timedelta(hours=2)):
            # текущая смена ещё идёт, но час на заказ в неё не помещается: следующая смена — отдельно и как предзаказ
            return " " + self.t(f"{name} открыт до {until:%H:%M}, но новый заказ в эту смену уже не успеет. Можно оформить предзаказ: {what} {ph.when(near, self.now, 'ru')}.",
                                f"{name} {until:%H:%M} дейін ашық, бірақ жаңа тапсырыс бұл ауысымға үлгермейді. Алдын ала тапсырыс беруге болады: {what} {ph.when(near, self.now, 'kk')}.")
        if until:                                                # самовывоз ещё успеет, а доставка на сегодня закончилась
            return " " + self.t(f"Доставка в эту смену уже не успеет. Можно самовывоз {ph.when(p, self.now, 'ru')} или предзаказ с доставкой {ph.when(d, self.now, 'ru')}.",
                                f"Бұл ауысымда жеткізу үлгермейді. Өзіңіз алып кетуге болады: {ph.when(p, self.now, 'kk')}, немесе алдын ала тапсырыс: жеткізу {ph.when(d, self.now, 'kk')}.")
        return " " + self.t(f"{name} сейчас закрыт, {what} {ph.when(near, self.now, 'ru')}: это предзаказ.", f"{name} қазір жабық, {what}: {ph.when(near, self.now, 'kk')}, бұл алдын ала тапсырыс.")

    def _delivery_hint(self, lines: dict[str, int]) -> str:
        zone = self.s.checkout.zone or "city"
        out = []
        for g in self.p.quote(lines, "delivery", zone)["groups"]:
            d = g["delivery"]
            who = f"{g['restaurant']}: " if len({self.c.dishes[i].restaurant for i in lines}) > 1 else ""
            z = ph.ZONES[zone][1 if self.s.lang == "kk" else 0]
            if d["free"]:
                out.append(self.t(f"{who}доставка {z} бесплатная.", f"{who}{z} жеткізу тегін."))
            else:
                out.append(self.t(f"{who}доставка {z} бесплатная от {money(d['threshold'])}, не хватает {money(d['gap'])}; сейчас курьер от {money(d['fee_from'])}, точную цену назовёт оператор.",
                                  f"{who}{z} {money(d['threshold'])} бастап жеткізу тегін, {money(d['gap'])} жетпейді; қазір курьер {money(d['fee_from'])} бастап, нақты бағасын оператор айтады."))
        text = " ".join(out)
        return text[:1].upper() + text[1:]

    def _cart_text(self) -> str:
        q = self.p.quote(self.s.cart, self.s.checkout.method, self.s.checkout.zone)
        b = self._limit(self.s.cart)
        text = self.t(f"В корзине {q['count']} поз. на {money(q['subtotal'])}.", f"Себетте {q['count']} атау, {money(q['subtotal'])}.") + " " + \
            ("" if self.s.checkout.method == "pickup" else self._delivery_hint(self.s.cart))
        return text + (" " + self._over_text(b) if b["over"] else "")

    def _set_or_summary(self) -> dict:
        return self._summary() if self.s.cart else self._sets(self._request())

    def dish_view(self, d: Dish) -> dict:
        st = self.av.status(d.restaurant, self.now)
        return {"id": d.id, "name": d.name, "restaurant": d.restaurant, "category": d.category, "price": d.price, "old_price": d.old_price,
                "portion": d.portion, "weight_g": d.weight_g, "volume_ml": d.volume_ml, "description": d.description, "composition": d.composition,
                "heat": d.heat, "spiciness_note": d.spiciness_note, "kind": d.kind, "tags": sorted(d.tags), "proteins": list(d.proteins),
                "allergens": sorted(d.allergens), "serves": d.serves, "serves_source": d.serves_source, "issue": d.issue, "issue_level": d.issue_level,
                "limit": self._limit_warning(d).strip(), "open": st["open"], "available_now": st["delivery_now"] or st["pickup_now"]}

    def _dishes(self, dishes: list[Dish]) -> dict:
        return {"type": "dishes", "items": [self.dish_view(d) for d in dishes]}

    def _sets(self, r: Request) -> dict:
        s = self.s
        out = []
        for i, o in enumerate(s.draft):
            rests = list(dict.fromkeys(self.c.dishes[x].restaurant for x in o["lines"]))
            first = self.c.restaurants[rests[0]]
            q = self.p.quote(o["lines"], s.checkout.method, s.checkout.zone)
            b, people = self._limit(o["lines"]), s.people
            if o.get("addon"):                                   # добавка к корзине: остаток и курьер считаем по всему заказу
                q = {**self.p.quote(self._plus(o["lines"]), s.checkout.method, s.checkout.zone), "subtotal": q["subtotal"]}
                b, people = {**self._limit(self._plus(o["lines"])), "with_delivery": None}, o["addon"]
            st = self.av.status(rests[0], self.now)
            e = st["earliest_pickup"] if s.checkout.method == "pickup" else st["earliest_delivery"]
            out.append({"index": i, "restaurants": rests, "cuisine": ph.cuisine(first.cuisine, s.lang), "address": first.branches[0].address,
                        "lines": [{**self.dish_view(self.c.dishes[x]), "qty": n, "sum": self.c.dishes[x].price * n} for x, n in o["lines"].items()],
                        "total": q["subtotal"], "budget": r.budget, "left": b["left"] if r.budget else None, "basis": b["basis"], "with_delivery": b["with_delivery"], "people": people, "quote": q,
                        "service": self.rec.service(rests[0], Request(method=s.checkout.method), self.now), "earliest": ph.when(e, self.now, s.lang) if e else None})
        return {"type": "sets", "options": out}

    def restaurants_block(self) -> dict:
        items = []
        for n, r in self.c.restaurants.items():
            st = self.av.status(n, self.now)
            items.append({"name": n, "cuisine": ph.cuisine(r.cuisine, self.s.lang), "positions": r.positions,
                          "branches": [{"address": b.address, "opens": b.opens, "closes": b.closes} for b in r.branches], "open": st["open"],
                          "delivery_now": st["delivery_now"], "earliest_delivery": ph.when(st["earliest_delivery"], self.now, self.s.lang)})
        return {"type": "restaurants", "items": items}

    def order_view(self) -> dict:
        s, c = self.s, self.s.checkout
        at = datetime.fromisoformat(c.time) if c.time else None
        i = 1 if s.lang == "kk" else 0
        return {"quote": self.p.quote(s.cart, c.method, c.zone), "method": c.method, "zone": c.zone, "address": c.address, "time": c.time,
                "time_text": ph.when(at, self.now, s.lang) if at else None, "payment": c.payment, "payment_text": ph.PAYMENTS[c.payment][i] if c.payment else None,
                "pickup_addresses": [{"restaurant": n, "address": self.av.branch_for(n, "pickup", self.now, at)} for n in self._bound()] if c.method == "pickup" and at else [],
                "people": s.people, "limit": self._limit(s.cart), "notes": list(s.notes)}

    def _summary(self) -> dict:
        return {"type": "summary", **self.order_view()}
