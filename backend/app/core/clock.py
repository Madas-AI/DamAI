"""Время Актобе. Казахстан с 1 марта 2024 живёт в едином поясе UTC+5, перехода на летнее время нет."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    AQTOBE = ZoneInfo("Asia/Aqtobe")
    datetime(2026, 1, 1, tzinfo=AQTOBE).utcoffset()
    if datetime(2026, 1, 1, tzinfo=AQTOBE).utcoffset() != timedelta(hours=5):
        raise ValueError
except Exception:  # в браузере и на части хостингов нет базы tzdata
    AQTOBE = timezone(timedelta(hours=5), "Asia/Aqtobe")


def now() -> datetime:
    return datetime.now(AQTOBE).replace(second=0, microsecond=0)


def round_up(dt: datetime, minutes: int = 5) -> datetime:
    extra = (-dt.minute) % minutes
    return dt.replace(second=0, microsecond=0) + timedelta(minutes=extra)
