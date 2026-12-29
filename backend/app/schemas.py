"""Входные модели API. Цены от клиента не принимаются: только идентификаторы блюд и количество."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Lang = Literal["ru", "kk"]
SessionId = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
DishId = Field(default=None, pattern=r"^MK\d{3}$")


class ChatIn(BaseModel):
    session_id: str = SessionId
    text: str = Field(min_length=1, max_length=2000)
    lang: Lang | None = None


class CartIn(BaseModel):
    session_id: str = SessionId
    op: Literal["add", "set", "remove", "clear", "add_set", "decline_suggestion"]
    dish_id: str | None = DishId
    qty: int = Field(default=1, ge=0, le=50)
    option: int = Field(default=0, ge=0, le=5)
    lines: dict[str, int] | None = Field(default=None, max_length=30)
    lang: Lang | None = None


class SettingsIn(BaseModel):
    session_id: str = SessionId
    lang: Lang | None = None
    zone: Literal["city", "suburb"] | None = None
    now_override: datetime | None = None
    reset_time: bool = False


class SessionIn(BaseModel):
    session_id: str = SessionId
    lang: Lang | None = None
