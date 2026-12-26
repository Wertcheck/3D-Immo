"""Freigabelinks (SECURITY_PRIVACY, T-09): Dateien eines festen Stands hinter einem geheimen Token.

Ein Link zeigt nie auf das Building Model. Jede Datei wird beim Erstellen erzeugt und getrennt gespeichert.
"""

from __future__ import annotations

import hashlib
import secrets
from base64 import b64decode
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import ExitStack, asynccontextmanager
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address, ip_network
from typing import Annotated, Literal
from uuid import UUID

import asyncpg  # type: ignore[import-untyped]
from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import AwareDatetime, Field, model_validator

from . import designing
from .access import Action, Scope, User, audit, authorized
from .config import Settings
from .db import set_tenant, transaction
from .deletion import ACTIVE, clear_shares, delete_objects, deletion_key, end_shares
from .designs import MEDIA, variant_row
from .idempotency import IdempotencyKey, attempt
from .limits import extend_budget, reserve_bytes
from .problems import PRIVATE, Problem, not_found
from .schemas import FILE_HEADERS, NIL, ElementId, Limit, Name, Page, Schema, page
from .storage import new_key, once

router = APIRouter(prefix="/v1", tags=["shares"])

Kind = Literal["plan_svg", "model_glb"]
_NEUTRAL = {"plan_svg": "Grundriss", "model_glb": "3D-Modell"}


Title = Annotated[Name, Field(max_length=70)]


class ShareItemIn(Schema):
    kind: Kind
    building_id: UUID
    level_id: ElementId | None = None
    variant_id: UUID | None = None
    title: Title | None = None
    """Sehen Empfänger, auch im Plan; ohne Angabe neutral, z. B. "Grundriss 1". Nie der Name des Gebäudes."""

    @model_validator(mode="after")
    def _shape(self) -> ShareItemIn:
        plan = self.kind == "plan_svg"
        if plan != (self.level_id is not None) or (plan and self.variant_id is not None):
            raise ValueError("plan_svg braucht levelId, model_glb wahlweise variantId")
        return self


class ShareIn(Schema):
    name: Name
    expires_at: AwareDatetime
    items: Annotated[list[ShareItemIn], Field(min_length=1, max_length=10)]


class ShareItem(Schema):
    id: UUID
    kind: Kind
    title: str


class Share(Schema):
    id: UUID
    project_id: UUID
    name: str
    expires_at: datetime
    created_at: datetime
    created_by: UUID
    items: list[ShareItem]


class ShareCreated(Schema):
    share: Share
    token: str
    """Nur in dieser Antwort; gespeichert wird der Hash."""


class SharedView(Schema):
    name: str
    expires_at: datetime
    items: list[ShareItem]


async def _items(connection: asyncpg.Connection, share_ids: list[UUID]) -> dict[UUID, list[ShareItem]]:
    found: dict[UUID, list[ShareItem]] = {i: [] for i in share_ids}
    for r in await connection.fetch("SELECT share_id, id, kind, title FROM immo.share_items "
                                    "WHERE share_id = ANY ($1) ORDER BY share_id, position", share_ids):
        found[r["share_id"]].append(ShareItem(id=r["id"], kind=r["kind"], title=r["title"]))
    return found


def _share(row: asyncpg.Record, items: list[ShareItem]) -> Share:
    return Share(id=row["id"], project_id=row["project_id"], name=row["name"], expires_at=row["expires_at"],
                 created_at=row["created_at"], created_by=row["created_by"], items=items)


