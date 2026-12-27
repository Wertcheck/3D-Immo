"""Gestaltungsvarianten, Katalog, Vorschläge und Exporte. Die Logik liegt in immo_interior und immo_geometry."""

from __future__ import annotations

import json
from base64 import b64decode
from collections.abc import Collection
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

import asyncpg  # type: ignore[import-untyped]
import immo_interior as interior
from fastapi import APIRouter, Path, Query, Request, Response
from pydantic import Field

from . import designing
from .access import Action, Scope, User, audit, authorized
from .building import head_document
from .config import Settings
from .deletion import check_deletable, confirm_deletions, delete, note_contents, note_parts
from .designing import parts
from .idempotency import Attempt, IdempotencyKey, attempt
from .limits import Load, quota, reserve_bytes
from .problems import Problem, not_found
from .schemas import FILE_HEADERS, NIL, ElementId, Limit, NameIn, Page, Schema, page

router = APIRouter(prefix="/v1", tags=["design"])

MEDIA = {"plan_svg": "image/svg+xml", "plan_pdf": "application/pdf", "model_glb": "model/gltf-binary"}
_CATALOG = interior.dump(interior.catalog())
Author = Literal["user", "assistant"]
RevisionNumber = Annotated[int, Field(ge=0, le=2**31 - 1)]


class VariantSummary(Schema):
    id: UUID
    name: str
    building_id: UUID
    revision: int
    building_revision_id: str


class VariantView(Schema):
    variant: dict[str, Any]
    """`immo_interior.Variant`"""
    resolved: dict[str, Any]
    """`immo_interior.Resolved`, berechnet gegen den aktuellen Stand des Gebäudes"""
    report: dict[str, Any]
    """`immo_interior.Report`; `stale` heisst: zuerst RebaseVariant"""


class VariantRevision(Schema):
    revision: int
    building_revision_id: str
    author: Author
    """`assistant`: übernommener Vorschlag; `createdBy` ist auch dann die Person, die ihn übernahm."""
    restored_from: int | None
    """Bei undo und restore die Revision, deren Stand wiederhergestellt wurde."""
    created_by: UUID
    created_at: datetime


class VariantUndoIn(Schema):
    base_revision: RevisionNumber


class VariantRestoreIn(VariantUndoIn):
    revision: RevisionNumber


class DesignOperationsIn(VariantUndoIn):
    operations: Annotated[list[dict[str, Any]], Field(min_length=1, max_length=200)]
    assistant_proposal: bool = False
    """Übernahme eines Vorschlags: gilt als Autor `assistant` und darf Gesperrtes nicht anfassen."""


class SuggestIn(Schema):
    space_id: ElementId
    wishes: dict[str, Any] = {}
    """`immo_interior.Wishes`"""


async def variant_row(scope: Scope, variant_id: UUID, building_id: UUID | None = None) -> asyncpg.Record:
    row = await scope.connection.fetchrow(
        "SELECT id, building_id, revision, document FROM immo.variants "
        "WHERE tenant_id = $1 AND id = $2 AND ($3::uuid IS NULL OR building_id = $3)",
        scope.tenant_id, variant_id, building_id)
    if row is None:
        raise not_found()
    return row


def _stale(revision: int) -> Problem:
    return Problem(409, "Veraltete Basisrevision", currentRevision=revision)


async def _writable(scope: Scope, variant_id: UUID, base: int, settings: Settings) -> asyncpg.Record:
    """Prüft Basisrevision und Zahl der Revisionen, bevor gerechnet wird."""
    row = await scope.connection.fetchrow("SELECT building_id, revision FROM immo.variants "
                                          "WHERE tenant_id = $1 AND id = $2", scope.tenant_id, variant_id)
    if row is None:
        raise not_found()
    if row["revision"] != base:
        raise _stale(row["revision"])
    if base + 1 >= settings.max_revisions_per_variant:
        raise Problem(403, "Kontingent erreicht")
    return row


