"""Данные, HTTP API, хранилище и адаптер WhatsApp."""
import hashlib
import hmac
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.adapters.whatsapp import WhatsAppAdapter, build_message, parse_webhook, verify_signature
from app.core.engine import Engine
from app.core.storage import SqliteStore
from app.main import create_app
from app.settings import Settings

DATA = Path(__file__).resolve().parents[1] / "data"


def test_original_database_is_untouched():
    raw = (DATA / "MK_Family_menu_database.json").read_bytes()
    enr = json.loads((DATA / "enrichment.json").read_text(encoding="utf-8"))
    assert hashlib.sha256(raw).hexdigest() == enr["source_sha256"] == "1d72016796a246cfe8f02686dea69078bb4b7b04b08c622dcb59cbb5408cedae"
    db = json.loads(raw)
    assert len(db["menu"]) == 763 == len(enr["items"])


def test_every_derived_feature_has_source_and_confidence():
    for item in json.loads((DATA / "enrichment.json").read_text(encoding="utf-8"))["items"].values():
        feats = [item[k] for k in ("kind", "meal", "serves", "cuisines", "vegetarian", "heat")] + item["tags"] + item["proteins"] + item["allergens_mentioned"]
        assert all(f["source"] and 0 < f["confidence"] <= 1 for f in feats)


def test_sauce_and_water_are_never_a_meal(catalog):
    assert not any(d.meal for d in catalog.all() if d.kind in {"sauce", "drink", "hot_drink", "bread", "side", "dessert"})


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(Settings(database_path=str(tmp_path / "t.sqlite3"), static_dir=tmp_path)))


def test_api_chat_and_cart(client):
    sid = "session-0001"
    r = client.post("/api/chat", json={"session_id": sid, "text": "нас двое, азиатское, до 7000"})
    assert r.status_code == 200
    opt = r.json()["reply"]["blocks"][0]["options"][0]
    r = client.post("/api/cart", json={"session_id": sid, "op": "add_set", "option": 0})
    assert r.json()["session"]["cart"]["subtotal"] == opt["total"] and "Добавил в корзину" in r.json()["reply"]["text"]
    assert client.post("/api/session", json={"session_id": sid}).json()["session"]["cart"]["subtotal"] == opt["total"]


def test_api_rejects_bad_input(client):
    assert client.post("/api/cart", json={"session_id": "session-0001", "op": "add", "dish_id": "MK999"}).status_code == 422
    assert client.post("/api/chat", json={"session_id": "x", "text": "привет"}).status_code == 422
    assert client.post("/api/chat", json={"session_id": "session-0001", "text": ""}).status_code == 422
    assert client.post("/api/cart", json={"session_id": "session-0001", "op": "set", "dish_id": "MK001", "qty": 1000}).status_code == 422
    assert client.get("/api/menu", params={"restaurant": "KFC"}).status_code == 422


def test_client_cannot_set_prices(client):
    r = client.post("/api/cart", json={"session_id": "session-0002", "op": "add_set", "lines": {"MK302": 1}, "price": 1, "total": 1})
    assert r.json()["session"]["cart"]["subtotal"] == 3390


def test_rate_limit(tmp_path):
    c = TestClient(create_app(Settings(database_path=str(tmp_path / "t.sqlite3"), rate_limit=3, static_dir=tmp_path)))
    codes = [c.post("/api/chat", json={"session_id": "session-0003", "text": "привет"}).status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]


def test_sessions_survive_restart(tmp_path):
    path = str(tmp_path / "s.sqlite3")
    a = Engine(DATA, sessions=SqliteStore(path))
    a.chat("guest", "нас двое, до 9000, лагман")
    b = Engine(DATA, sessions=SqliteStore(path))
    assert b.session("guest")["session"]["people"] == 2


def test_order_is_stored_for_operator(tmp_path, bot_at):
    store = SqliteStore(str(tmp_path / "o.sqlite3"))
    b = bot_at("2026-12-28T14:00")
    b.engine = Engine(DATA, sessions=store, now=lambda: b.now)
    b.say("плов на двоих", "беру", "нет", "самовывоз", "к 18:00", "наличными", "да")
    order = store.get(b.session["orders"][0])
    assert order["method"] == "pickup" and order["quote"]["subtotal"] > 0 and order["pickup_addresses"]


def test_answer_is_fast(bot):
    t = time.perf_counter()
    for q in ("нас 12, бюджет 40000", "нас двое до 7000 азиатское", "хочу что-нибудь мясное на 8 человек до 60000"):
        bot.say(q)
    assert (time.perf_counter() - t) / 3 < 0.7


# --------------------------------------------------------------- WhatsApp (без сети)
def wa_payload(text, mid="wamid.1"):
    return {"entry": [{"changes": [{"value": {"messages": [{"id": mid, "from": "70000000000", "type": "text", "text": {"body": text}}]}}]}]}


def test_whatsapp_uses_the_same_logic(bot):
    sent = []
    wa = WhatsAppAdapter(bot.engine, sent.append)
    q = "Сәлем! Хочу что-нибудь азиатское, нас двое, до 7 000 ₸"
    assert wa.handle(wa_payload(q)) == 1 and wa.handle(wa_payload(q)) == 0          # повтор webhook не отвечает дважды
    bot.say(q)
    body = sent[0]["interactive"]["body"]["text"] if sent[0]["type"] == "interactive" else sent[0]["text"]["body"]
    assert body.replace("\u00a0", " ") == bot.text
    assert "70000000000" not in json.dumps(list(bot.engine.sessions.sessions))        # номер не хранится


def test_whatsapp_message_limits(bot):
    for q in ("привет", "что есть в Sarqyt", "нас 12, бюджет 40000", "какие рестораны?"):
        bot.say(q)
        m = build_message("7", bot.last)
        if m["type"] == "interactive":
            b = m["interactive"]["action"]["buttons"]
            assert len(b) <= 3 and all(len(x["reply"]["title"]) <= 20 for x in b) and len(m["interactive"]["body"]["text"]) <= 1024
        else:
            assert len(m["text"]["body"]) <= 4096


def test_whatsapp_signature_and_verification(tmp_path):
    body = json.dumps(wa_payload("привет")).encode()
    good = "sha256=" + hmac.new(b"s", body, hashlib.sha256).hexdigest()
    assert verify_signature("s", body, good) and not verify_signature("s", body, "sha256=00") and not verify_signature("", body, good)
    c = TestClient(create_app(Settings(database_path=str(tmp_path / "t.sqlite3"), static_dir=tmp_path, whatsapp_enabled="1", whatsapp_verify_token="v",
                                       whatsapp_access_token="t", whatsapp_phone_number_id="1", whatsapp_app_secret="s")))
    assert c.get("/api/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "v", "hub.challenge": "42"}).text == "42"
    assert c.get("/api/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "x"}).status_code == 403
    assert c.post("/api/whatsapp/webhook", content=body).status_code == 403


def test_whatsapp_ignores_statuses():
    assert parse_webhook({"entry": [{"changes": [{"value": {"statuses": [{"id": "1"}]}}]}]}) == []
