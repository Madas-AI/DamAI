"""Restaurant Availability Service + проверка времени заказа.

Правила: доставка 10:00–24:00; минимум 60 минут на приготовление и доставку;
«01:00» и «02:00» в часах закрытия — это уже следующий день.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .catalog import Catalog, Restaurant
from .clock import round_up


def _at(day: datetime, hhmm: str) -> datetime:
    h, m = map(int, hhmm.split(":"))
    base = day.replace(hour=0, minute=0, second=0, microsecond=0)
    return base + timedelta(hours=h, minutes=m)       # 24:00 -> полночь следующего дня


@dataclass(frozen=True)
class Slot:
    at: datetime
    branch: str
    address: str


@dataclass(frozen=True)
class TimeCheck:
    ok: bool
    reason: str = ""               # too_soon | past | closed | delivery_hours
    nearest: datetime | None = None


class Availability:
    def __init__(self, catalog: Catalog):
        self.catalog = catalog
        d = catalog.delivery_rules
        self.min_minutes = int(d["min_minutes"])
        self.d_opens, self.d_closes = d["opens"], d["closes"]

    @staticmethod
    def windows(opens: str, closes: str, around: datetime, days: range = range(-1, 4)):
        """Рабочие смены вокруг даты; смена может заканчиваться после полуночи."""
        for shift in days:
            day = around + timedelta(days=shift)
            start, end = _at(day, opens), _at(day, closes)
            if end <= start:
                end += timedelta(days=1)
            yield start, end

    def is_open(self, name: str, at: datetime) -> bool:
        r = self.catalog.restaurants[name]
        return any(s <= at < e for b in r.branches for s, e in self.windows(b.opens, b.closes, at, range(-1, 1)))

    def open_until(self, name: str, at: datetime) -> datetime | None:
        """До какого часа идёт текущая смена; None, если ресторан закрыт."""
        r = self.catalog.restaurants[name]
        return max((e for b in r.branches for s, e in self.windows(b.opens, b.closes, at, range(-1, 1)) if s <= at < e), default=None)

    def next_opening(self, name: str, at: datetime) -> datetime | None:
        r = self.catalog.restaurants[name]
        return min((s for b in r.branches for s, _ in self.windows(b.opens, b.closes, at) if s > at), default=None)

    def _ready_windows(self, r: Restaurant, method: str, now: datetime):
        """Интервалы, в которые заказ может быть готов: кухне нужен час после открытия и час от текущего момента."""
        lead = timedelta(minutes=self.min_minutes)
        for b in r.branches:
            for s, e in self.windows(b.opens, b.closes, now):
                start, end = max(s + lead, now + lead), e
                if method == "delivery":
                    for ds, de in self.windows(self.d_opens, self.d_closes, s, range(0, 2)):
                        a, z = max(start, ds), min(end, de)
                        if a <= z:
                            yield a, z, b.address
                elif start <= end:
                    yield start, end, b.address

    def earliest(self, name: str, method: str, now: datetime, not_before: datetime | None = None) -> datetime | None:
        """Ближайшее реальное время получения заказа."""
        best = None
        for a, z, _ in self._ready_windows(self.catalog.restaurants[name], method, now):
            t = round_up(max(a, not_before) if not_before else a)
            if t <= z and (best is None or t < best):
                best = t
        return best

    def latest_before(self, name: str, method: str, now: datetime, at: datetime) -> datetime | None:
        ends = [z for a, z, _ in self._ready_windows(self.catalog.restaurants[name], method, now) if z <= at and a <= z]
        return max(ends, default=None)

    def branch_for(self, name: str, method: str, now: datetime, at: datetime) -> str:
        for a, z, address in self._ready_windows(self.catalog.restaurants[name], method, now):
            if a <= at <= z:
                return address
        return self.catalog.restaurants[name].branches[0].address

    def check(self, name: str, method: str, now: datetime, at: datetime) -> TimeCheck:
        """Успеет ли ресторан к указанному времени. Дату сами не переносим: только предлагаем ближайшую."""
        r = self.catalog.restaurants[name]
        if any(a <= at <= z for a, z, _ in self._ready_windows(r, method, now)):
            return TimeCheck(True)
        soonest = self.earliest(name, method, now)
        if at < now:
            return TimeCheck(False, "past", soonest)
        if at < now + timedelta(minutes=self.min_minutes):
            return TimeCheck(False, "too_soon", soonest)
        later = self.earliest(name, method, now, not_before=at)
        before = self.latest_before(name, method, now, at)
        nearest = later
        if before and (later is None or at - before <= later - at):
            nearest = before
        pickup_ok = any(a <= at <= z for a, z, _ in self._ready_windows(r, "pickup", now))
        return TimeCheck(False, "delivery_hours" if method == "delivery" and pickup_ok else "closed", nearest)

    def status(self, name: str, now: datetime) -> dict:
        """Сводка для подбора и интерфейса."""
        d, p = self.earliest(name, "delivery", now), self.earliest(name, "pickup", now)
        soon = now + timedelta(minutes=self.min_minutes + 5)
        return {
            "open": self.is_open(name, now),
            "delivery_now": bool(d and d <= soon),
            "pickup_now": bool(p and p <= soon),
            "earliest_delivery": d, "earliest_pickup": p,
        }
