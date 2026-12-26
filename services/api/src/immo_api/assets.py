"""Dateien: signierter Upload in die Quarantäne, Prüfung, Vorschau und Download."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any, Literal
from urllib.parse import quote
from uuid import UUID

import asyncpg  # type: ignore[import-untyped]
from fastapi import APIRouter, Path, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import Field, model_validator

from .access import ALLOWED, Action, Scope, User, audit, authorized
from .db import set_tenant, transaction
from .deletion import delete, delete_objects
from .idempotency import IdempotencyKey, attempt
from .limits import extend_budget, quota, reserve_bytes
from .problems import Problem, not_found
from .schemas import FILE_HEADERS, NIL, Limit, Name, Page, Schema, page
from .storage import URL_LIFETIME_S, Upload, new_key, once, whole

router = APIRouter(prefix="/v1", tags=["assets"])

ContentType = Literal["image/png", "image/jpeg", "application/pdf"]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class AssetIn(Schema):
    kind: Literal["floorplan", "photo"]
    content_type: ContentType
    size: int = Field(gt=0)
    sha256: Sha256
    name: Name

    @model_validator(mode="after")
    def _photo_is_image(self) -> AssetIn:
        if self.kind == "photo" and self.content_type == "application/pdf":
            raise ValueError("Fotos nur als PNG oder JPEG")
        return self


class AssetInfo(Schema):
    """Maße der aufrechten Darstellung. Original = Vorschau * width / previewWidth (ebenso die Höhe)."""

    width: float
    height: float
    unit: Literal["px", "pt"]
    orientation: int
    """EXIF-Lage der gespeicherten Pixel (1 = aufrecht)"""
    pages: int
    """Die Vorschau zeigt nur die erste Seite."""
    preview_width: int
    preview_height: int


class Asset(Schema):
    id: UUID
    project_id: UUID
    kind: Literal["floorplan", "photo"]
    name: str
    content_type: ContentType
    size: int
    """Nach der Prüfung: Größe und Prüfsumme des gespeicherten Originals ohne Metadaten."""
    sha256: str
    status: Literal["pending", "ready", "rejected"]
    reason: str | None
    info: AssetInfo | None
    created_at: datetime


class AssetCreated(Schema):
    asset: Asset
    upload_url: str
    expires_at: datetime


_COLUMNS = "id, project_id, kind, name, content_type, size, sha256, status, reason, info, created_at"


def _asset(row: asyncpg.Record) -> Asset:
    fields = {name: row[name] for name in _COLUMNS.split(", ")}
    return Asset(**fields | {"info": json.loads(row["info"]) if row["info"] else None})


async def _row(scope: Scope, asset_id: UUID, lock: str = "") -> asyncpg.Record:
    row = await scope.connection.fetchrow(
        "SELECT * FROM immo.assets WHERE tenant_id = $1 AND id = $2" + lock, scope.tenant_id, asset_id)
    if row is None:
        raise not_found()
    return row


@router.post("/projects/{project_id}/assets", status_code=201)
async def create_asset(project_id: UUID, body: AssetIn, request: Request, user_id: User,
                       idempotency_key: IdempotencyKey = None) -> AssetCreated:
    """Legt die Datei an und liefert die signierte Adresse für genau diesen Inhalt (PUT, höchstens 5 Minuten)."""
    settings = request.app.state.settings
    if body.size > settings.max_upload_bytes:
        raise Problem(413, "Datei zu groß")
    once = attempt(request, "assets", idempotency_key, project_id, body)
    async with authorized(request, user_id, Action.UPLOAD, project=project_id) as scope:
        if known := await once.earlier(scope):
            return _created(request, user_id, await _row(scope, known), body)
        await quota(scope.connection, "assets", settings.max_assets_per_project,
                    "SELECT count(*) FROM immo.assets WHERE project_id = $1", project_id)
        await reserve_bytes(scope.connection, scope.tenant_id, body.size, settings.max_bytes_per_organization)
        row = await scope.connection.fetchrow(
            "INSERT INTO immo.assets (tenant_id, project_id, kind, name, content_type, size, sha256, "
            "quarantine_key, original_key, preview_key, created_by) "
            "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11) RETURNING *",
            scope.tenant_id, project_id, body.kind, body.name, body.content_type, body.size, body.sha256,
            new_key(scope.tenant_id, "quarantine"), new_key(scope.tenant_id, "original"),
            new_key(scope.tenant_id, "preview"), user_id)
        await audit(scope, "asset.created", row["id"])
        await once.remember(scope, row["id"])
    return _created(request, user_id, row, body)


def _created(request: Request, user_id: UUID, row: asyncpg.Record, body: AssetIn) -> AssetCreated:
    """Jede Antwort signiert eine neue Adresse; nach der Prüfung der Datei nimmt sie nichts mehr an."""
    expires = int(time.time()) + URL_LIFETIME_S
    url = request.app.state.store.upload_url(
        Upload(row["quarantine_key"], str(user_id), body.content_type, body.size, body.sha256, expires))
    return AssetCreated.model_validate({"asset": _asset(row), "upload_url": url, "expires_at": expires})


@router.put("/uploads/{tenant_id}/{name}", status_code=204)
async def upload(
    tenant_id: UUID, name: Annotated[str, Path(pattern=r"^[0-9a-f]{64}$")], request: Request,
    user: UUID, content_type: Annotated[ContentType, Query(alias="type")], size: Annotated[int, Query(gt=0)],
    sha256: Annotated[str, Query(pattern=r"^[0-9a-f]{64}$")], expires: int,
    signature: Annotated[str, Query(max_length=64)],
) -> Response:
    """Ziel der signierten Adresse; statt eines Tokens gilt die Signatur."""
    state = request.app.state
    grant = Upload(f"{tenant_id}/quarantine/{name}", str(user), content_type, size, sha256, expires)
    state.store.verify(grant, signature)
    if request.headers.get("content-type") != content_type:
        raise Problem(415, "Content-Type weicht vom Auftrag ab")

    async def checked() -> AsyncIterator[bytes]:
        received, digest = 0, hashlib.sha256()
        async for chunk in request.stream():
            received += len(chunk)
            if received > size:
                raise Problem(413, "Datei größer als angekündigt")
            digest.update(chunk)
            yield chunk
        if received != size or digest.hexdigest() != sha256:
            raise Problem(422, "Größe oder Prüfsumme stimmt nicht")

    async def waiting() -> bool:
        async with transaction(state.pool, state.settings.acquire_timeout_s) as connection:
            await set_tenant(connection, tenant_id)
            return bool(await connection.fetchval(
                "SELECT 1 FROM immo.assets a WHERE tenant_id = $1 AND quarantine_key = $2 AND status = 'pending' "
                "AND EXISTS (SELECT FROM immo.memberships m WHERE m.tenant_id = a.tenant_id AND m.user_id = $3 "
                "  AND m.role = ANY ($4)) FOR SHARE OF a", tenant_id, grant.key, user, list(ALLOWED[Action.UPLOAD])))

    settings = state.settings
    with (state.limiter.capped("uploads", settings.max_uploads), state.limiter.alone(("upload", name)),
          state.limiter.capped(("uploads", user), settings.uploads_per_user),
          state.limiter.capped(("uploads", tenant_id), settings.uploads_per_organization)):
        if not await waiting():
            raise not_found()
        extend_budget(request, settings.transfer_budget_s(size))
        await state.store.write(grant.key, checked())
        if not await waiting():  # inzwischen gelöscht, geprüft oder ohne Recht
            await state.store.delete([grant.key])
            raise not_found()
    return Response(status_code=204)


async def _inspect(state: Any, row: asyncpg.Record) -> dict[str, Any]:
    """Prüft das Objekt der Quarantäne und legt Original und Vorschau ab."""

    async def load() -> bytes:
        try:
            data = await whole(state.store, row["quarantine_key"])
        except FileNotFoundError:
            raise Problem(409, "Datei wurde noch nicht hochgeladen") from None
        if len(data) != row["size"] or hashlib.sha256(data).hexdigest() != row["sha256"]:
            raise Problem(422, "Datei abgewiesen: Prüfsumme stimmt nicht")
        return data

    info, preview, clean = await state.limiter.inspect(row["content_type"], load)
    await state.store.write(row["original_key"], once(clean))
    await state.store.write(row["preview_key"], once(preview))
    return {"info": AssetInfo.model_validate_json(json.dumps(
                {k: v for k, v in info.items() if k not in ("preview", "original")})).model_dump_json(by_alias=True),
            "size": len(clean), "sha256": hashlib.sha256(clean).hexdigest(), "preview_size": len(preview)}


async def _conclude(request: Request, user_id: UUID, row: asyncpg.Record, result: dict[str, Any],
                    refusal: Problem | None) -> tuple[asyncpg.Record, list[str]]:
    """Hält das Ergebnis fest; liefert die Zeile und die nicht mehr benötigten Objekte."""
    asset_id = row["id"]
    async with authorized(request, user_id, Action.UPLOAD, asset=asset_id) as scope:
        if refusal is None:
            await reserve_bytes(scope.connection, scope.tenant_id, result["preview_size"],
                                request.app.state.settings.max_bytes_per_organization)
        row = await _row(scope, asset_id, " FOR NO KEY UPDATE")
        if row["status"] == "pending":
            row = await scope.connection.fetchrow(
                "UPDATE immo.assets SET status = $3, reason = $4, info = $5, size = $6, sha256 = $7, "
                "preview_size = $8 WHERE tenant_id = $1 AND id = $2 RETURNING *",
                scope.tenant_id, asset_id, "rejected" if refusal else "ready",
                refusal.detail if refusal else None, result.get("info"), result.get("size", row["size"]),
                result.get("sha256", row["sha256"]), result.get("preview_size", 0))
            await audit(scope, "asset.rejected" if refusal else "asset.ready", asset_id)
        obsolete = [row["quarantine_key"]]
        if row["status"] == "rejected":
            obsolete += [row["original_key"], row["preview_key"]]
        await scope.connection.executemany(
            "INSERT INTO immo.object_deletions (key, tenant_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            [(key, scope.tenant_id) for key in obsolete])
    return row, obsolete


@router.post("/assets/{asset_id}/complete")
async def complete_asset(asset_id: UUID, request: Request, user_id: User) -> Asset:
    """Prüft den Upload. Erst danach ist die Datei abrufbar; eine Ablehnung ist endgültig (422)."""
    state = request.app.state
    async with authorized(request, user_id, Action.UPLOAD, asset=asset_id) as scope:
        row = await _row(scope, asset_id)
    if row["status"] == "ready":
        return _asset(row)
    if row["status"] == "rejected":
        raise Problem(422, row["reason"])
    result: dict[str, Any] = {}
    refusal: Problem | None = None
    extend_budget(request, state.settings.transfer_timeout_s)
    with state.limiter.alone(("inspect", asset_id)):
        try:
            result = await _inspect(state, row)
        except Problem as problem:
            if problem.status != 422:
                raise
            refusal = problem
        try:
            row, obsolete = await _conclude(request, user_id, row, result, refusal)
        except Problem as problem:
            if problem.status == 404:  # inzwischen gelöscht: eben Geschriebenes nicht bis zum Aufräumen liegen lassen
                await delete_objects(state, [row["original_key"], row["preview_key"]])
            raise
    await delete_objects(state, obsolete)
    if row["status"] == "rejected":
        raise Problem(422, row["reason"])
    return _asset(row)


@router.get("/projects/{project_id}/assets")
async def list_assets(project_id: UUID, request: Request, user_id: User,
                      limit: Limit = 50, cursor: UUID = NIL) -> Page[Asset]:
    async with authorized(request, user_id, Action.READ_CONTENT, project=project_id) as scope:
        rows = await scope.connection.fetch(
            f"SELECT {_COLUMNS} FROM immo.assets "
            "WHERE tenant_id = $1 AND project_id = $2 AND id > $3 ORDER BY id LIMIT $4",
            scope.tenant_id, project_id, cursor, limit + 1)
    return page([_asset(r) for r in rows], limit, "id")


@router.get("/assets/{asset_id}")
async def get_asset(asset_id: UUID, request: Request, user_id: User) -> Asset:
    async with authorized(request, user_id, Action.READ_CONTENT, asset=asset_id) as scope:
        return _asset(await _row(scope, asset_id))


async def _deliver(request: Request, user_id: UUID, asset_id: UUID, action: Action) -> Response:
    """Auslieferung durch die API selbst: Rechte je Abruf, protokolliert, keine Adresse des Objekts."""
    preview = action is Action.VIEW_PREVIEW
    async with authorized(request, user_id, action, asset=asset_id) as scope:
        row = await _row(scope, asset_id)
        if row["status"] != "ready":
            raise Problem(409, "Datei ist nicht geprüft")
        await audit(scope, "asset.previewed" if preview else "asset.downloaded", asset_id)
    try:
        size, chunks = await request.app.state.store.read(row["preview_key" if preview else "original_key"])
    except FileNotFoundError:
        raise not_found() from None
    extend_budget(request, request.app.state.settings.transfer_budget_s(size))
    disposition = "inline" if preview else f"attachment; filename*=UTF-8''{quote(row['name'], safe='')}"
    return StreamingResponse(chunks, media_type="image/png" if preview else row["content_type"], headers={
        **FILE_HEADERS, "Content-Length": str(size), "Content-Disposition": disposition})


@router.get("/assets/{asset_id}/preview", response_class=Response)
async def preview_asset(asset_id: UUID, request: Request, user_id: User) -> Response:
    return await _deliver(request, user_id, asset_id, Action.VIEW_PREVIEW)


@router.get("/assets/{asset_id}/original", response_class=Response)
async def download_original(asset_id: UUID, request: Request, user_id: User) -> Response:
    return await _deliver(request, user_id, asset_id, Action.DOWNLOAD_ORIGINAL)


@router.delete("/assets/{asset_id}", status_code=204)
async def delete_asset(asset_id: UUID, request: Request, user_id: User) -> Response:
    """Beendet vorsorglich alle Freigaben des Projekts; `X-Ended-Shares` nennt ihre Zahl."""
    return await delete(request, user_id, "asset", asset_id)