async def _render(request: Request, user_id: UUID, item: ShareItemIn, title: str, stand: tuple[str, int | None],
                  key: str) -> int:
    """Erzeugt eine Datei aus genau dem Stand der Anfrage und liefert ihre Grösse."""
    state = request.app.state

    async def load() -> tuple[str | None, ...]:
        async with authorized(request, user_id, Action.MANAGE_SHARES, building=item.building_id) as scope:
            document = await scope.connection.fetchval(
                "SELECT document FROM immo.revisions WHERE tenant_id = $1 AND building_id = $2 AND id = $3",
                scope.tenant_id, item.building_id, stand[0])
            if document is None:
                raise not_found()
            design = None
            if item.variant_id:
                row = await variant_row(scope, item.variant_id, item.building_id)
                if row["revision"] != stand[1]:
                    raise Problem(409, "Variante wurde inzwischen geändert")
                design = row["document"]
        return item.kind, document, item.level_id, design, title

    data = b64decode(await state.limiter.read(user_id, designing.render, load))
    await state.store.write(key, once(data))
    return len(data)


async def _share_quota(scope: Scope, project_id: UUID, settings: Settings) -> None:
    """Zählen unter Sperre bis Transaktionsende. Begrenzt auch, wie viele Freigaben ein Rechteentzug beenden muss."""
    await scope.connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", f"shares:{scope.tenant_id}")
    counts = await scope.connection.fetchrow(
        "SELECT count(*) FILTER (WHERE project_id = $2), count(*) FILTER (WHERE created_by = $3), count(*) "
        f"FROM immo.shares s WHERE s.tenant_id = $1 AND {ACTIVE}", scope.tenant_id, project_id, scope.user_id)
    limits = (settings.max_shares_per_project, settings.max_shares_per_creator, settings.max_shares_per_organization)
    if any(count >= limit for count, limit in zip(counts, limits, strict=True)):
        raise Problem(403, "Kontingent erreicht")


async def _epoch(scope: Scope, project_id: UUID, lock: str = "") -> int:
    epoch: int | None = await scope.connection.fetchval(
        "SELECT share_epoch FROM immo.projects WHERE tenant_id = $1 AND id = $2" + lock, scope.tenant_id, project_id)
    if epoch is None:
        raise not_found()
    return epoch


