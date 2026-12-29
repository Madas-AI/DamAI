"""Recommendation Engine: подбор ресторана и набора блюд перебором под бюджет, число людей и ограничения."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import datetime
from itertools import combinations

from .availability import Availability
from .catalog import Catalog, Dish
from .pricing import Pricing
from .tags import CUISINES, FOOD_TAGS, PROTEINS

# Теги, которые сами по себе не обед: по ним показываем карточки, а не набор на человека
NON_MEAL_TAGS = {"drink", "tea", "coffee", "dessert", "cake", "bread", "salad", "fries"}
SNACK_TAGS = {"samsa", "cheburek", "nuggets"}
# Обычный порядок ресторанов, когда гость ничего не уточнил: шире выбор обедов — выше
DEFAULT_ORDER = ["AFSONA", "Wok Point", "Taksim Fast Food", "Afsona Family", "Traveler's Coffee", "Friday", "NAN Cakes&Bakes", "Sarqyt"]


# Чем ресторан силён по собственному меню: такие блюда идут первыми, если гость не попросил другого
SIGNATURE = {
    "AFSONA": {"plov", "lagman", "manty", "kebab"}, "Afsona Family": {"plov", "lagman", "manty", "beshbarmak"},
    "Wok Point": {"noodles", "friedrice", "ramen"}, "Taksim Fast Food": {"doner", "durum", "pide"},
    "Sarqyt": {"beshbarmak", "kuyrdak"}, "Friday": {"schnitzel", "kebab", "burger"},
    "NAN Cakes&Bakes": {"pizza", "burger", "bowl"}, "Traveler's Coffee": {"pasta", "burger", "bowl", "noodles"},
}


@dataclass
class Request:
    people: int = 1
    kids: int = 0                                        # столько порций из people берём из детского меню
    budget: int | None = None
    spice: str | None = None
    restaurants: list[str] = field(default_factory=list)
    cuisines: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    proteins: list[str] = field(default_factory=list)
    ingredients: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    allergies: list[str] = field(default_factory=list)
    diets: list[str] = field(default_factory=list)
    mood: str | None = None
    method: str | None = None
    zone: str | None = None
    food_only: bool = False                              # лимит без доставки
    at: datetime | None = None
    price_cap: int | None = None
    price_goal: int | None = None
    avoid: set[str] = field(default_factory=set)         # уже показанные блюда
    avoid_sets: set[str] = field(default_factory=set)


@dataclass
class Option:
    restaurant: str
    lines: dict[str, int]
    total: int
    score: float
    serves: int
    note: str = ""

    @property
    def key(self) -> str:
        return "+".join(f"{i}x{q}" for i, q in sorted(self.lines.items()))


class Recommender:
    def __init__(self, catalog: Catalog, pricing: Pricing, availability: Availability):
        self.c, self.pricing, self.av = catalog, pricing, availability

    # ---------------------------------------------------------------- деньги
    def cost(self, lines: dict[str, int], method: str | None = None, zone: str | None = None) -> int:
        return self.pricing.spent(lines, method, zone)

    def _cost(self, lines: dict[str, int], r: Request) -> int:
        """Сумма, которую сравниваем с лимитом: с курьером, если выбрана доставка."""
        return self.pricing.total(lines) if r.food_only else self.pricing.spent(lines, r.method, r.zone)

    # ---------------------------------------------------------------- фильтры
    def violations(self, d: Dish, r: Request) -> list[str]:
        """Какие ограничения гостя блюдо явно нарушает по данным меню. Одна проверка для всех путей в корзину."""
        out = []
        for term in dict.fromkeys(r.allergies + r.exclude):
            if term[4:] in d.tags if term.startswith("tag:") else term in d.proteins or self.c.mentions(d, term):
                out.append(term)
        if {"vegetarian", "vegan"} & set(r.diets) and d.vegetarian == "no":
            out.append("meat")
        elif "vegan" in r.diets and d.allergens & {"dairy", "egg", "honey", "fish", "seafood"}:
            out.append("vegan")
        if r.spice == "none" and d.spicy:
            out.append("spicy")
        return out

    def unsure(self, d: Dish, r: Request) -> bool:
        """Нарушения не видно, но и проверить нельзя: состава нет, это набор или описание относится к другому блюду."""
        if r.allergies or r.exclude:
            if d.conflict or d.kind == "combo" or not d.has_composition and d.kind != "drink":
                return True                              # у набора расписаны блюда, но не их ингредиенты
            if d.vegetarian == "no" and not d.proteins and set(r.allergies + r.exclude) & set(PROTEINS):
                return True                              # мясо есть, но какое — не сказано
        return bool({"vegetarian", "vegan"} & set(r.diets)) and (d.conflict or d.vegetarian not in {"yes", "likely", "no"})

    def allowed(self, d: Dish, r: Request) -> bool:
        """Можно ли предлагать самим. Неизвестный состав при ограничениях = не предлагаем."""
        return not (d.conflict or d.duplicate_of or self.violations(d, r) or self.unsure(d, r))

    def matches(self, d: Dish, r: Request) -> bool:
        """Совпадение с предметом запроса: блюдо, белок, ингредиент, кухня."""
        if r.tags and not set(r.tags) & d.tags:
            return False
        if r.proteins and not set(r.proteins) & set(d.proteins):
            return False
        if r.ingredients and not all(self.c.mentions(d, i) for i in r.ingredients):
            return False
        if r.cuisines and not set(r.cuisines) & d.cuisines:
            return False
        if "kids" in r.diets and d.kind != "kids":
            return False
        if r.mood == "light" and not (d.kind == "salad" or d.kind == "soup" and not d.meal or "bowl" in d.tags):
            return False
        if r.mood == "warm" and not (d.kind == "soup" or d.tags & {"ramen", "lagman", "soup", "tomyam"}):
            return False
        if r.mood == "meat" and not (d.proteins and d.proteins[0] not in {"рыба", "морепродукты"} and d.kind in {"main", "group", "combo"}):
            return False
        if r.mood == "snack" and not (d.kind in {"snack", "pastry"} or d.tags & {"samsa", "burger", "durum", "doner"}):
            return False
        return True

    def is_unit(self, d: Dish, r: Request) -> bool:
        """Годится ли блюдо как «еда для человека». Соус или вода обедом не считаются."""
        if d.kind == "kids":
            return "kids" in r.diets
        if d.kind == "breakfast" and "breakfast" not in r.tags and not set(r.tags) & d.tags - {"breakfast"}:
            hour = r.at.hour if r.at else 13
            return d.meal and 7 <= hour < 11
        if d.meal:
            return True
        wanted = set(r.tags) & d.tags
        if d.kind == "soup":
            return bool(wanted) or r.mood in {"light", "warm"}
        if d.kind == "salad":
            return bool(wanted) or r.mood == "light"
        if d.kind == "breakfast":
            return "breakfast" in r.tags
        return bool(wanted & SNACK_TAGS) or r.mood == "snack" and d.kind in {"snack", "pastry"}

    # ---------------------------------------------------------------- доступность
    def service(self, name: str, r: Request, now: datetime) -> str:
        """now — успеваем в ближайший час; pickup — только самовывоз; later — закрыто или уже не успеть."""
        if r.at:
            if self.av.check(name, r.method or "delivery", now, r.at).ok:
                return "now"
            return "pickup" if not r.method and self.av.check(name, "pickup", now, r.at).ok else "later"
        st = self.av.status(name, now)
        if r.method == "pickup":
            return "now" if st["pickup_now"] else "later"
        if st["delivery_now"]:
            return "now"
        return "pickup" if st["pickup_now"] and r.method != "delivery" else "later"

    def rank_restaurants(self, r: Request, now: datetime) -> list[str]:
        """Сначала те, кто реально успеет, затем по соответствию кухне."""
        if r.restaurants:
            base = list(r.restaurants)
        elif r.cuisines:
            base = []
            for c in r.cuisines:
                base += [x for x in CUISINES[c]["rest"] if x not in base]
        else:
            base = list(DEFAULT_ORDER)
            if r.tags or r.proteins or r.ingredients or r.mood or r.diets:
                hits = {n: sum(1 for d in self.c.by_restaurant[n] if self.is_unit(d, r) and self.matches(d, r) and self.allowed(d, r)) for n in base}
                base = sorted((n for n in base if hits[n]), key=lambda n: -min(hits[n], 6) + 0.1 * DEFAULT_ORDER.index(n))
        order = {"now": 0, "pickup": 1, "later": 2}
        return sorted(base, key=lambda n: order[self.service(n, r, now)])

    # ---------------------------------------------------------------- оценка блюда
    def quality(self, d: Dish, r: Request) -> float:
        s = 0.0
        s += 0.06 if d.description else -0.08
        s -= {"garnish": 0.05, "tangy": 0.03}.get(d.heat, 0) * (2 if r.spice == "none" else 1)
        if r.spice == "hot":
            s += 0.5 if d.spicy else -0.2
        elif d.spicy:
            s -= 0.05
        s -= 0.12 if d.issue_level == "note" else 0
        if d.weight_g and d.weight_g < 200 and d.kind == "main":
            s -= 0.2
        if r.mood == "hearty" and d.weight_g:
            s += 0.15 if d.weight_g >= 400 else -0.1
        if d.kind == "soup" and "soup" not in r.tags and not d.meal:
            s -= 0.1
        s += 0.2 if not r.tags and d.tags & SIGNATURE[d.restaurant] else 0
        s -= 0.45 if d.id in r.avoid else 0
        return s

    def units(self, name: str, r: Request) -> list[Dish]:
        return [d for d in self.c.by_restaurant[name] if self.is_unit(d, r) and self.matches(d, r) and self.allowed(d, r)]

    def kids_pool(self, name: str, r: Request) -> list[Dish]:
        """Детское меню ресторана с учётом ограничений. Предмет запроса («плов») на него не распространяется."""
        return [d for d in self.c.by_restaurant[name] if d.kind == "kids" and self.allowed(d, r) and not (r.spice == "none" and d.heat == "tangy")]

    def _adults(self, r: Request, **kw) -> Request:
        return Request(**{**r.__dict__, "people": r.people - r.kids, "kids": 0, **kw})

    def _cheapest_mixed(self, r: Request, names: list[str]) -> Option | None:
        """То же для компании с детьми: взрослым обычные порции, детям детские, всё из одного ресторана."""
        best, low = None, 0
        for n in names:
            grown = self.cheapest(self._adults(r, budget=None), [n])
            pool = self.kids_pool(n, r)
            if not grown or not pool:
                continue
            kid = min(pool, key=lambda d: (d.price, d.id))
            lines = {**grown.lines, kid.id: r.kids}
            cost = self._cost(lines, r)
            if best is None or cost < low:
                best, low = Option(n, lines, self.pricing.total(lines), 0, r.people), cost
        return best

    def cheapest(self, r: Request, names: list[str]) -> Option | None:
        """Самый недорогой способ накормить всех: по одной порции на человека или большое блюдо. С учётом доставки, если она выбрана."""
        if r.kids:
            return self._cheapest_mixed(r, names)
        best, low = None, 0
        for n in names:
            for d in self.units(n, r):
                qty = math.ceil(r.people / d.serves)
                total, cost = d.price * qty, self._cost({d.id: qty}, r)
                if best is None or (cost, d.kind == "soup") < (low, False):
                    best, low = Option(n, {d.id: qty}, total, 0, r.people), cost
        return best

    # ---------------------------------------------------------------- сборка набора
    def _compose_mixed(self, name: str, r: Request) -> list[Option]:
        """Компания с детьми: сочетаем варианты для взрослых с одним-двумя детскими блюдами, лимит проверяем на весь заказ."""
        pool = sorted(self.kids_pool(name, r), key=lambda d: (d.price, d.id))[:8]
        if not pool:
            return []
        cap = min(x for x in (r.budget, r.price_cap, 10 ** 9) if x is not None)
        typical = pool[len(pool) // 2].price * r.kids
        grown_units = sorted(d.price for d in self.units(name, r) if d.serves == 1) or [0]
        middle = grown_units[len(grown_units) // 2] * (r.people - r.kids)
        goal = r.price_goal or (min(cap * 0.84, (middle + typical) * 1.9) if cap < 10 ** 9 else (middle + typical) * 0.95)
        grown = self.compose(name, self._adults(r, budget=None, price_cap=None, avoid_sets=set(), price_goal=max(int(goal - typical), 500)), share=False)
        grown = list({o.key: o for o in grown[:40] + sorted(grown, key=lambda o: o.total)[:10]}.values())
        out: dict[str, Option] = {}
        for k in (1, 2) if r.kids > 1 else (1,):
            for combo in combinations(pool, k):
                q, extra = divmod(r.kids, k)
                small = {d.id: q + (1 if i < extra else 0) for i, d in enumerate(combo)}
                liked = sum(self.quality(d, r) for d in combo) / k + (0.1 if k > 1 else 0)
                for g in grown:
                    lines = {**g.lines, **small}
                    if self._cost(lines, r) > cap:
                        continue
                    total = self.pricing.total(lines)
                    o = Option(name, lines, total, round(g.score + liked - min(1.5, abs(total - goal) / max(goal, 1)) * 0.9, 4), g.serves + r.kids, g.note)
                    if o.key in r.avoid_sets:
                        o.score -= 1.0
                    out[o.key] = o
        options = sorted(out.values(), key=lambda o: (-o.score, o.total, o.key))
        for o in options[:3]:
            if r.people >= 5 and not r.price_cap:
                self._share(o, r, cap)
        return options

    def compose(self, name: str, r: Request, share: bool = True) -> list[Option]:
        if r.kids:
            return self._compose_mixed(name, r)
        n = max(1, r.people)
        cap = min(x for x in (r.budget, r.price_cap, 10 ** 9) if x is not None)
        units = self.units(name, r)
        singles = [d for d in units if d.serves == 1]
        if not units:
            return []
        prices = sorted(d.price for d in singles) or [u.price // u.serves for u in units]
        median = prices[len(prices) // 2]
        company = n >= 5
        goal = r.price_goal or (min(cap * (0.72 if company else 0.84), n * median * 1.9) if cap < 10 ** 9 else n * median * 0.95)
        out: dict[str, Option] = {}

        def push(lines: dict[str, int], base: float, serves: int, note: str = "") -> None:
            total = self.pricing.total(lines)
            if self._cost(lines, r) > cap:
                return
            dishes = [self.c.dishes[i] for i in lines]
            score = base + sum(self.quality(d, r) for d in dishes) / len(dishes)
            score -= min(1.5, abs(total - goal) / max(goal, 1)) * 0.9
            prot = {d.proteins[0] for d in dishes if d.proteins}
            types = {min(d.tags) if d.tags else d.category for d in dishes}
            if n > 1:
                score += 0.13 * min(len(prot) - 1, 2) + 0.13 * min(len(types) - 1, 2) if len(dishes) > 1 else -0.18 if n < 4 else -0.4
            if r.tags and all(set(r.tags) & d.tags for d in dishes):
                score += 0.1
            o = Option(name, dict(lines), total, round(score, 4), serves, note)
            if o.key in r.avoid_sets:
                o.score -= 1.0
            if o.key not in out or out[o.key].score < o.score:
                out[o.key] = o

        # А. Отдельные порции: k разных блюд, порции распределены поровну
        k_max = min(n, 2 if n <= 3 else 3 if n <= 8 else 4)
        per = goal / n
        pool = sorted(singles, key=lambda d: (-self.quality(d, r) + abs(d.price - per) / max(per, 1) * 0.7, d.price, d.id))[:12]
        cheap = sorted(singles, key=lambda d: (d.price, d.id))[:4]
        pool = list(dict.fromkeys(pool + cheap))
        for k in range(1, k_max + 1):
            for combo in combinations(pool, k):
                q, extra = divmod(n, k)
                ordered = sorted(combo, key=lambda d: d.price)
                push({d.id: q + (1 if i < extra else 0) for i, d in enumerate(ordered)}, 0.0, n)
        # Б. Готовые комбо
        for d in units:
            if d.kind == "combo" and n % d.serves == 0 and d.serves <= n:
                push({d.id: n // d.serves}, 0.05, n)
        # В. Большие блюда на компанию плюс порции остальным
        for d in units:
            if d.kind in {"group"} and d.serves >= 2 and n >= 2:
                q = n // d.serves
                rest = n - q * d.serves
                if q == 0 and d.serves <= n + 1:
                    push({d.id: 1}, 0.08, d.serves, "group")
                elif q and rest == 0:
                    push({d.id: q}, 0.08, n, "group")
                elif q:
                    for s in pool[:6]:
                        push({d.id: q, s.id: rest}, 0.06, n, "group")
        options = sorted(out.values(), key=lambda o: (-o.score, o.total, o.key))
        for o in options[:3]:
            if share and company and not r.price_cap:
                self._share(o, r, cap)
        return options

    def _share(self, o: Option, r: Request, cap: int) -> None:
        """Компании добавляем общее: напитки литрами и салат, если весь заказ с доставкой помещается в бюджет."""
        items = [d for d in self.c.by_restaurant[o.restaurant] if self.allowed(d, r)]
        room = cap if cap < 10 ** 9 else int(o.total * 1.35)

        def add(cands: list[Dish], qty: int) -> None:
            for d in cands:
                for q in range(qty, max(0, qty // 2 - 1), -1):
                    if q and self._cost({**o.lines, d.id: o.lines.get(d.id, 0) + q}, r) <= room:
                        o.lines[d.id] = o.lines.get(d.id, 0) + q
                        o.total += d.price * q
                        return
        drinks = sorted((d for d in items if d.kind == "drink" and (d.volume_ml or 0) >= 800 and "dairy" not in d.allergens), key=lambda d: d.price)
        if not drinks:
            drinks = sorted((d for d in items if d.kind == "drink" and d.price > 600 and (d.volume_ml or 0) >= 400), key=lambda d: d.price)
            add(drinks[:3], r.people)
        else:
            add(drinks[:3], math.ceil(r.people / 4))
        add(sorted((d for d in items if d.kind == "salad" and not d.spicy), key=lambda d: d.price)[:3], math.ceil(r.people / 4))

    # ---------------------------------------------------------------- итоговая выдача
    def recommend(self, r: Request, now: datetime, limit: int = 2) -> tuple[list[Option], dict[str, str]]:
        """Варианты из одного-двух ресторанов. Закрытые попадают, только если открытых подходящих нет."""
        names = self.rank_restaurants(r, now)
        service = {n: self.service(n, r, now) for n in names}
        best: list[Option] = []
        for level in ("now", "pickup", "later"):
            group = [n for n in names if service[n] == level]
            for idx, n in enumerate(group):
                opts = self.compose(n, r)
                if opts:
                    o = opts[0]
                    o.score -= idx * (0.12 if r.cuisines or r.restaurants else 0.03)
                    best.append(o)
                    if len(group) == 1 or r.restaurants and len(r.restaurants) == 1:
                        alt = next((x for x in opts[1:] if len(set(x.lines) & set(o.lines)) * 2 <= max(1, len(o.lines)) - (len(o.lines) == 1)), None)
                        if alt:
                            alt.score -= 0.3
                            best.append(alt)
            if best:
                break
        best.sort(key=lambda o: -o.score)
        return best[:limit], service

    def ensure_vegetarian(self, o: Option, r: Request, guests: int) -> bool:
        """Если часть компании не ест мясо, меняем столько же порций на блюда без упоминания мяса."""
        ok = {"yes", "likely"}
        have = sum(q for i, q in o.lines.items() if (d := self.c.dishes[i]).meal and d.vegetarian in ok)
        need = guests - have
        r2 = Request(**{**r.__dict__, "tags": [], "proteins": [], "ingredients": [], "cuisines": [], "mood": None})
        veg = [d for d in self.units(o.restaurant, r2) if d.vegetarian in ok and d.serves == 1]
        while need > 0 and veg:
            donors = [i for i in o.lines if not (r.kids and self.c.dishes[i].kind == "kids") and self.c.dishes[i].meal and self.c.dishes[i].vegetarian not in ok and self.c.dishes[i].serves == 1]
            if not donors:
                return False
            i = max(donors, key=lambda x: o.lines[x])
            new = min(veg, key=lambda d: abs(d.price - self.c.dishes[i].price))


            def swapped(x: Dish) -> dict[str, int]:
                lines = {k: q - (k == i) for k, q in o.lines.items() if q - (k == i)}
                return {**lines, x.id: lines.get(x.id, 0) + 1}
            if r.budget and self._cost(swapped(new), r) > r.budget:
                new = min(veg, key=lambda d: d.price)
                if self._cost(swapped(new), r) > r.budget:
                    return False
            changed = swapped(new)
            o.lines.clear()
            o.lines.update(changed)
            o.total = self.pricing.total(o.lines)
            need -= 1
        return need <= 0

    # ---------------------------------------------------------------- отдельные блюда
    def cards(self, r: Request, now: datetime, limit: int = 5, names: list[str] | None = None) -> list[Dish]:
        """Карточки по запросу «есть лагман?», «какие десерты?»."""
        pool = [d for n in (names or r.restaurants or list(self.c.by_restaurant)) for d in self.c.by_restaurant[n]
                if self.matches(d, r) and (self.allowed(d, r) or d.conflict and not (r.allergies or r.exclude or r.diets)) and d.kind != "sauce"]
        if r.budget:
            pool = [d for d in pool if self._cost({d.id: 1}, r) <= r.budget]
        level = {"now": 0, "pickup": 1, "later": 2}
        rank = {n: (level[self.service(n, r, now)], CUISINES[r.cuisines[0]]["rest"].index(n) if r.cuisines and n in CUISINES[r.cuisines[0]]["rest"] else 9)
                for n in self.c.by_restaurant}
        pool.sort(key=lambda d: (rank[d.restaurant], d.id in r.avoid, d.conflict, d.kind in {"combo", "group"} and r.people == 1, -self.quality(d, r), d.price))
        # чередуем рестораны, чтобы гость увидел выбор
        out: list[Dish] = []
        seen: dict[str, int] = {}
        for cap in (2, 99):
            for d in pool:
                if d not in out and seen.get(d.restaurant, 0) < cap and len(out) < limit:
                    out.append(d)
                    seen[d.restaurant] = seen.get(d.restaurant, 0) + 1
        return out

    # ---------------------------------------------------------------- допродажа
    PAIRS = [   # к чему -> что ищем в том же ресторане, по порядку
        ({"plov", "lagman", "manty", "samsa", "beshbarmak", "kuyrdak"}, ["tea", r"айран", r"компот", r"морс"]),
        ({"doner", "durum", "kebab", "pide"}, [r"айран", r"кола", r"компот"]),
        ({"burger", "pizza", "nuggets", "fries", "schnitzel"}, [r"кола", r"фри", r"лимонад", r"морс"]),
        ({"ramen", "noodles", "tomyam", "friedrice", "rolls"}, [r"фьюз", "tea", r"кола", r"сок"]),
        ({"breakfast"}, ["coffee", "tea", r"сок"]),
        ({"dessert"}, ["coffee", "tea"]),
        ({"coffee", "tea"}, ["dessert"]),
        ({"pasta", "bowl", "steak", "soup"}, ["tea", r"лимонад", r"морс", "dessert"]),
    ]

    def upsell(self, lines: dict[str, int], r: Request, zone: str | None) -> tuple[Dish, dict] | None:
        """Одна позиция из того же ресторана. Выход за бюджет — только ради бесплатной доставки и с явной пометкой."""
        if not lines:
            return None
        chosen = [self.c.dishes[i] for i in lines]
        by_rest: dict[str, int] = {}
        for d in chosen:
            by_rest[d.restaurant] = by_rest.get(d.restaurant, 0) + d.price * lines[d.id]
        rest = max(by_rest, key=lambda n: by_rest[n])
        r2 = Request(**{**r.__dict__, "tags": [], "proteins": [], "ingredients": [], "cuisines": [], "mood": None,
                        "diets": [x for x in r.diets if x != "kids"]})
        extras = [d for d in self.c.by_restaurant[rest] if d.kind in {"drink", "hot_drink", "dessert", "salad", "side", "bread"}
                  and d.id not in lines and d.price >= 350 and self.allowed(d, r2) and (d.kind != "salad" or not d.spicy)]
        if not extras:
            return None
        has_drink = any(d.kind in {"drink", "hot_drink"} or d.kind == "combo" for d in chosen)
        tags = set().union(*(d.tags for d in chosen))
        order: list[Dish] = []
        for keys, wants in self.PAIRS:
            if keys & tags:
                for w in wants:
                    hit = [d for d in extras if (w in d.tags if w in FOOD_TAGS else w in d.name.lower())]
                    if has_drink:
                        hit = [d for d in hit if d.kind not in {"drink", "hot_drink"}]
                    order += sorted(hit, key=lambda d: d.price)
        rank_kind = {"drink": 0, "hot_drink": 1, "dessert": 2, "salad": 3, "side": 4, "bread": 5}
        order += sorted((d for d in extras if not (has_drink and d.kind in {"drink", "hot_drink"}) and not re.search(r"вода|бонаква|боржоми|aqua", d.name.lower())),
                        key=lambda d: (rank_kind[d.kind], d.price))
        order = list(dict.fromkeys(order))
        gap = self.pricing.delivery(by_rest[rest], zone or "city")["gap"] if r.method != "pickup" else 0
        before = self._cost(lines, r)

        def after(d: Dish) -> int:
            """Полная стоимость с добавкой: из-за бесплатной доставки она бывает ниже, чем без неё."""
            return self._cost({**lines, d.id: 1}, r)

        def info(d: Dish, reason: str) -> tuple[Dish, dict]:
            q = self.pricing.quote({**lines, d.id: 1}, "delivery", zone or "city")
            return d, {"reason": reason, "new_total": after(d), "gap": gap, "over": max(0, after(d) - r.budget) if r.budget else 0, "saves": max(0, before - after(d)),
                       "with_delivery": None if r.method else q["total_from"], "exact": not (r.method == "delivery" and not q["exact"]) or r.food_only}

        if r.budget and before > r.budget and not gap:
            return None                                    # лимит уже превышен: допродажа неуместна
        fits = [d for d in order if r.budget is None or after(d) <= r.budget]
        if gap and gap <= 2500:
            closing = [d for d in fits if d.price >= gap]
            if closing:
                return info(min(closing, key=lambda d: (order.index(d) // 6, d.price)), "free_delivery")
            if r.budget:                               # чуть выше бюджета, но доставка станет бесплатной
                over = [d for d in order if d.price >= gap and after(d) <= r.budget * 1.12]
                if over:
                    return info(min(over, key=lambda d: (d.price, order.index(d))), "free_delivery_over")
        return info(fits[0], "pair") if fits else None
