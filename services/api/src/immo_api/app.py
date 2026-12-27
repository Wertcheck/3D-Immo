"""App-Fabrik."""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.datastructures import MutableHeaders
from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import analyses, assets, building, designs, export, hints, identity, problems, projects, shares
from .access import User
from .auth import TokenVerifier
from .config import Settings
from .db import create_pool
from .deletion import check_journal, sweep_forever
from .journal import Journal
from .jobs import run_forever
from .limits import BUDGET, Limiter
from .schemas import Schema
from .storage import FileStore

#: Diese Route liest ihren Rumpf selbst, und erst nach Prüfung der Signatur
_UPLOAD = re.compile(r"/v1/uploads/[^/]+/[^/]+")


class TimeBudget:
    """Gesamtzeit je Anfrage einschliesslich Lesen des Rumpfs. Routen verlängern sie mit `limits.extend_budget`."""

    def __init__(self, app: ASGIApp, seconds: float) -> None:
        self.app, self.seconds = app, seconds

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def track(message: Message) -> None:
            nonlocal started
            started = True
            await send(message)

        try:
            async with asyncio.timeout(self.seconds) as budget:
                scope[BUDGET] = budget
                await self.app(scope, receive, track)
        except TimeoutError:
            if started:
                raise
            await problems.response(503, "Zeitbudget überschritten", {"Retry-After": "1"})(scope, receive, send)


class Features(Schema):
    floorplan_proposals: bool


class PrivateHeaders:
    """`no-store` für alles unter /v1, für Linkempfänger zusätzlich PRIVATE; auch für 404, 429 und 503."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def private(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update(problems.privacy(scope["path"]))
            await send(message)

        await self.app(scope, receive, private if scope["type"] == "http" else send)


class BodyLimit:
    """Liest den Rumpf vorab, höchstens `limit` Bytes. Uploads begrenzt ihre Route selbst beim Lesen."""

    def __init__(self, app: ASGIApp, limit: int) -> None:
        self.app, self.limit = app, limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or _UPLOAD.fullmatch(scope["path"]):
            await self.app(scope, receive, send)
            return
        body = bytearray()  # ein Puffer: viele kleine Stücke kosten sonst ein Vielfaches
        while True:
            message = await receive()
            if message["type"] != "http.request":
                return  # Verbindung beendet
            body += message.get("body", b"")
            if len(body) > self.limit:
                await problems.response(413, "Anfrage zu groß")(scope, receive, send)
                return
            if not message.get("more_body", False):
                break
        whole: list[Message] = [{"type": "http.request", "body": bytes(body), "more_body": False}]

        async def replay() -> Message:
            return whole.pop() if whole else await receive()

        await self.app(scope, replay, send)


def create_app(settings: Settings) -> FastAPI:
    # Fehlkonfiguration bricht den Start ab
    verifier = TokenVerifier(settings)
    store = FileStore(settings.storage_root, settings.storage_key, settings.vault, settings.public_url)
    journal = Journal(settings.journal_file, settings.journal_key)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.pool = await create_pool(settings.database_url, settings.vault)
        try:
            await asyncio.to_thread(store.check)
            await check_journal(app.state.pool, journal)
        except BaseException:
            await app.state.pool.close()
            raise
        app.state.limiter = Limiter(settings)
        await app.state.limiter.start()
        app.state.analysis_wake = asyncio.Event()
        background = [asyncio.create_task(sweep_forever(app.state.pool, store, settings, journal))]
        if settings.jwks_url:
            background.append(asyncio.create_task(verifier.keep_fresh()))
        if settings.floorplan_proposals:
            background += [asyncio.create_task(run_forever(app.state)) for _ in range(settings.analysis_workers)]
        try:
            yield
        finally:
            for task in background:
                task.cancel()
            await asyncio.gather(*background, return_exceptions=True)
            await app.state.limiter.close()
            await app.state.pool.close()

    # keine unauthentifizierten Doku-Routen; das Schema liefert app.openapi()
    app = FastAPI(title="3D-Immo API", version="1", lifespan=lifespan,
                  openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)
    app.state.settings = settings
    app.state.verifier = verifier
    app.state.store = store
    app.state.journal = journal
    problems.install(app)
    app.add_middleware(BodyLimit, limit=settings.max_body_bytes)
    app.add_middleware(TimeBudget, seconds=settings.request_timeout_s)
    if settings.cors_origins:  # aussen, damit auch Fehler lesbar sind; Anmeldung nur per Bearer, nie per Cookie
        app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=False,
                           allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                           allow_headers=["Authorization", "Content-Type", "X-Share-Token", "Idempotency-Key"],
                           expose_headers=["Content-Disposition", "Retry-After", "X-Ended-Shares"])
    app.add_middleware(PrivateHeaders)
    for module in (identity, projects, building, hints, assets, designs, shares, export):
        app.include_router(module.router)
    if settings.floorplan_proposals:
        app.include_router(analyses.router)

    @app.get("/v1/features")
    async def features(_: User) -> Features:
        return Features(floorplan_proposals=settings.floorplan_proposals)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app