@router.post("/projects/{project_id}/shares", status_code=201)
async def create_share(project_id: UUID, body: ShareIn, request: Request, response: Response,
                       user_id: User, idempotency_key: IdempotencyKey = None) -> ShareCreated:
    """Erzeugt die ausgewählten Dateien aus dem jetzigen Stand; spätere Änderungen erscheinen nicht im Link.

    Eine Wiederholung mit demselben Idempotency-Key ergibt 409 mit `shareId`: das Token gibt es nur einmal.
    """
    state, settings = request.app.state, request.app.state.settings
    now = datetime.now(UTC)
    if not now < body.expires_at <= now + timedelta(days=settings.max_share_days):
        raise Problem(422, f"Ablauf muss in den nächsten {settings.max_share_days} Tagen liegen")
    once = attempt(request, "shares", idempotency_key, project_id, body)

    async def only_once(scope: Scope) -> None:
        if known := await once.earlier(scope):
            raise Problem(409, "Freigabe besteht schon; ihr Token wurde nur einmal ausgegeben. Bei Verlust widerrufen "
                               "und neu erstellen", code="share_already_created", shareId=str(known))

    async with authorized(request, user_id, Action.MANAGE_SHARES, project=project_id) as scope:
        tenant = scope.tenant_id
        await only_once(scope)
        await _share_quota(scope, project_id, settings)  # früh, bevor gerechnet wird
        epoch = await _epoch(scope, project_id)
        stands: list[tuple[str, int | None]] = []
        for item in body.items:
            row = await scope.connection.fetchrow(
                "SELECT b.head_revision, v.revision FROM immo.buildings b LEFT JOIN immo.variants v "
                "ON v.tenant_id = b.tenant_id AND v.building_id = b.id AND v.id = $4 "
                "WHERE b.tenant_id = $1 AND b.project_id = $2 AND b.id = $3",
                tenant, project_id, item.building_id, item.variant_id)
            if row is None or (item.variant_id and row["revision"] is None):
                raise not_found()
            stands.append((row["head_revision"], row["revision"]))
        keys = [new_key(tenant, "shared") for _ in body.items]
        # vorab zur Löschung angemeldet: bricht die Anfrage ab, räumt `sweep` auf
        await scope.connection.executemany(
            "INSERT INTO immo.object_deletions (key, tenant_id) VALUES ($1, $2)", [(k, tenant) for k in keys])
    number: Counter[str] = Counter()
    titles = []
    for item in body.items:
        number[item.kind] += 1
        titles.append(item.title or f"{_NEUTRAL[item.kind]} {number[item.kind]}")
    extend_budget(request, settings.transfer_timeout_s)
    token = secrets.token_urlsafe(32)
    try:
        with state.limiter.alone(("share", user_id)):
            sizes = [await _render(request, user_id, item, title, stand, key)
                     for item, title, stand, key in zip(body.items, titles, stands, keys, strict=True)]
        async with authorized(request, user_id, Action.MANAGE_SHARES, project=project_id) as scope:
            await only_once(scope)
            await _share_quota(scope, project_id, settings)
            await reserve_bytes(scope.connection, tenant, sum(sizes), settings.max_bytes_per_organization)
            for key in (project_id, tenant):  # nie warten: eine Löschung hält diese Sperre lange
                if not await scope.connection.fetchval(
                        "SELECT pg_try_advisory_xact_lock_shared(hashtextextended($1, 0))", deletion_key(key)):
                    raise Problem(409, "Wird gerade gelöscht")
            if await _epoch(scope, project_id, " FOR SHARE") != epoch:
                raise Problem(409, "Eine Quelle wurde inzwischen gelöscht, bitte neu erstellen")
            row = await scope.connection.fetchrow(
                "INSERT INTO immo.shares (tenant_id, project_id, name, token_hash, expires_at, created_by) "
                "VALUES ($1,$2,$3,$4,$5,$6) RETURNING id, project_id, name, expires_at, created_at, created_by",
                tenant, project_id, body.name, _hash(token), body.expires_at, user_id)
            await scope.connection.executemany(
                "INSERT INTO immo.share_items (tenant_id, share_id, position, kind, title, building_id, "
                "building_revision_id, variant_id, object_key, size) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)",
                [(tenant, row["id"], n, item.kind, title, item.building_id, stand[0], item.variant_id, key, size)
                 for n, (item, title, stand, key, size) in enumerate(
                     zip(body.items, titles, stands, keys, sizes, strict=True))])
            await scope.connection.execute("SELECT immo.forget_objects($1)", keys)
            await audit(scope, "share.created", row["id"])
            await once.remember(scope, row["id"])
            items = await _items(scope.connection, [row["id"]])
    except Exception:
        await delete_objects(state, keys)
        raise
    response.headers.update(PRIVATE)  # enthält das Token
    return ShareCreated(share=_share(row, items[row["id"]]), token=token)


@router.get("/projects/{project_id}/shares")
async def list_shares(project_id: UUID, request: Request, user_id: User,
                      limit: Limit = 50, cursor: UUID = NIL) -> Page[Share]:
    async with authorized(request, user_id, Action.MANAGE_SHARES, project=project_id) as scope:
        rows = await scope.connection.fetch(
            "SELECT id, project_id, name, expires_at, created_at, created_by FROM immo.shares s "
            f"WHERE tenant_id = $1 AND project_id = $2 AND id > $3 AND {ACTIVE} ORDER BY id LIMIT $4",
            scope.tenant_id, project_id, cursor, limit + 1)
        items = await _items(scope.connection, [r["id"] for r in rows])
    return page([_share(r, items[r["id"]]) for r in rows], limit, "id")


@router.delete("/shares/{share_id}", status_code=204)
async def revoke_share(share_id: UUID, request: Request, user_id: User) -> Response:
    async with authorized(request, user_id, Action.MANAGE_SHARES, share=share_id) as scope:
        await end_shares(scope, "share", share_id)
    await clear_shares(request, scope.tenant_id)
    return Response(status_code=204)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()


