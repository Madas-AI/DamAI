"""Состояние диалога. Хранится как JSON, поэтому переживает перезапуск и переносится между каналами."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field


@dataclass
class Checkout:
    active: bool = False
    method: str | None = None          # delivery | pickup
    zone: str | None = None            # city | suburb
    address: str | None = None
    time: str | None = None            # ISO, Asia/Aqtobe
    payment: str | None = None         # cash | kaspi | card (имитация)


@dataclass
class State:
    lang: str = "ru"
    people: int | None = None
    kids: int = 0                                         # сколько из них детей
    budget: int | None = None                             # общий лимит на всех
    per_person: int | None = None                         # если лимит назван на гостя: общий пересчитывается при смене людей
    no_budget: bool = False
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
    veg_guests: int = 0
    draft: list[dict] = field(default_factory=list)       # предложенные наборы: {"restaurant", "lines", "total"}
    shown: list[str] = field(default_factory=list)        # уже показанные блюда
    shown_sets: list[str] = field(default_factory=list)
    cart: dict[str, int] = field(default_factory=dict)    # порядок добавления важен для «последнего блюда»
    pending: str | None = None                            # какой вопрос задан гостю
    pending_data: dict = field(default_factory=dict)
    focus: str | None = None                              # блюдо, на которое гость согласился, но не назвал число людей
    asked: list[str] = field(default_factory=list)
    upsell: str = "new"                                   # new | offered | accepted | declined
    agreed: int = 0                                       # до какой суммы гость явно разрешил выйти за бюджет
    food_only: bool = False                               # лимит назван «без учёта доставки»
    checkout: Checkout = field(default_factory=Checkout)
    notes: list[str] = field(default_factory=list)        # вопросы для оператора
    now_override: str | None = None                       # время для проверки, задаётся в настройках
    orders: list[str] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_json(cls, raw: str) -> "State":
        d = json.loads(raw)
        d["checkout"] = Checkout(**d.get("checkout", {}))
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def add_note(self, note: str) -> None:
        if note not in self.notes:
            self.notes.append(note)
