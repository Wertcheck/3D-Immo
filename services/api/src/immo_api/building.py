"""Gebäude, Revisionen, Operationen, Undo. Die Domänenlogik liegt in immo_model (siehe modeling.py)."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

import asyncpg  # type: ignore[import-untyped]
from fastapi import APIRouter, Query, Request, Response
from pydantic import Field

from . import modeling
from .access import Action, Scope, User, authorized
from .config import Settings
from .deletion import (
    check_deletable, clear_shares, confirm_deletions, delete, end_project_shares, note_revision,
)
from .idempotency import IdempotencyKey, attempt
from .limits import extend_budget, quota, reserve_bytes
from .problems import Problem, not_found
from .schemas import NIL, Limit, NameIn, Page, Schema, page

router = APIRouter(prefix="/v1", tags=["building"])


class BuildingSummary(Schema):
    id: UUID
    project_id: UUID
    name: str
    revision: str


class BuildingOut(BuildingSummary):
    model: dict[str, Any]


class UncheckedDeletion(Schema):
    deletion_id: str
    element_type: str
    level_id: str | None
    """Etage, auf der gelöscht wurde."""
    candidates: list[str]
    """Neue Elemente, die es sein könnten, höchstens 5; leer: unbekannt."""


class ChangedBuilding(BuildingOut):
    unchecked_deletions: list[UncheckedDeletion]
    """Nach dem Kalibrieren auf dieser Etage weiter ungeklärt; sonst leer. Bleibt unter GET /buildings/{id}/hints."""


class RevisionSummary(Schema):
    seq: int
    id: str
    parent_id: str | None
    created_by: UUID


class RevisionOut(Schema):
    id: str
    parent_id: str | None
    model: dict[str, Any]


RevisionId = Annotated[str, Field(max_length=100)]


class OperationsIn(Schema):
    base_revision: RevisionId
    operations: Annotated[list[dict[str, Any]], Field(min_length=1, max_length=100)]


class UndoIn(Schema):
    base_revision: RevisionId


class RestoreIn(UndoIn):
    revision_id: RevisionId


class ConflictOut(Schema):
    id: str
    status: Literal["open", "resolved"]
    conflict: dict[str, Any]
    """`immo_model.Conflict`"""


def _model(document: str) -> dict[str, Any]:
    # vom Server geprüft gespeichert und unveränderlich: kein erneutes Validieren
    model: dict[str, Any] = json.loads(document)["snapshot"]
    return model


def _size(result: dict[str, Any]) -> int:
    return len(result["document"].encode()) + sum(len(c["document"].encode()) for c in result["conflicts"]) + (
        len(json.dumps(result["hints"])) if result.get("hints") else 0)


async def _store(scope: Scope, building_id: UUID, seq: int, result: dict[str, Any], settings: Settings) -> None:
    """Speichert eine Revision samt Konfliktständen und Hinweisen; das Gebäude muss bereits auf `seq` zeigen."""
    if len(result["document"].encode()) > settings.max_model_bytes:
        raise Problem(422, "Building Model überschreitet die Größengrenze")
    await scope.connection.execute(
        "INSERT INTO immo.revisions (tenant_id, building_id, seq, id, parent_id, document, created_by) "
        "VALUES ($1,$2,$3,$4,$5,$6,$7)",
        scope.tenant_id, building_id, seq, result["id"], result["parentId"], result["document"], scope.user_id)
    await scope.connection.executemany(
        "INSERT INTO immo.conflict_states (tenant_id, building_id, id, seq, status, resolution, document) "
        "VALUES ($1,$2,$3,$4,$5,$6,$7)",
        [(scope.tenant_id, building_id, c["id"], seq, c["status"], c["resolution"], c["document"])
         for c in result["conflicts"]])
    if hints := result.get("hints"):
        level = (scope.tenant_id, building_id, hints["levelId"], hints["scaleStamp"])
        await scope.connection.execute("DELETE FROM immo.hints WHERE tenant_id = $1 AND building_id = $2 "
                                       "AND level_id = $3 AND scale_stamp = $4", *level)
        await scope.connection.executemany(
            "INSERT INTO immo.hints (tenant_id, building_id, level_id, scale_stamp, deletion_id, element_type, "
            "deleted_level_id, candidates) VALUES ($1,$2,$3,$4,$5,$6,$7,$8)",
            [(*level, d["deletionId"], d["elementType"], d["levelId"], d["candidates"]) for d in hints["items"]])
    await scope.connection.execute(
        "UPDATE immo.buildings SET bytes = bytes + $3 WHERE tenant_id = $1 AND id = $2",
        scope.tenant_id, building_id, _size(result))


async def building_head(scope: Scope, building_id: UUID, *, base: str | None = None, lock: bool = False,
                max_revisions: int | None = None) -> asyncpg.Record:
    """Gebäude mit Kopfrevision; prüft auf Wunsch Basisrevision und Kontingent, bevor gerechnet wird."""
    row = await scope.connection.fetchrow(
        "SELECT project_id, name, head_seq, head_revision FROM immo.buildings "
        "WHERE tenant_id = $1 AND id = $2" + (" FOR NO KEY UPDATE" if lock else ""), scope.tenant_id, building_id)
    if row is None:
        raise not_found()
    if base is not None and base != row["head_revision"]:
        raise Problem(409, "Veraltete Basisrevision", currentRevision=row["head_revision"])
    if max_revisions is not None and row["head_seq"] >= max_revisions:
        raise Problem(403, "Kontingent erreicht")
    return row


async def _document(scope: Scope, building_id: UUID, seq: int) -> str:
    return str(await scope.connection.fetchval(
        "SELECT document FROM immo.revisions WHERE tenant_id = $1 AND building_id = $2 AND seq = $3",
        scope.tenant_id, building_id, seq))


async def head_document(scope: Scope, building_id: UUID) -> str:
    document = await scope.connection.fetchval(
        "SELECT r.document FROM immo.buildings b JOIN immo.revisions r "
        "ON r.tenant_id = b.tenant_id AND r.building_id = b.id AND r.seq = b.head_seq "
        "WHERE b.tenant_id = $1 AND b.id = $2", scope.tenant_id, building_id)
    if document is None:
        raise not_found()
    return str(document)


async def head_model(scope: Scope, building_id: UUID) -> dict[str, Any]:
    return _model(await head_document(scope, building_id))


async def _building(scope: Scope, building_id: UUID) -> BuildingOut:
    row = await building_head(scope, building_id)
    return BuildingOut(id=building_id, project_id=row["project_id"], name=row["name"], revision=row["head_revision"],
                       model=_model(await _document(scope, building_id, row["head_seq"])))


async def latest_conflicts(scope: Scope, building_id: UUID, limit: int) -> list[str]:
    """Letzter Stand aller Konflikte; zu viele Bytes werden abgewiesen, bevor sie geladen sind."""
    latest = ("SELECT DISTINCT ON (id) document FROM immo.conflict_states "
              "WHERE tenant_id = $1 AND building_id = $2 ORDER BY id, seq DESC")
    if await scope.connection.fetchval(f"SELECT coalesce(sum(immo.plain_size(document)), 0) FROM ({latest}) s",
                                       scope.tenant_id, building_id) > limit:
        raise Problem(422, "Zu viele Konflikte in diesem Gebäude")
    return [r["document"] for r in await scope.connection.fetch(latest, scope.tenant_id, building_id)]


async def append(request: Request, response: Response, user_id: UUID, building_id: UUID, base: str,
                 *results: dict[str, Any], action: Action = Action.EDIT_MODEL,
                 confirm: Callable[[Scope], Awaitable[None]] | None = None) -> BuildingOut:
    """Zweite Transaktion nach der Berechnung: Rechte, Kopf und Kontingente erneut prüfen, dann anhängen."""
    settings = request.app.state.settings
    source_gone, last = any(r["sourceGone"] for r in results), results[-1]
    if any(r["journal"]["splits"] or r["journal"]["vanished"] for r in results):
        check_deletable(request)
    noted = 0
    async with authorized(request, user_id, action, building=building_id) as scope:
        await reserve_bytes(scope.connection, scope.tenant_id, sum(map(_size, results)),
                            settings.max_bytes_per_organization)
        if source_gone:
            row = await building_head(scope, building_id, base=base)
            ended = await end_project_shares(scope, row["project_id"], building_id)
            response.headers["X-Ended-Shares"] = str(ended)
        row = await building_head(scope, building_id, base=base, lock=True,
                                  max_revisions=settings.max_revisions_per_building - len(results) + 1)
        if confirm is not None:
            await confirm(scope)
        for seq, result in enumerate(results, row["head_seq"] + 1):
            await _store(scope, building_id, seq, result, settings)
            noted += await note_revision(scope, building_id, **result["journal"])
        await scope.connection.execute(
            "UPDATE immo.buildings SET head_seq = $3, head_revision = $4 WHERE tenant_id = $1 AND id = $2",
            scope.tenant_id, building_id, row["head_seq"] + len(results), last["id"])
    if noted:
        await confirm_deletions(request)
    if source_gone:
        await clear_shares(request, scope.tenant_id)
    return BuildingOut(id=building_id, project_id=row["project_id"], name=row["name"],
                       revision=last["id"], model=_model(last["document"]))


@router.post("/projects/{project_id}/buildings", status_code=201)
async def create_building(project_id: UUID, body: NameIn, request: Request, user_id: User,
                          idempotency_key: IdempotencyKey = None) -> BuildingOut:
    settings, building_id = request.app.state.settings, uuid4()
    result = modeling.create(str(building_id), body.name)  # leer, deshalb ohne Rechenprozess
    once = attempt(request, "buildings", idempotency_key, project_id, body)
    async with authorized(request, user_id, Action.EDIT_MODEL, project=project_id) as scope:
        if known := await once.earlier(scope):
            return await _building(scope, known)
        await quota(scope.connection, "buildings", settings.max_buildings_per_project,
                    "SELECT count(*) FROM immo.buildings WHERE project_id = $1", project_id)
        await reserve_bytes(scope.connection, scope.tenant_id, _size(result), settings.max_bytes_per_organization)
        await scope.connection.execute(
            "INSERT INTO immo.buildings (id, tenant_id, project_id, name, head_seq, head_revision) "
            "VALUES ($1,$2,$3,$4,0,$5)", building_id, scope.tenant_id, project_id, body.name, result["id"])
        await _store(scope, building_id, 0, result, settings)
        await once.remember(scope, building_id)
    return BuildingOut(id=building_id, project_id=project_id, name=body.name,
                       revision=result["id"], model=_model(result["document"]))


@router.get("/projects/{project_id}/buildings")
async def list_buildings(project_id: UUID, request: Request, user_id: User,
                         limit: Limit = 50, cursor: UUID = NIL) -> Page[BuildingSummary]:
    async with authorized(request, user_id, Action.READ_CONTENT, project=project_id) as scope:
        rows = await scope.connection.fetch(
            "SELECT id, name, head_revision FROM immo.buildings "
            "WHERE tenant_id = $1 AND project_id = $2 AND id > $3 ORDER BY id LIMIT $4",
            scope.tenant_id, project_id, cursor, limit + 1)
    items = [BuildingSummary(id=r["id"], project_id=project_id, name=r["name"], revision=r["head_revision"])
             for r in rows]
    return page(items, limit, "id")


@router.get("/buildings/{building_id}")
async def get_building(building_id: UUID, request: Request, user_id: User) -> BuildingOut:
    async with authorized(request, user_id, Action.READ_CONTENT, building=building_id) as scope:
        return await _building(scope, building_id)


@router.delete("/buildings/{building_id}", status_code=204)
async def delete_building(building_id: UUID, request: Request, user_id: User) -> Response:
    return await delete(request, user_id, "building", building_id)


@router.get("/buildings/{building_id}/revisions")
async def list_revisions(building_id: UUID, request: Request, user_id: User,
                         limit: Limit = 50, cursor: Annotated[int, Query(ge=-1, le=2**31 - 1)] = -1,
                         ) -> Page[RevisionSummary]:
    async with authorized(request, user_id, Action.READ_CONTENT, building=building_id) as scope:
        rows = await scope.connection.fetch(
            "SELECT seq, id, parent_id, created_by FROM immo.revisions "
            "WHERE tenant_id = $1 AND building_id = $2 AND seq > $3 ORDER BY seq LIMIT $4",
            scope.tenant_id, building_id, cursor, limit + 1)
    return page([RevisionSummary.model_validate(dict(r)) for r in rows], limit, "seq")


async def _find_revision(scope: Scope, building_id: UUID, revision_id: str) -> asyncpg.Record:
    row = None
    if revision_id.isascii() and revision_id.isprintable():
        row = await scope.connection.fetchrow(
            "SELECT seq, id, parent_id, document FROM immo.revisions "
            "WHERE tenant_id = $1 AND building_id = $2 AND id = $3", scope.tenant_id, building_id, revision_id)
    if row is None:
        raise not_found()
    return row


@router.get("/buildings/{building_id}/revisions/{revision_id}")
async def get_revision(building_id: UUID, revision_id: str, request: Request, user_id: User) -> RevisionOut:
    async with authorized(request, user_id, Action.READ_CONTENT, building=building_id) as scope:
        row = await _find_revision(scope, building_id, revision_id)
    return RevisionOut(id=row["id"], parent_id=row["parent_id"], model=_model(row["document"]))


@router.get("/buildings/{building_id}/conflicts")
async def list_conflicts(building_id: UUID, request: Request, user_id: User,
                         status: Literal["open", "resolved"] | None = None, limit: Limit = 50,
                         cursor: Annotated[str, Query(max_length=128, pattern=r"^[A-Za-z0-9_.:-]*$")] = "",
                         ) -> Page[ConflictOut]:
    """Letzter Stand aller je festgehaltenen Konflikte, auch der aus dem Modell ausgelagerten."""
    async with authorized(request, user_id, Action.READ_CONTENT, building=building_id) as scope:
        rows = await scope.connection.fetch(
            "SELECT id, status, document FROM (SELECT DISTINCT ON (id) id, status, document "
            "  FROM immo.conflict_states WHERE tenant_id = $1 AND building_id = $2 AND id > $3 "
            "  ORDER BY id, seq DESC) latest WHERE $4::text IS NULL OR status = $4 ORDER BY id LIMIT $5",
            scope.tenant_id, building_id, cursor, status, limit + 1)
    return page([ConflictOut(id=r["id"], status=r["status"], conflict=json.loads(r["document"])) for r in rows],
                limit, "id")


@router.post("/buildings/{building_id}/operations", status_code=201)
async def apply_operations(building_id: UUID, body: OperationsIn, request: Request, response: Response,
                           user_id: User) -> ChangedBuilding:
    """Alle Operationen atomar als eine neue Revision; veraltete baseRevision = 409.

    Fällt dabei eine Quelle weg, enden alle Freigaben des Gebäudes; `X-Ended-Shares` nennt ihre Zahl.
    Quellen löscht nur der Owner. Kalibrieren vergleicht erkannte Elemente mit früher Gelöschtem; Treffer werden
    Konflikte. `CalibrateScale` muss die einzige Operation der Anfrage sein, sonst 422.
    """
    state = request.app.state
    action = Action.DELETE_CONTENT if any(o.get("op") == "DeleteSource" for o in body.operations) else Action.EDIT_MODEL
    calibrates = any(o.get("op") == "CalibrateScale" for o in body.operations)
    restructures = any(o.get("op") in ("DeleteLevel", "SplitWall") for o in body.operations)
    if calibrates and len(body.operations) > 1:  # sonst gälte das längere Zeitlimit auch für alles andere
        raise Problem(422, "CalibrateScale muss die einzige Operation einer Anfrage sein")
    wanted = [str(c) for o in body.operations for c in (o.get("conflictId"), o.get("conflict_id")) if c]

    async def check(scope: Scope) -> asyncpg.Record:
        return await building_head(scope, building_id, base=body.base_revision,
                           max_revisions=state.settings.max_revisions_per_building)

    async def load() -> tuple[Any, ...]:
        async with authorized(request, user_id, action, building=building_id) as scope:
            document = await _document(scope, building_id, (await check(scope))["head_seq"])
            # ausgelagerte Konflikte stehen nicht im Kopfstand
            named = [c for c in wanted if c.isascii() and c.isprintable()]
            conflicts = [r["document"] for r in await scope.connection.fetch(
                "SELECT DISTINCT ON (id) document FROM immo.conflict_states "
                "WHERE tenant_id = $1 AND building_id = $2 AND id = ANY ($3) ORDER BY id, seq DESC",
                scope.tenant_id, building_id, named)] if named else []
            # Kalibrieren fragt schon Vorgelegtes nicht erneut, DeleteLevel und SplitWall führen auch ausgelagerte Konflikte nach
            if calibrates or restructures:
                conflicts = await latest_conflicts(scope, building_id, 2 * state.settings.max_model_bytes)
            taken = [r["id"] for r in await scope.connection.fetch(
                "SELECT DISTINCT id FROM immo.conflict_states WHERE tenant_id = $1 AND building_id = $2 "
                "AND id = ANY ($3) AND resolution = 'take_proposed'", scope.tenant_id, building_id, named)
                ] if named else []
        return document, body.operations, str(user_id), conflicts, taken

    async with authorized(request, user_id, action, building=building_id) as scope:
        await check(scope)
    if calibrates:  # der erneute Vergleich braucht länger als eine Bearbeitung und darf nicht am Zeitlimit scheitern
        extend_budget(request, 2 * state.settings.apply_timeout_s + state.settings.request_timeout_s)
        result = await state.limiter.calibrate(user_id, scope.tenant_id, modeling.apply, load)
    else:
        result = await state.limiter.compute(user_id, modeling.apply, load)
    changed = await append(request, response, user_id, building_id, body.base_revision, result, action=action)
    return ChangedBuilding(**dict(changed), unchecked_deletions=[
        UncheckedDeletion(**d) for d in result["uncheckedDeletions"]])


async def _restore(request: Request, response: Response, user_id: UUID, building_id: UUID, base: str,
                   revision_id: str | None) -> BuildingOut:
    """Zielstand als neue Revision; ohne `revision_id` der Stand vor der letzten Revision."""
    settings: Settings = request.app.state.settings

    async def check(scope: Scope) -> None:
        await building_head(scope, building_id, base=base, max_revisions=settings.max_revisions_per_building)

    async def load() -> tuple[Any, ...]:
        async with authorized(request, user_id, Action.EDIT_MODEL, building=building_id) as scope:
            await check(scope)
            head = await _find_revision(scope, building_id, base)
            if revision_id is None and head["parent_id"] is None:
                raise Problem(422, "Nichts rückgängig zu machen")
            target = await _find_revision(scope, building_id, revision_id or head["parent_id"])
            # Nur seit der Zielrevision geänderte Konflikte zählen; mehr als das Doppelte einer Revision
            # wird abgewiesen.
            changed = ("FROM immo.conflict_states WHERE tenant_id = $1 AND building_id = $2 AND id IN "
                       "(SELECT id FROM immo.conflict_states WHERE tenant_id = $1 AND building_id = $2 AND seq > $3)")
            key = (scope.tenant_id, building_id, target["seq"])
            states: list[list[str]] = []
            for only in (" AND seq <= $3", ""):
                latest = f"SELECT DISTINCT ON (id) document {changed}{only} ORDER BY id, seq DESC"
                if await scope.connection.fetchval(
                        f"SELECT coalesce(sum(immo.plain_size(document)), 0) FROM ({latest}) s", *key
                        ) > 2 * settings.max_model_bytes:
                    raise Problem(422, "Zu viele geänderte Konflikte seit dieser Revision")
                states.append([r["document"] for r in await scope.connection.fetch(latest, *key)])
        return head["document"], target["document"], *states, str(user_id)

    async with authorized(request, user_id, Action.EDIT_MODEL, building=building_id) as scope:
        await check(scope)
    result = await request.app.state.limiter.compute(user_id, modeling.restore_revision, load)
    return await append(request, response, user_id, building_id, base, result)


@router.post("/buildings/{building_id}/undo", status_code=201)
async def undo(building_id: UUID, body: UndoIn, request: Request, response: Response, user_id: User) -> BuildingOut:
    """Nimmt die letzte Revision zurück; erneutes Undo hebt das wieder auf (Vertrag von immo_model)."""
    return await _restore(request, response, user_id, building_id, body.base_revision, None)


@router.post("/buildings/{building_id}/restore", status_code=201)
async def restore(building_id: UUID, body: RestoreIn, request: Request, response: Response,
                  user_id: User) -> BuildingOut:
    return await _restore(request, response, user_id, building_id, body.base_revision, body.revision_id)
