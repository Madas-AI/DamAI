"""AI Provider Adapter: место подключения языковой модели во второй фазе.

Контракт: модель заполняет только структуру Intent (люди, бюджет, кухня, ограничения).
Блюда, цены, суммы и время она не выбирает и не видит права их менять: это делает ядро по базе.
"""
from __future__ import annotations

from typing import Protocol

from ..core.catalog import Catalog
from ..core.nlu import Intent, Nlu


class IntentExtractor(Protocol):
    def parse(self, raw: str, pending: str | None = None) -> Intent: ...


class LlmExtractor:
    """Заготовка фазы 2. Намеренно не работает: ИИ ещё не подключён, и мы этого не скрываем."""

    def __init__(self, catalog: Catalog):
        raise NotImplementedError("Языковая модель будет подключена во второй фазе. Поставьте AI_PROVIDER=rules.")


def build_extractor(name: str, catalog: Catalog) -> IntentExtractor:
    return {"rules": Nlu, "llm": LlmExtractor}[name](catalog)
