"""Pricing Engine + Delivery Service. Все суммы считаются здесь, только целыми тенге и только по базе."""
from __future__ import annotations

from .catalog import Catalog

ZONES = ("city", "suburb")


class Pricing:
    def __init__(self, catalog: Catalog):
        self.catalog = catalog
        d = catalog.delivery_rules
        self.free_from = {"city": int(d["free_from_city_kzt"]), "suburb": int(d["free_from_suburb_kzt"])}
        self.courier_from = int(d["courier_from_kzt"])

    def spent(self, lines: dict[str, int], method: str | None = None, zone: str | None = None) -> int:
        """Сколько заказ стоит гостю целиком. С доставкой это минимум: курьер «от», по каждому ресторану отдельно.
        Пока способ не выбран, известна только сумма блюд. Город и порог по умолчанию — самый дешёвый случай."""
        return self.quote(lines, method, zone)["total_from"] if method == "delivery" else self.total(lines)

    def limit(self, lines: dict[str, int], budget: int | None, method: str | None = None, zone: str | None = None, food_only: bool = False, agreed: int = 0) -> dict:
        """Единое сравнение с лимитом гостя: им пользуются подбор, карточки, корзина и подтверждение."""
        spent = self.total(lines) if food_only else self.spent(lines, method, zone)
        cap = max(budget or 0, agreed) if budget else None
        return {"limit": budget, "spent": spent, "left": budget - spent if budget else None, "over": max(0, spent - cap) if cap else 0,
                "basis": "full" if method and not food_only else "food", "exact": method == "pickup" or food_only or self.quote(lines, method, zone)["exact"],
                "with_delivery": None if method == "pickup" else self.quote(lines, "delivery", zone)["total_from"], "food_only": food_only}

    def total(self, lines: dict[str, int]) -> int:
        return sum(self.catalog.dishes[i].price * q for i, q in lines.items())

    def delivery(self, subtotal: int, zone: str) -> dict:
        """Бесплатно от порога включительно, иначе «от 600 ₸», точную цену называет оператор."""
        threshold = self.free_from[zone]
        free = subtotal >= threshold
        return {"zone": zone, "threshold": threshold, "free": free, "fee_from": 0 if free else self.courier_from,
                "gap": 0 if free else threshold - subtotal}

    def quote(self, lines: dict[str, int], method: str | None = None, zone: str | None = None) -> dict:
        """Расчёт корзины. Доставка каждого ресторана считается отдельно."""
        groups: dict[str, dict] = {}
        for dish_id, qty in lines.items():
            d = self.catalog.dishes[dish_id]
            g = groups.setdefault(d.restaurant, {"restaurant": d.restaurant, "lines": [], "subtotal": 0})
            g["lines"].append({"id": d.id, "name": d.name, "price": d.price, "qty": qty, "sum": d.price * qty, "kind": d.kind,
                               "restaurant": d.restaurant})
            g["subtotal"] += d.price * qty
        subtotal = fee = 0
        for g in groups.values():
            subtotal += g["subtotal"]
            if method == "pickup":
                g["delivery"] = None
            else:
                g["delivery"] = self.delivery(g["subtotal"], zone or "city")
                fee += g["delivery"]["fee_from"]
        return {
            "groups": list(groups.values()), "count": sum(lines.values()), "subtotal": subtotal,
            "method": method, "zone": zone, "delivery_from": fee, "total_from": subtotal + fee,
            "exact": method == "pickup" or fee == 0,   # иначе сумма «от», курьера уточняет оператор
        }