def _checked(variant: dict[str, Any], limit: int) -> str:
    document = json.dumps(variant, ensure_ascii=False, separators=(",", ":"))
    if len(document.encode()) > limit:
        raise Problem(422, "Variante überschreitet die Größengrenze")
    return document


def _documents(request: Request, user_id: UUID, action: Action, variant_id: UUID, *more: Any,
               base: int | None = None) -> Load:
    """Lädt Variante und aktuellen Stand des Gebäudes, dahinter `more`."""

    async def load() -> tuple[Any, ...]:
        async with authorized(request, user_id, action, variant=variant_id) as scope:
            row = await variant_row(scope, variant_id)
            if base is not None and row["revision"] != base:
                raise _stale(row["revision"])
            return row["document"], await head_document(scope, row["building_id"]), *more

    return load


async def _record(scope: Scope, variant: dict[str, Any], document: str, author: Author = "user",
                  restored_from: int | None = None) -> None:
    """Hängt den Stand an den Verlauf an; die Variante muss es bereits geben."""
    variant_id = UUID(variant["id"])
    await scope.connection.execute(
        "INSERT INTO immo.variant_revisions (tenant_id, variant_id, revision, building_revision_id, document, author, "
        "restored_from, created_by) VALUES ($1,$2,$3,$4,$5,$6,$7,$8)", scope.tenant_id, variant_id,
        variant["revision"], variant["buildingRevisionId"], document, author, restored_from, scope.user_id)
    await scope.connection.execute("UPDATE immo.variants SET bytes = bytes + $3 WHERE tenant_id = $1 AND id = $2",
                                   scope.tenant_id, variant_id, len(document.encode()))


async def _insert(request: Request, user_id: UUID, building_id: UUID, variant: dict[str, Any],
                  once: Attempt | None = None) -> dict[str, Any]:
    settings = request.app.state.settings
    document = _checked(variant, settings.max_variant_bytes)
    async with authorized(request, user_id, Action.EDIT_DESIGN, building=building_id) as scope:
        if once and (known := await once.earlier(scope)):
            return await _current(scope, known)
        await quota(scope.connection, "variants", settings.max_variants_per_building,
                    "SELECT count(*) FROM immo.variants WHERE building_id = $1", building_id)
        await reserve_bytes(scope.connection, scope.tenant_id, 2 * len(document.encode()),
                            settings.max_bytes_per_organization)
        await scope.connection.execute(
            "INSERT INTO immo.variants (id, tenant_id, building_id, name, revision, building_revision_id, document, "
            "created_by) VALUES ($1,$2,$3,$4,$5,$6,$7,$8)", UUID(variant["id"]), scope.tenant_id, building_id,
            variant["name"], variant["revision"], variant["buildingRevisionId"], document, user_id)
        await _record(scope, variant, document)
        if once:
            await once.remember(scope, UUID(variant["id"]))
    return variant


async def _current(scope: Scope, variant_id: UUID) -> dict[str, Any]:
    variant: dict[str, Any] = json.loads((await variant_row(scope, variant_id))["document"])
    return variant


