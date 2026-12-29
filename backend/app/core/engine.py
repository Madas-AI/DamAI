"""Engine — единственная точка входа для всех каналов (веб, WhatsApp, превью в браузере)."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from . import clock
from .availability import Availability
from .catalog import Catalog
from .conversation import MAX_QTY, Conversation
from .nlu import Nlu
from .pricing import Pricing
from .recommend import Recommender
from .render import render_text
from .state import Checkout, State
from .storage import MemoryStore


class EngineError(ValueError):
    """Некорректный запрос канала: неизвестное блюдо, действие и т. п."""


class Engine:
    def __init__(self, data_dir: Path, sessions=None, orders=None, extractor=None, now=clock.now):
        store = MemoryStore()
        self.sessions, self.orders = sessions or store, orders or sessions or store
        self.catalog = Catalog.load(data_dir)
        self.pricing = Pricing(self.catalog)
        self.availability = Availability(self.catalog)
        self.recommender = Recommender(self.catalog, self.pricing, self.availability)
        self.nlu = extractor(self.catalog) if extractor else Nlu(self.catalog)
        self.talk = Conversation(self.catalog, self.pricing, self.availability, self.recommender, self.nlu, self.orders)
        self.clock = now

    # ------------------------------------------------------------- сессия
    def _load(self, sid: str, lang: str | None = None) -> tuple[State, datetime]:
        raw = self.sessions.load(sid)
        s = State.from_json(raw) if raw else State(lang=lang or "ru")
        now = datetime.fromisoformat(s.now_override).replace(tzinfo=clock.AQTOBE) if s.now_override else self.clock()
        self.talk.s, self.talk.now = s, now
        return s, now

    def _out(self, sid: str, s: State, reply: dict | None = None) -> dict:
        self.sessions.save(sid, s.to_json())
        out = {"session": self.session_view(s)}
        if reply is not None:
            out["reply"] = {**reply, "plain": render_text(reply, quick=False)}
        return out

    def session_view(self, s: State) -> dict:
        q = self.pricing.quote(s.cart, s.checkout.method, s.checkout.zone)
        return {"lang": s.lang, "people": s.people, "kids": s.kids, "budget": s.budget, "per_person": s.per_person, "spice": s.spice, "allergies": s.allergies, "cart": q, "limit": self.talk._limit(s.cart), "issues": self._issues(s), "method": s.checkout.method,
                "zone": s.checkout.zone, "suggestion": self._suggestion(s), "now_override": s.now_override, "now": self.talk.now.isoformat(), "orders": s.orders}

    def _issues(self, s: State) -> dict[str, dict]:
        """Позиции корзины, которые спорят с ограничениями гостя или которые нечем проверить."""
        r, out = self.talk._bare(), {}
        for i in s.cart:
            d = self.catalog.dishes[i]
            if self.recommender.violations(d, r):
                out[i] = {"level": "conflict", "text": self.talk._why_not(d)}
            elif self.recommender.unsure(d, r):
                out[i] = {"level": "unsure", "text": self.talk.t("Состав не расписан, проверит оператор.", "Құрамы жазылмаған, оператор тексереді.")}
        return out

    def _suggestion(self, s: State) -> dict | None:
        """Допродажа для панели корзины: та же логика и тот же отказ, что в чате."""
        if not s.cart or s.upsell in {"declined", "accepted"} or self.talk._bad(s.cart):
            return None
        found = self.recommender.upsell(s.cart, self.talk._request(), s.checkout.zone)
        return {"dish": self.talk.dish_view(found[0]), **found[1]} if found else None

    # ------------------------------------------------------------- действия каналов
    def chat(self, session_id: str, text: str, lang: str | None = None) -> dict:
        s, now = self._load(session_id, lang)
        if not text.strip():
            raise EngineError("empty_message")
        reply = self.talk.handle(s, text, now)
        return self._out(session_id, s, reply)

    def cart(self, session_id: str, op: str, dish_id: str | None = None, qty: int = 1, option: int = 0, lines: dict | None = None, lang: str | None = None) -> dict:
        s, _ = self._load(session_id, lang)
        s.lang = lang or s.lang
        if op in {"add", "set", "remove"} and (dish_id not in self.catalog.dishes):
            raise EngineError("unknown_dish")
        qty = max(0, min(MAX_QTY, int(qty)))
        reply = None
        if op in {"add", "set"} and qty > s.cart.get(dish_id, 0) * (op == "set") and self.talk._bad({dish_id: 1}):
            # кнопка проходит ту же проверку, что и текст: молча не добавляем
            reply = self.talk._refuse({dish_id: qty}) if dish_id not in s.cart else self.talk._cart_conflict(self.talk._bad(s.cart))
        elif op == "add":
            offer = self._suggestion(s)
            if offer and offer["dish"]["id"] == dish_id:         # согласился на допродажу в панели корзины
                s.upsell = "accepted"
                s.agreed = max(s.agreed, offer["new_total"]) if offer["over"] else s.agreed     # превышение показано рядом с кнопкой
                s.pending = None if s.pending == "upsell" else s.pending
            s.cart[dish_id] = min(MAX_QTY, s.cart.get(dish_id, 0) + qty)
        elif op == "set":
            s.cart[dish_id] = qty
        elif op == "remove":
            s.cart.pop(dish_id, None)
        elif op == "clear":
            s.cart.clear()
            s.checkout, s.upsell, s.pending, s.agreed = Checkout(), "new", None, 0
        elif op == "add_set":
            if lines:                                   # набор из старого сообщения: цены берём из базы, а не из запроса
                if any(i not in self.catalog.dishes for i in lines):
                    raise EngineError("unknown_dish")
                clean = {i: max(1, min(MAX_QTY, int(n))) for i, n in lines.items()}
                s.draft = [{"restaurant": self.catalog.dishes[next(iter(clean))].restaurant, "lines": clean, "total": self.pricing.total(clean)}]
                option = 0
            if not 0 <= option < len(s.draft):
                raise EngineError("unknown_option")
            reply = self.talk.adopt(option)
        elif op == "decline_suggestion":
            s.upsell = "declined"
            s.pending = None if s.pending == "upsell" else s.pending
        else:
            raise EngineError("unknown_op")
        s.cart = {i: n for i, n in s.cart.items() if n > 0}
        if op in {"add", "set"} and reply is None:
            self.talk._mark_unsure([dish_id] if dish_id in s.cart else [])
        if s.pending == "conflict" and s.pending_data.get("cart") and not self.talk._bad(s.cart):
            s.pending, s.pending_data = None, {}                  # спорную позицию убрали кнопкой
        if not s.cart:
            s.checkout.active = False
        return self._out(session_id, s, reply)

    def settings(self, session_id: str, lang: str | None = None, zone: str | None = None, now_override: str | None = None, reset_time: bool = False) -> dict:
        s, _ = self._load(session_id, lang)
        s.lang = lang or s.lang
        if zone in {"city", "suburb"}:
            s.checkout.zone = zone
        if now_override:
            s.now_override = datetime.fromisoformat(now_override).replace(tzinfo=None).isoformat()
            s.checkout.time = None
        if reset_time:
            s.now_override = s.checkout.time = None
        self._load_now(s)
        return self._out(session_id, s)

    def _load_now(self, s: State) -> None:
        self.talk.now = datetime.fromisoformat(s.now_override).replace(tzinfo=clock.AQTOBE) if s.now_override else self.clock()

    def session(self, session_id: str, lang: str | None = None) -> dict:
        s, _ = self._load(session_id, lang)
        return {"session": self.session_view(s)}

    def reset(self, session_id: str, lang: str | None = None) -> dict:
        """Новый диалог: стираем контекст, оставляем язык и время для проверки."""
        s, _ = self._load(session_id, lang)
        return self._out(session_id, State(lang=lang or s.lang, now_override=s.now_override))

    def restaurants(self, session_id: str = "", lang: str | None = None) -> dict:
        s, _ = self._load(session_id, lang)
        s.lang = lang or s.lang
        return self.talk.restaurants_block()

    def menu(self, session_id: str = "", restaurant: str | None = None, ids: list[str] | None = None, lang: str | None = None) -> dict:
        self._load(session_id, lang)
        if restaurant is not None and restaurant not in self.catalog.restaurants:
            raise EngineError("unknown_restaurant")
        dishes = [self.catalog.dishes[i] for i in ids if i in self.catalog.dishes] if ids is not None else self.catalog.by_restaurant[restaurant] if restaurant else self.catalog.all()
        return {"items": [self.talk.dish_view(d) for d in dishes]}

    def call(self, name: str, payload: dict) -> dict:
        """Вызов по имени: так к ядру обращаются HTTP-слой и превью в браузере."""
        if name not in {"chat", "cart", "settings", "session", "reset", "restaurants", "menu"}:
            raise EngineError("unknown_call")
        return getattr(self, name)(**payload)

    def call_json(self, name: str, payload: str) -> str:
        try:
            return json.dumps({"ok": True, "data": self.call(name, json.loads(payload))}, ensure_ascii=False)
        except EngineError as e:
            return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)
