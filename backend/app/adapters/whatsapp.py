"""WhatsApp Adapter для официального WhatsApp Cloud API.

Использует тот же Engine, что и веб-чат: логика не дублируется. По умолчанию выключен (WHATSAPP_ENABLED=0),
отправка сообщений возможна только с собственным тестовым номером Meta и токеном из .env.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import urllib.request
from collections import deque
from dataclasses import dataclass
from typing import Callable

from ..core.engine import Engine
from ..core.render import render_text

MAX_BODY = 4096          # лимит текста сообщения
MAX_BUTTONS, MAX_BUTTON = 3, 20


@dataclass(frozen=True)
class Incoming:
    message_id: str
    sender: str
    text: str


def verify_signature(secret: str, body: bytes, header: str | None) -> bool:
    """Подпись X-Hub-Signature-256: запрос действительно от Meta."""
    if not secret or not header:
        return False
    want = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, header)


def parse_webhook(payload: dict) -> list[Incoming]:
    out = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            for m in change.get("value", {}).get("messages", []):
                text = m.get("text", {}).get("body") if m.get("type") == "text" else \
                    (m.get("interactive", {}).get("button_reply") or {}).get("title") if m.get("type") == "interactive" else None
                if text and m.get("id") and m.get("from"):
                    out.append(Incoming(m["id"], m["from"], text))
    return out


def build_message(to: str, reply: dict) -> dict:
    """Ответ ядра -> сообщение Cloud API: до трёх коротких кнопок, иначе обычный текст."""
    body = render_text(reply, quick=False)[:MAX_BODY]
    quick = [q for q in reply["quick"] if len(q["send"]) <= MAX_BUTTON][:MAX_BUTTONS]
    base = {"messaging_product": "whatsapp", "to": to}
    if quick and len(body) <= 1024:
        buttons = [{"type": "reply", "reply": {"id": f"q{i}", "title": q["send"]}} for i, q in enumerate(quick)]
        return {**base, "type": "interactive", "interactive": {"type": "button", "body": {"text": body}, "action": {"buttons": buttons}}}
    return {**base, "type": "text", "text": {"body": body}}


class WhatsAppAdapter:
    def __init__(self, engine: Engine, send: Callable[[dict], None], salt: str = "damai"):
        self.engine, self.send, self.salt = engine, send, salt
        self.seen: deque[str] = deque(maxlen=1000)

    def session_id(self, phone: str) -> str:
        """Номер телефона в базу не пишем: только необратимый отпечаток."""
        return "wa-" + hashlib.sha256(f"{self.salt}:{phone}".encode()).hexdigest()[:32]

    def handle(self, payload: dict) -> int:
        done = 0
        for msg in parse_webhook(payload):
            if msg.message_id in self.seen:            # Meta повторяет доставку webhook
                continue
            self.seen.append(msg.message_id)
            reply = self.engine.chat(self.session_id(msg.sender), msg.text)["reply"]
            self.send(build_message(msg.sender, reply))
            done += 1
        return done


def cloud_sender(token: str, phone_number_id: str, version: str) -> Callable[[dict], None]:
    url = f"https://graph.facebook.com/{version}/{phone_number_id}/messages"

    def send(message: dict) -> None:
        req = urllib.request.Request(url, json.dumps(message).encode(), {"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as r:
            r.read()
    return send
