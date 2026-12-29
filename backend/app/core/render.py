"""Текстовое представление ответа для каналов без карточек (WhatsApp) и для копирования."""
from __future__ import annotations

from .textnorm import money


def _t(lang: str, ru: str, kk: str) -> str:
    return kk if lang == "kk" else ru


def render_text(reply: dict, quick: bool = True) -> str:
    lang = reply["lang"]
    out = [reply["text"]]
    for b in reply["blocks"]:
        if b["type"] == "dishes":
            out.append("\n".join(f"• {d['name']}, {d['restaurant']}: {money(d['price'])}" + (f" ({d['portion']})" if d["portion"] else "") + (f". {d['limit']}" if d.get("limit") else "") for d in b["items"]))
        elif b["type"] == "sets":
            for o in b["options"]:
                head = f"{_t(lang, 'Вариант', 'Нұсқа')} {o['index'] + 1}. {' + '.join(o['restaurants'])}"
                rows = [f"• {x['name']} × {x['qty']}: {money(x['sum'])}" for x in o["lines"]]
                out.append("\n".join([head, *rows, *_set_money(o, lang)]))
        elif b["type"] in {"summary", "order"}:
            out.append(render_summary(b, lang))
        elif b["type"] == "restaurants":
            out.append("\n".join(f"• {r['name']}: {r['cuisine']}. " + "; ".join(f"{x['address']}, {x['opens']}–{x['closes']}" for x in r["branches"]) for r in b["items"]))
    if quick and reply["quick"]:
        out.append(" / ".join(q["label"] for q in reply["quick"]))
    return "\n\n".join(x for x in out if x)


def _from(lang: str, value: int, exact: bool) -> str:
    return money(value) if exact else _t(lang, f"от {money(value)}", f"{money(value)} бастап")


def _set_money(o: dict, lang: str) -> list[str]:
    """Сумма блюд, итог с доставкой и остаток лимита: те же числа, что на карточке."""
    q = o["quote"]
    rows = [f"{_t(lang, 'Итого', 'Барлығы')}: {money(o['total'])}"]
    if o["with_delivery"]:
        rows[0] = f"{_t(lang, 'Блюда', 'Тағамдар')}: {money(o['total'])}"
        rows.append(_t(lang, "Доставка по городу: бесплатно", "Қала ішінде жеткізу: тегін") if o["with_delivery"] == o["total"] and q["zone"] != "suburb" else _t(lang, "Доставка за город: бесплатно", "Қала сыртына жеткізу: тегін") if o["with_delivery"] == o["total"] else
                    f"{_t(lang, 'С доставкой', 'Жеткізумен')}{'' if q['zone'] else _t(lang, ' по городу', ' (қала іші)')}: {_from(lang, o['with_delivery'], o['with_delivery'] == o['total'])}")
    if o["left"] is not None:
        least = _t(lang, "минимум ", "кемінде ") if o["basis"] == "full" and not q["exact"] else ""
        tail = "" if o["basis"] == "full" else _t(lang, " до учёта доставки", " (жеткізусіз)")
        rows.append(f"{_t(lang, 'Остаток лимита', 'Лимиттен қалады')}: {_t(lang, 'до ', '') if least else ''}{money(o['left'])}{tail}" if o["left"] >= 0 else
                    f"{_t(lang, 'Выше лимита', 'Лимиттен артық')}: {least}{money(-o['left'])}")
    return rows


def render_summary(b: dict, lang: str) -> str:
    q = b["quote"]
    rows = []
    for g in q["groups"]:
        rows.append(g["restaurant"])
        rows += [f"• {x['name']} × {x['qty']}: {money(x['sum'])}" for x in g["lines"]]
        d = g["delivery"]
        if d and b["method"] == "delivery":
            rows.append(_t(lang, "Доставка: бесплатно", "Жеткізу: тегін") if d["free"] else _t(lang, f"Доставка: от {money(d['fee_from'])}, уточнит оператор", f"Жеткізу: {money(d['fee_from'])} бастап, оператор нақтылайды"))
    rows.append(f"{_t(lang, 'Итого', 'Барлығы')}: {'' if q['exact'] else _t(lang, 'от ', '')}{money(q['total_from'])}{'' if q['exact'] or lang == 'ru' else ' бастап'}")
    b_ = b.get("limit") or {}
    if b_.get("limit"):
        rows.append(f"{_t(lang, 'Лимит', 'Лимит')} {money(b_['limit'])}, " + (_t(lang, f"остаток {'до ' if not b_['exact'] else ''}{money(b_['left'])}", f"қалады {money(b_['left'])}{' дейін' if not b_['exact'] else ''}") if b_["left"] >= 0 else
                    _t(lang, f"выше на {money(-b_['left'])}", f"артық {money(-b_['left'])}")))
    for label, value in ((_t(lang, "Адрес", "Мекенжай"), b["address"] if b["method"] == "delivery" else "; ".join(x["address"] for x in b["pickup_addresses"])),
                         (_t(lang, "Время", "Уақыты"), b["time_text"]), (_t(lang, "Оплата", "Төлем"), b["payment_text"])):
        if value:
            rows.append(f"{label}: {value}")
    return "\n".join(rows)