async def _append(request: Request, user_id: UUID, variant_id: UUID, base: int, result: dict[str, Any],
                  author: Author = "user", restored_from: int | None = None,
                  removed: Collection[tuple[str, str]] = ()) -> VariantView:
    """Zweite Transaktion nach der Berechnung: Rechte, Stand und Kontingente erneut prüfen, dann anhängen."""
    settings, variant = request.app.state.settings, result["variant"]
    size = len(_checked(variant, settings.max_variant_bytes).encode())
    async with authorized(request, user_id, Action.EDIT_DESIGN, variant=variant_id) as scope:
        before = await scope.connection.fetchval(
            "SELECT document FROM immo.variants WHERE tenant_id = $1 AND id = $2", scope.tenant_id, variant_id) or "{}"
        await reserve_bytes(scope.connection, scope.tenant_id, 2 * size - len(before.encode()),
                            settings.max_bytes_per_organization)
        name = await scope.connection.fetchval(
            "SELECT name FROM immo.variants WHERE tenant_id = $1 AND id = $2 FOR NO KEY UPDATE",
            scope.tenant_id, variant_id)
        await _writable(scope, variant_id, base, settings)
        # Basisrevision geprüft und Zeile gesperrt: `before` ist der Vorgänger (höchstens umbenannt)
        old, new = parts(json.loads(before)), parts(variant)
        gone = [("deleted", *part) for part in old if part not in new or part in removed]
        if gone:
            check_deletable(request)
        await note_parts(scope, variant_id, gone)
        noted = len(gone)
        if restored_from is not None:  # sonst ist Gleichnamiges etwas Neues, und das Alte bleibt gelöscht
            noted += await note_contents(scope, variant_id, old, new)
        variant["name"] = name  # gehört nicht zum Verlauf und kann sich während der Rechnung geändert haben
        document = _checked(variant, settings.max_variant_bytes)
        await scope.connection.execute(
            "UPDATE immo.variants SET revision = $3, building_revision_id = $4, document = $5 "
            "WHERE tenant_id = $1 AND id = $2", scope.tenant_id, variant_id, variant["revision"],
            variant["buildingRevisionId"], document)
        await _record(scope, variant, document, author, restored_from)
    if noted:
        await confirm_deletions(request)
    return VariantView(**result)


@router.get("/catalog")
async def get_catalog(_: User) -> dict[str, Any]:
    """`immo_interior.Catalog`; für alle gleich, ohne Mandantendaten."""
    return _CATALOG


@router.post("/buildings/{building_id}/variants", status_code=201)
async def create_variant(building_id: UUID, body: NameIn, request: Request, user_id: User,
                         idempotency_key: IdempotencyKey = None) -> dict[str, Any]:
    """Leere Variante auf dem aktuellen Stand; Antwort `immo_interior.Variant`."""
    once = attempt(request, "variants", idempotency_key, building_id, body)
    async with authorized(request, user_id, Action.EDIT_DESIGN, building=building_id) as scope:
        if known := await once.earlier(scope):
            return await _current(scope, known)

    async def load() -> tuple[str, ...]:
        async with authorized(request, user_id, Action.EDIT_DESIGN, building=building_id) as scope:
            return str(uuid4()), body.name, await head_document(scope, building_id)

    variant = await request.app.state.limiter.compute(user_id, designing.create, load)
    return await _insert(request, user_id, building_id, variant, once)


@router.get("/buildings/{building_id}/variants")
async def list_variants(building_id: UUID, request: Request, user_id: User,
                        limit: Limit = 50, cursor: UUID = NIL) -> Page[VariantSummary]:
    async with authorized(request, user_id, Action.READ_CONTENT, building=building_id) as scope:
        rows = await scope.connection.fetch(
            "SELECT id, name, building_id, revision, building_revision_id FROM immo.variants "
            "WHERE tenant_id = $1 AND building_id = $2 AND id > $3 ORDER BY id LIMIT $4",
            scope.tenant_id, building_id, cursor, limit + 1)
    return page([VariantSummary.model_validate(dict(r)) for r in rows], limit, "id")


@router.get("/variants/{variant_id}")
async def get_variant(variant_id: UUID, request: Request, user_id: User) -> VariantView:
    async with authorized(request, user_id, Action.READ_CONTENT, variant=variant_id):
        pass  # Unberechtigte belegen keinen Platz in der Warteschlange
    return VariantView(**await request.app.state.limiter.read(
        user_id, designing.view, _documents(request, user_id, Action.READ_CONTENT, variant_id)))


@router.get("/variants/{variant_id}/check")
async def check_variant(variant_id: UUID, request: Request, user_id: User) -> dict[str, Any]:
    """Nur `report` aus GET /variants/{id}."""
    return (await get_variant(variant_id, request, user_id)).report


@router.delete("/variants/{variant_id}", status_code=204)
async def delete_variant(variant_id: UUID, request: Request, user_id: User) -> Response:
    """Beendet auch Freigaben, die diese Variante enthalten."""
    return await delete(request, user_id, "variant", variant_id)


