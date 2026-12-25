"""App-Fabrik."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import building, identity, problems, projects
from .auth import TokenVerifier
from .config import Settings
from .db import create_pool
from .limits import Limiter


class TimeBudget:
    """Gesamtzeit je Anfrage einschliesslich Lesen des Rumpfs."""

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
            async with asyncio.timeout(self.seconds):
                await self.app(scope, receive, track)
        except TimeoutError:
            if started:
                raise
            await problems.response(503, "Zeitbudget überschritten", {"Retry-After": "1"})(scope, receive, send)


class BodyLimit:
    """Liest den Rumpf vorab, höchstens `limit` Bytes."""

    def __init__(self, app: ASGIApp, limit: int) -> None:
        self.app, self.limit = app, limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        messages: list[Message] = []
        size = 0
        while True:
            message = await receive()
            messages.append(message)
            size += len(message.get("body", b""))
            if size > self.limit:
                await problems.response(413, "Anfrage zu groß")(scope, receive, send)
                return
            if message["type"] != "http.request" or not message.get("more_body", False):
                break

        async def replay() -> Message:
            return messages.pop(0) if messages else await receive()

        await self.app(scope, replay, send)


def create_app(settings: Settings) -> FastAPI:
    verifier = TokenVerifier(settings)  # Fehlkonfiguration bricht den Start ab

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.pool = await create_pool(settings.database_url)
        app.state.limiter = Limiter(settings)
        try:
            yield
        finally:
            app.state.limiter.close()
            await app.state.pool.close()

    # keine unauthentifizierten Doku-Routen; das Schema liefert app.openapi()
    app = FastAPI(title="3D-Immo API", version="1", lifespan=lifespan,
                  openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)
    app.state.settings = settings
    app.state.verifier = verifier
    problems.install(app)
    app.add_middleware(BodyLimit, limit=settings.max_body_bytes)
    app.add_middleware(TimeBudget, seconds=settings.request_timeout_s)  # aussen
    for module in (identity, projects, building):
        app.include_router(module.router)
    return app
