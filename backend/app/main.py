"""HTTP-слой: FastAPI поверх ядра. Бизнес-логики здесь нет."""
from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict, deque

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from .adapters.ai_provider import build_extractor
from .adapters.whatsapp import WhatsAppAdapter, cloud_sender, verify_signature
from .core.engine import Engine, EngineError
from .core.storage import SqliteStore
from .schemas import CartIn, ChatIn, SessionIn, SettingsIn
from .settings import Settings

log = logging.getLogger("damai")


def create_app(cfg: Settings | None = None, engine: Engine | None = None) -> FastAPI:
    cfg = cfg or Settings()
    app = FastAPI(title="DәмAI API", version="1.0.0")
    engine = engine or Engine(cfg.data_dir, sessions=SqliteStore(cfg.database_path), extractor=lambda c: build_extractor(cfg.ai_provider, c))
    lock = threading.Lock()                      # ядро хранит состояние текущего запроса, поэтому вызовы идут по одному
    hits: dict[str, deque] = defaultdict(deque)
    app.add_middleware(CORSMiddleware, allow_origins=[x.strip() for x in cfg.cors_origins.split(",") if x.strip()], allow_methods=["GET", "POST"], allow_headers=["Content-Type"])

    def call(name: str, payload: dict) -> dict:
        try:
            with lock:
                return engine.call(name, payload)
        except EngineError as e:
            raise HTTPException(422, str(e)) from e

    def limited(session_id: str) -> None:
        now, q = time.monotonic(), hits[session_id]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= cfg.rate_limit:
            raise HTTPException(429, "too_many_requests")
        q.append(now)
        if len(hits) > 5000:
            hits.clear()

    @app.exception_handler(Exception)
    async def crash(_: Request, e: Exception):
        log.exception("unhandled", exc_info=e)
        return JSONResponse({"detail": "internal_error"}, 500)

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "dishes": len(engine.catalog.dishes), "menu_updated": engine.catalog.updated, "ai_provider": cfg.ai_provider,
                "whatsapp": cfg.whatsapp_enabled == "1"}

    @app.post("/api/chat")
    def chat(body: ChatIn) -> dict:
        limited(body.session_id)
        return call("chat", body.model_dump())

    @app.post("/api/cart")
    def cart(body: CartIn) -> dict:
        return call("cart", body.model_dump())

    @app.post("/api/settings")
    def settings(body: SettingsIn) -> dict:
        d = body.model_dump()
        d["now_override"] = body.now_override.isoformat() if body.now_override else None
        return call("settings", d)

    @app.post("/api/session")
    def session(body: SessionIn) -> dict:
        return call("session", body.model_dump())

    @app.post("/api/reset")
    def reset(body: SessionIn) -> dict:
        return call("reset", body.model_dump())

    @app.get("/api/restaurants")
    def restaurants(session_id: str = "", lang: str | None = Query(None, pattern="^(ru|kk)$")) -> dict:
        return call("restaurants", {"session_id": session_id, "lang": lang})

    @app.get("/api/menu")
    def menu(restaurant: str | None = None, ids: str | None = None, session_id: str = "") -> dict:
        return call("menu", {"restaurant": restaurant, "ids": ids.split(",")[:200] if ids is not None else None, "session_id": session_id})

    if cfg.whatsapp_enabled == "1":
        missing = [n for n in ("whatsapp_verify_token", "whatsapp_access_token", "whatsapp_phone_number_id", "whatsapp_app_secret") if not getattr(cfg, n)]
        if missing:
            raise RuntimeError(f"WhatsApp включён, но не заданы: {', '.join(x.upper() for x in missing)}")
        wa = WhatsAppAdapter(engine, cloud_sender(cfg.whatsapp_access_token, cfg.whatsapp_phone_number_id, cfg.whatsapp_api_version), salt=cfg.whatsapp_app_secret)

        def process(payload: dict) -> None:
            with lock:
                wa.handle(payload)

        @app.get("/api/whatsapp/webhook")
        def verify(mode: str = Query("", alias="hub.mode"), token: str = Query("", alias="hub.verify_token"), challenge: str = Query("", alias="hub.challenge")):
            if mode == "subscribe" and token == cfg.whatsapp_verify_token:
                return PlainTextResponse(challenge)
            raise HTTPException(403)

        @app.post("/api/whatsapp/webhook")
        async def webhook(request: Request) -> dict:
            body = await request.body()
            if not verify_signature(cfg.whatsapp_app_secret, body, request.headers.get("X-Hub-Signature-256")):
                raise HTTPException(403)
            await run_in_threadpool(process, await request.json())
            return {"ok": True}

    if (cfg.static_dir / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=cfg.static_dir / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/"):
                raise HTTPException(404)
            f = (cfg.static_dir / path).resolve()
            return FileResponse(f if path and f.is_file() and f.is_relative_to(cfg.static_dir.resolve()) else cfg.static_dir / "index.html")
    return app
