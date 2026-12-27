"""Fehlerformat RFC 9457."""

from __future__ import annotations

import logging
from http import HTTPStatus
from typing import Any

import asyncpg  # type: ignore[import-untyped]
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from .sealing import SealError


_log = logging.getLogger(__name__)

#: Antworten an Linkempfänger, auch Fehler (T-09)
SHARED = "/v1/shared"
PRIVATE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex, nofollow"}


def privacy(path: str) -> dict[str, str]:
    if path.startswith(SHARED):
        return PRIVATE
    return {"Cache-Control": "no-store"} if path.startswith("/v1/") else {}


class Problem(Exception):
    def __init__(self, status: int, detail: str | None = None,
                 headers: dict[str, str] | None = None, **extra: Any) -> None:
        super().__init__(detail)
        self.status, self.detail, self.headers, self.extra = status, detail, headers, extra


def not_found() -> Problem:
    # fremd und nicht vorhanden sind absichtlich nicht unterscheidbar
    return Problem(404, "Nicht gefunden")


def response(status: int, detail: str | None = None,
             headers: dict[str, str] | None = None, **extra: Any) -> JSONResponse:
    body: dict[str, Any] = {"type": "about:blank", "title": HTTPStatus(status).phrase, "status": status, **extra}
    if detail:
        body["detail"] = detail
    return JSONResponse(body, status, headers, media_type="application/problem+json")


def install(app: FastAPI) -> None:
    @app.exception_handler(Problem)
    async def _problem(_: Request, error: Problem) -> JSONResponse:
        return response(error.status, error.detail, error.headers, **error.extra)

    @app.exception_handler(HTTPException)
    async def _http(_: Request, error: HTTPException) -> JSONResponse:
        headers = dict(error.headers) if error.headers else None
        return response(error.status_code, str(error.detail), headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, error: RequestValidationError) -> JSONResponse:
        # ohne Eingabewerte zurückgeben
        errors = [{"loc": [str(p) for p in e["loc"]], "msg": e["msg"]} for e in error.errors()[:20]]
        return response(422, "Ungültige Anfrage", errors=errors)

    @app.exception_handler(asyncpg.ForeignKeyViolationError)
    async def _parent_gone(_: Request, __: asyncpg.ForeignKeyViolationError) -> JSONResponse:
        # das Elternobjekt wurde gelöscht, während die Anfrage lief
        return response(404, "Nicht gefunden")

    @app.exception_handler(asyncpg.DeadlockDetectedError)
    async def _deadlock(_: Request, __: asyncpg.DeadlockDetectedError) -> JSONResponse:
        return response(503, "Gleichzeitige Änderung, bitte wiederholen", {"Retry-After": "1"})

    @app.exception_handler(asyncpg.LockNotAvailableError)
    async def _locked(_: Request, __: asyncpg.LockNotAvailableError) -> JSONResponse:
        return response(503, "Wird gerade geändert oder gelöscht, bitte wiederholen", {"Retry-After": "5"})

    @app.exception_handler(TimeoutError)
    async def _timeout(_: Request, __: TimeoutError) -> JSONResponse:
        return response(503, "Überlastet", {"Retry-After": "1"})

    @app.exception_handler(SealError)
    async def _damaged(_: Request, error: SealError) -> JSONResponse:
        _log.error("%s", error)
        return response(500, "Gespeicherte Daten sind beschädigt oder verändert; Anwendung neu starten, sonst "
                        "aus einem Backup wiederherstellen",
                        code="storage_damaged")

    @app.exception_handler(Exception)
    async def _internal(request: Request, _: Exception) -> JSONResponse:
        # läuft ausserhalb aller Middleware
        return response(500, headers=privacy(request.url.path))