def _client(request: Request) -> str:
    """Absenderadresse, bei IPv6 das /64-Netz. Hinter einem Proxy muss uvicorn dessen Angaben vertrauen."""
    host = request.client.host if request.client else ""
    try:
        address = ip_address(host)
    except ValueError:
        return host
    return str(ip_network((address, 64), strict=False)) if address.version == 6 else host


async def _visitor(request: Request) -> AsyncIterator[None]:
    """Grenzen je Absender und insgesamt; gelten bis zum Ende der Übertragung."""
    limiter, settings = request.app.state.limiter, request.app.state.settings
    with (ExitStack() as held, limiter.request(("client", _client(request)), settings.shared_requests_per_minute),
          limiter.capped("shared", settings.max_shared_requests)):
        request.state.held = held  # `_opened` ergänzt die Grenzen je Freigabe und Mandant
        yield


def _unknown() -> Problem:
    # unbekannt, abgelaufen, widerrufen und fremdes Objekt sind nicht unterscheidbar
    return Problem(404, "Freigabe nicht verfügbar")


@asynccontextmanager
async def _opened(request: Request, token: str | None) -> AsyncIterator[Scope]:
    """Transaktion im Mandanten der Freigabe; `user_id` ist hier die ID der Freigabe (auch im Zugriffslog)."""
    state = request.app.state
    if not token or len(token) > 100:
        raise _unknown()
    async with transaction(state.pool, state.settings.acquire_timeout_s) as connection:
        row = await connection.fetchrow("SELECT * FROM immo.open_share($1)", _hash(token))
        if row is None:
            raise _unknown()
        limiter, settings = state.limiter, state.settings
        for grenze in (
            limiter.request(("share", row["share_id"]), settings.shared_requests_per_minute),
            limiter.capped(("shared", row["share_id"]), settings.requests_per_share),
            limiter.capped(("shared", row["tenant_id"]), settings.shared_requests_per_organization),
            # nicht je Owner: wer fremde Konten zu Ownern macht, könnte sonst deren Plätze füllen
            limiter.capped(("shared-account", row["account_id"]), settings.shared_requests_per_account),
        ):
            request.state.held.enter_context(grenze)
        await set_tenant(connection, row["tenant_id"])
        yield Scope(connection, row["tenant_id"], row["share_id"], "share")


ShareToken = Annotated[str | None, Header(alias="X-Share-Token")]


@router.get("/shared", dependencies=[Depends(_visitor)])
async def open_shared(request: Request, token: ShareToken = None) -> SharedView:
    """Für Empfänger ohne Konto; das Token kommt nur im Header, nie in der Adresse."""
    async with _opened(request, token) as scope:
        row = await scope.connection.fetchrow(
            "SELECT name, expires_at FROM immo.shares WHERE id = $1", scope.user_id)
        if row is None:
            raise _unknown()
        items = await _items(scope.connection, [scope.user_id])
        await audit(scope, "share.viewed", scope.user_id)
    return SharedView(name=row["name"], expires_at=row["expires_at"], items=items[scope.user_id])


@router.get("/shared/objects/{object_id}", response_class=Response, dependencies=[Depends(_visitor)])
async def open_shared_object(object_id: UUID, request: Request, token: ShareToken = None) -> Response:
    state = request.app.state
    async with _opened(request, token) as scope:
        row = await scope.connection.fetchrow(
            "SELECT kind, object_key FROM immo.share_items WHERE share_id = $1 AND id = $2",
            scope.user_id, object_id)
        if row is None:
            raise _unknown()
        await audit(scope, "share.object_viewed", object_id)
    try:
        size, chunks = await state.store.read(row["object_key"])
    except FileNotFoundError:
        raise _unknown() from None
    extend_budget(request, state.settings.transfer_budget_s(size))
    return StreamingResponse(chunks, media_type=MEDIA[row["kind"]], headers={
        **FILE_HEADERS, "Content-Length": str(size), "Content-Disposition": "inline"})