@router.post("/variants/{variant_id}/duplicate", status_code=201)
async def duplicate_variant(variant_id: UUID, body: NameIn, request: Request, user_id: User) -> dict[str, Any]:
    async with authorized(request, user_id, Action.EDIT_DESIGN, variant=variant_id) as scope:
        building_id = await scope.connection.fetchval(
            "SELECT building_id FROM immo.variants WHERE tenant_id = $1 AND id = $2", scope.tenant_id, variant_id)

    async def load() -> tuple[str, ...]:
        async with authorized(request, user_id, Action.EDIT_DESIGN, variant=variant_id) as scope:
            return (await variant_row(scope, variant_id))["document"], str(uuid4()), body.name

    variant = await request.app.state.limiter.compute(user_id, designing.duplicate, load)
    return await _insert(request, user_id, building_id, variant)


@router.patch("/variants/{variant_id}")
async def rename_variant(variant_id: UUID, body: NameIn, request: Request, user_id: User) -> VariantSummary:
    """Der Name gehört nicht zum Verlauf: keine neue Revision, und undo oder restore ändern ihn nicht."""
    settings = request.app.state.settings
    async with authorized(request, user_id, Action.EDIT_DESIGN, variant=variant_id) as scope:
        await reserve_bytes(scope.connection, scope.tenant_id, len(json.dumps(body.name, ensure_ascii=False).encode()),
                            settings.max_bytes_per_organization)
        document = await scope.connection.fetchval(
            "SELECT document FROM immo.variants WHERE tenant_id = $1 AND id = $2 FOR NO KEY UPDATE",
            scope.tenant_id, variant_id)
        if document is None:
            raise not_found()
        document = _checked(json.loads(document) | {"name": body.name}, settings.max_variant_bytes)
        row = await scope.connection.fetchrow(
            "UPDATE immo.variants SET name = $3, document = $4 WHERE tenant_id = $1 AND id = $2 "
            "RETURNING id, name, building_id, revision, building_revision_id",
            scope.tenant_id, variant_id, body.name, document)
    return VariantSummary.model_validate(dict(row))


@router.get("/variants/{variant_id}/revisions")
async def list_variant_revisions(variant_id: UUID, request: Request, user_id: User, limit: Limit = 50,
                                 cursor: Annotated[int, Query(ge=-1, le=2**31 - 1)] = -1) -> Page[VariantRevision]:
    """Aufsteigend; die neuesten n beginnen bei `cursor = revision - n`."""
    async with authorized(request, user_id, Action.READ_CONTENT, variant=variant_id) as scope:
        rows = await scope.connection.fetch(
            "SELECT revision, building_revision_id, author, restored_from, created_by, created_at "
            "FROM immo.variant_revisions WHERE tenant_id = $1 AND variant_id = $2 AND revision > $3 "
            "ORDER BY revision LIMIT $4", scope.tenant_id, variant_id, cursor, limit + 1)
    return page([VariantRevision.model_validate(dict(r)) for r in rows], limit, "revision")


@router.post("/variants/{variant_id}/operations")
async def apply_design(variant_id: UUID, body: DesignOperationsIn, request: Request, user_id: User) -> VariantView:
    """Alles oder nichts; geprüft gegen den aktuellen Stand des Gebäudes."""
    state = request.app.state
    async with authorized(request, user_id, Action.EDIT_DESIGN, variant=variant_id) as scope:
        await _writable(scope, variant_id, body.base_revision, state.settings)
    result = await state.limiter.compute(user_id, designing.operate, _documents(
        request, user_id, Action.EDIT_DESIGN, variant_id, body.operations, body.assistant_proposal,
        base=body.base_revision))
    return await _append(request, user_id, variant_id, body.base_revision, result,
                         "assistant" if body.assistant_proposal else "user",
                         removed=designing.removed(body.operations))


