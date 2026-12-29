"""Нормализация русского и казахского текста."""
from __future__ import annotations

import re
from functools import lru_cache

# Казахские буквы сводятся к русской раскладке: «маған екі адамға» == «маган еки адамга».
_FOLD = str.maketrans({
    "ё": "е", "ә": "а", "ғ": "г", "қ": "к", "ң": "н", "ө": "о",
    "ұ": "у", "ү": "у", "һ": "х", "і": "и", "’": "'", "`": "'",
    "\u00a0": " ", "\u202f": " ", "\u2009": " ", "–": "-", "—": "-",
})
KAZAKH_LETTERS = set("әғқңөұүһі")

_TRANSLIT = [
    ("shch", "щ"), ("sch", "щ"), ("zh", "ж"), ("kh", "х"), ("ch", "ч"), ("sh", "ш"), ("ts", "ц"),
    ("yu", "ю"), ("ya", "я"), ("yo", "е"), ("ye", "е"),
    ("a", "а"), ("b", "б"), ("c", "к"), ("d", "д"), ("e", "е"), ("f", "ф"), ("g", "г"), ("h", "х"),
    ("i", "и"), ("j", "ж"), ("k", "к"), ("l", "л"), ("m", "м"), ("n", "н"), ("o", "о"), ("p", "п"),
    ("q", "к"), ("r", "р"), ("s", "с"), ("t", "т"), ("u", "у"), ("v", "в"), ("w", "в"), ("x", "х"),
    ("y", "ы"), ("z", "з"),
]


def fold(text: str) -> str:
    """Нижний регистр, казахские буквы -> русская раскладка, одинарные пробелы."""
    return re.sub(r"[ \t]+", " ", text.lower().translate(_FOLD)).strip()


def translit(text: str) -> str:
    """Латиница -> кириллица: «magan eki adamga tamak kerek»."""
    out = text.lower()
    for src, dst in _TRANSLIT:
        out = out.replace(src, dst)
    return out


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-zа-я0-9']+", fold(text))


_ENDINGS = sorted([
    # русские
    "иями", "ями", "ами", "ого", "его", "ому", "ему", "ыми", "ими", "ов", "ев", "ей", "ой", "ый",
    "ий", "ая", "яя", "ое", "ее", "ые", "ие", "ую", "юю", "ом", "ем", "ам", "ям", "ах", "ях", "их",
    "ых", "ью", "а", "я", "о", "е", "ы", "и", "у", "ю", "ь", "й",
], key=len, reverse=True)


# Казахские падежи и множественное число в русской раскладке: пробуем, только если слово не нашлось
KK_SUFFIX = re.compile(r"(лар|лер|дар|дер|тар|тер)?(ымен|имен|мен|бен|пен|дан|ден|тан|тен|нан|нен|га|ге|ка|ке|ды|ди|ты|ти|ны|ни)$")


@lru_cache(maxsize=20000)
def stem(word: str) -> str:
    """Грубая основа слова: отрезаем одно окончание, оставляя не меньше трёх букв."""
    w = fold(word)
    if len(w) <= 3 or w.isdigit():
        return w
    for end in _ENDINGS:
        if w.endswith(end) and len(w) - len(end) >= 3:
            return w[: -len(end)]
    return w


def edit_distance(a: str, b: str, limit: int = 2) -> int:
    """Расстояние Левенштейна с ранним выходом."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[-1] + 1, prev[j - 1] + (ca != cb)))
        if min(cur) > limit:
            return limit + 1
        prev = cur
    return prev[-1]


def stems_match(a: str, b: str) -> bool:
    """Совпадение основ: точное, по общему началу или с одной опечаткой в длинном слове."""
    if a == b:
        return True
    short, long = sorted((a, b), key=len)
    if len(short) >= 4 and long.startswith(short) and len(long) - len(short) <= 3:
        return True
    return len(short) >= 5 and short[0] == long[0] and edit_distance(a, b, 1) <= 1


def money(value: int) -> str:
    """7000 -> «7 000 ₸» с неразрывными пробелами."""
    return f"{value:,}".replace(",", "\u00a0") + "\u00a0₸"
