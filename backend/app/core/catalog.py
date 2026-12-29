"""Menu Service: меню, рестораны и поиск. Единственный источник блюд и цен для всей системы."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .tags import ALLERGENS
from .textnorm import KK_SUFFIX, edit_distance, fold, stem, stems_match, tokens

MEAL_KINDS = {"main", "kids", "group", "combo", "breakfast", "soup"}


@dataclass(frozen=True)
class Branch:
    address: str
    opens: str
    closes: str


@dataclass(frozen=True)
class Restaurant:
    name: str
    cuisine: str
    branches: tuple[Branch, ...]
    positions: int


@dataclass(frozen=True)
class Dish:
    """Блюдо: поля организаторов + обоснованные признаки из enrichment.json."""
    id: str
    restaurant: str
    category: str
    name: str
    price: int
    old_price: int | None
    portion: str
    weight_g: int | None
    volume_ml: int | None
    composition: str
    description: str
    spicy: bool
    spiciness_note: str
    # --- слой обогащения ---
    kind: str
    meal: bool
    serves: int
    serves_source: str
    serves_confidence: float
    tags: frozenset[str]
    cuisines: frozenset[str]
    proteins: tuple[str, ...]
    allergens: frozenset[str]
    vegetarian: str           # no | likely | yes | unknown
    heat: str                 # hot | garnish | tangy | mild
    issue_level: str = ""     # conflict | note | ""
    issue: str = ""
    duplicate_of: str = ""
    stems: frozenset[str] = field(default_factory=frozenset, compare=False)
    text: str = field(default="", compare=False)

    @property
    def conflict(self) -> bool:
        return self.issue_level == "conflict"

    @property
    def has_composition(self) -> bool:
        return bool(self.description.strip() or self.composition.strip())


# Как гости называют рестораны. Порядок важен: «Afsona Family» раньше «AFSONA».
RESTAURANT_ALIASES: list[tuple[str, str]] = [
    ("Afsona Family", r"\b(afsona|афсон[аыеу]?)[ -]*(family|фэмили|фемили|фамили|семейн\w*)\w*"),
    ("AFSONA", r"\bafsona\w*|\bафсон\w*"),
    ("Taksim Fast Food", r"\btaksim( fast ?food)?\w*|\bтаксим\w*( фаст ?фуд\w*)?"),
    ("Wok Point", r"\bwok ?point\w*|\bвок ?[пp]о[йи]нт\w*"),
    ("Friday", r"\bfriday\w*|\bфра[йи]де[йия]\w*"),
    ("NAN Cakes&Bakes", r"\bnan( ?cakes?( ?(&|and|энд)? ?bakes?)?)?\b|\bнан (кейкс|кекс|кафе|пекарн)\w*|\b(из|в|от) нана?\b|\bнаннан\b"),
    ("Sarqyt", r"\bsarqyt\w*|\bsarkyt\w*|\bсар[кқ][ыи]т\w*"),
    ("Traveler's Coffee", r"\btravell?er'?s?( coffee)?\w*|\bтр[эеа]в[еэ]лл?ер[сз]?\w*( ко(фе|фи)\w*)?"),
]


class Catalog:
    def __init__(self, db: dict, enrichment: dict):
        self.updated = db["updated"]
        self.notes = db["notes"]
        self.delivery_rules = db["delivery"]
        self.restaurants = {
            r["name"]: Restaurant(r["name"], r["cuisine"], tuple(Branch(b["address"], b["opens"], b["closes"]) for b in r["branches"]),
                                  r["positions"]) for r in db["restaurants"]}
        self.dishes = {m["id"]: self._dish(m, enrichment["items"][m["id"]]) for m in db["menu"]}
        self.by_restaurant: dict[str, list[Dish]] = {name: [] for name in self.restaurants}
        for d in self.dishes.values():
            if not d.duplicate_of:
                self.by_restaurant[d.restaurant].append(d)
        self.name_vocab: set[str] = set()
        self.text_vocab: set[str] = set()
        for d in self.dishes.values():
            self.name_vocab |= d.stems
            self.text_vocab |= {stem(t) for t in tokens(d.text) if len(t) > 2}

    @classmethod
    def load(cls, data_dir: Path) -> "Catalog":
        read = lambda n: json.loads((data_dir / n).read_text(encoding="utf-8"))  # noqa: E731
        return cls(read("MK_Family_menu_database.json"), read("enrichment.json"))

    @staticmethod
    def _dish(m: dict, e: dict) -> Dish:
        return Dish(
            id=m["id"], restaurant=m["restaurant"], category=m["category"], name=display_name(m["name"]), price=m["price_kzt"],
            old_price=m["old_price_kzt"], portion=m["portion"], weight_g=m["weight_g"], volume_ml=m["volume_ml"],
            composition=m["composition"], description=m["description"], spicy=m["spiciness"] == "острое",
            spiciness_note=m["spiciness_note"], kind=e["kind"]["value"], meal=e["meal"]["value"],
            serves=e["serves"]["value"], serves_source=e["serves"]["source"], serves_confidence=e["serves"]["confidence"],
            tags=frozenset(t["value"] for t in e["tags"]), cuisines=frozenset(e["cuisines"]["value"]),
            proteins=tuple(p["value"] for p in e["proteins"]), allergens=frozenset(a["value"] for a in e["allergens_mentioned"]),
            vegetarian=e["vegetarian"]["value"], heat=e["heat"]["value"],
            issue_level=e.get("issue", {}).get("level", ""), issue=e.get("issue", {}).get("message", ""),
            duplicate_of=e.get("duplicate_of", ""),
            stems=frozenset(stem(t) for t in tokens(_russian_name(m["name"])) if len(t) > 1),
            text=fold(f'{_russian_name(m["name"])} {m["composition"]} {m["description"]}'),
        )

    def all(self) -> list[Dish]:
        return [d for lst in self.by_restaurant.values() for d in lst]

    def get(self, dish_id: str) -> Dish | None:
        return self.dishes.get(dish_id)

    def mentions(self, dish: Dish, term: str) -> bool:
        """Упомянут ли ингредиент в названии, составе набора или описании."""
        if term in ALLERGENS:
            return term in dish.allergens
        t = stem(term) if "-" not in term else term
        root = t if len(t) >= 3 else term
        roots = next((g for g in SAME_PRODUCT if any(root.startswith(x) for x in g)), (root,))
        return any(re.search(r"\b" + re.escape(x), dish.text) for x in roots)

    def find_by_name(self, query: str, restaurants: list[str] | None = None, limit: int = 8) -> list[tuple[float, Dish]]:
        """Поиск по названию: доля совпавших слов запроса и названия, с учётом опечаток."""
        q = [stem(t) for t in tokens(query) if len(t) > 1 and t not in NAME_NOISE]
        if not q:
            return []
        found = []
        for d in self.all():
            if restaurants and d.restaurant not in restaurants:
                continue
            hit = sum(any(stems_match(a, b) for b in d.stems) for a in q)
            if not hit:
                continue
            cover_q = hit / len(q)
            cover_n = min(1.0, hit / max(1, len([s for s in d.stems if s not in NAME_NOISE])))
            found.append((0.65 * cover_q + 0.35 * cover_n, d))
        found.sort(key=lambda x: (-x[0], x[1].kind == "combo", x[1].conflict, x[1].price))
        return found[:limit]

    def known_stem(self, word: str) -> str | None:
        """Ближайшая основа из меню (в том числе с опечаткой) или None."""
        s = stem(word)
        if s in self.name_vocab or s in self.text_vocab:
            return s
        for v in self.name_vocab:
            if stems_match(s, v):
                return v
        if len(s) >= 4:
            for v in self.text_vocab:
                if v.startswith(s) or len(v) >= 4 and s.startswith(v) and len(s) - len(v) <= 2:
                    return v
        if len(s) >= 6:
            best = min(self.name_vocab, key=lambda v: edit_distance(s, v))
            if edit_distance(s, best) <= 1:
                return best
        bare = KK_SUFFIX.sub("", fold(word))
        return self.known_stem(bare) if bare != fold(word) and len(bare) >= 4 else None


# Один продукт под разными именами: «без помидоров» должно находить и томаты
SAME_PRODUCT = [("томат", "помидор", "черри"), ("кинз", "кориандр"), ("картоф", "картош", "фри"), ("свекл", "свекол", "свёкл"), ("паприк", "болгарск"), ("огур", "корнишон")]


def display_name(name: str) -> str:
    """Названия, набранные заглавными («АЛЯСКА»), показываем обычным регистром. Само название не меняется."""
    letters = [c for c in name if c.isalpha()]
    return name.capitalize() if len(letters) > 3 and all(c.isupper() for c in letters) else name


def quoted(d: "Dish") -> str:
    """Название в кавычках без двойных «ёлочек»."""
    return d.name if "«" in d.name else f"«{d.name}»"


def _russian_name(name: str) -> str:
    """Латинские названия дополняем русским написанием, чтобы они находились по запросу «чизбургер»."""
    for latin, ru in (("Cheeseburger", "чизбургер"), ("Chickenburger", "чикенбургер"), ("Coca-Cola", "кока-кола"), ("Chicken Unagi", "чикен унаги")):
        if latin in name:
            return f"{name} {ru}"
    return name


NAME_NOISE = {"с", "со", "и", "из", "на", "в", "по", "для", "wp", "tff", "гр", "мл", "л", "xo", "the", "сo"}