async def _restore(request: Request, user_id: UUID, variant_id: UUID, base: int, wanted: int,
                   missing: Problem) -> VariantView:
    """Früherer Stand als neue Revision. Beruht er auf einem älteren Gebäude, meldet `report.stale` das."""
    settings = request.app.state.settings

    async def load() -> tuple[Any, ...]:
        async with authorized(request, user_id, Action.EDIT_DESIGN, variant=variant_id) as scope:
            row = await _writable(scope, variant_id, base, settings)
            document = await scope.connection.fetchval(
                "SELECT document FROM immo.variant_revisions WHERE tenant_id = $1 AND variant_id = $2 "
                "AND revision = $3", scope.tenant_id, variant_id, wanted)
            if document is None:
                raise missing
            return document, base + 1, await head_document(scope, row["building_id"])

    async with authorized(request, user_id, Action.EDIT_DESIGN, variant=variant_id) as scope:
        await _writable(scope, variant_id, base, settings)
    result = await request.app.state.limiter.compute(user_id, designing.restored, load)
    return await _append(request, user_id, variant_id, base, result, restored_from=wanted)


@router.post("/variants/{variant_id}/undo")
async def undo_variant(variant_id: UUID, body: VariantUndoIn, request: Request, user_id: User) -> VariantView:
    """Wie bei Gebäuden: nimmt die letzte Revision zurück, erneutes undo hebt das auf. Weiter zurück: restore."""
    return await _restore(request, user_id, variant_id, body.base_revision, body.base_revision - 1,
                          Problem(422, "Nichts rückgängig zu machen"))


@router.post("/variants/{variant_id}/restore")
async def restore_variant(variant_id: UUID, body: VariantRestoreIn, request: Request, user_id: User) -> VariantView:
    return await _restore(request, user_id, variant_id, body.base_revision, body.revision, not_found())


@router.post("/variants/{variant_id}/suggest")
async def suggest_design(variant_id: UUID, body: SuggestIn, request: Request, user_id: User) -> dict[str, Any]:
    """`immo_interior.DesignProposal`; ändert nichts. Der Wunschtext verlässt den Server nicht."""
    async with authorized(request, user_id, Action.EDIT_DESIGN, variant=variant_id):
        pass
    proposal: dict[str, Any] = await request.app.state.limiter.compute(user_id, designing.suggest, _documents(
        request, user_id, Action.EDIT_DESIGN, variant_id, body.space_id, body.wishes))
    return proposal


async def _export(request: Request, user_id: UUID, building_id: UUID,
                  kind: Literal["plan_svg", "plan_pdf", "model_glb"], level_id: str | None = None,
                  variant_id: UUID | None = None) -> Response:
    async with authorized(request, user_id, Action.EXPORT_MODEL, building=building_id):
        pass

    async def load() -> tuple[str | None, ...]:
        async with authorized(request, user_id, Action.EXPORT_MODEL, building=building_id) as scope:
            design = (await variant_row(scope, variant_id, building_id))["document"] if variant_id else None
            return kind, await head_document(scope, building_id), level_id, design

    data: str = await request.app.state.limiter.read(user_id, designing.render, load)
    async with authorized(request, user_id, Action.EXPORT_MODEL, building=building_id) as scope:
        await audit(scope, f"{kind}.exported", building_id)
    return Response(b64decode(data), media_type=MEDIA[kind], headers={
        **FILE_HEADERS, "Content-Disposition": f"attachment; filename=export.{kind[-3:]}"})


Level = Annotated[ElementId, Path()]


@router.get("/buildings/{building_id}/levels/{level_id}/plan.svg", response_class=Response)
async def export_plan_svg(building_id: UUID, level_id: Level, request: Request, user_id: User) -> Response:
    return await _export(request, user_id, building_id, "plan_svg", level_id)


@router.get("/buildings/{building_id}/levels/{level_id}/plan.pdf", response_class=Response)
async def export_plan_pdf(building_id: UUID, level_id: Level, request: Request, user_id: User) -> Response:
    return await _export(request, user_id, building_id, "plan_pdf", level_id)


@router.get("/buildings/{building_id}/model.glb", response_class=Response)
async def export_model(building_id: UUID, request: Request, user_id: User,
                       variant: Annotated[UUID | None, Query()] = None) -> Response:
    return await _export(request, user_id, building_id, "model_glb", variant_id=variant)
