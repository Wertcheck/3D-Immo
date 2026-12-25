"""Gebäude, Revisionen, Operationen. Die Domänenlogik liegt in immo_model."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request
from immo_model.history import History, Revision, commit, new_history
from immo_model.model import Item, Level, Measurement, Meta, Provenance, attributes, replace
from immo_model.operations import AddElement, Operation, OperationRejected
from pydantic import Field, TypeAdapter, ValidationError

from .access import Action, Scope, User, authorized
from .limits import quota
from .problems import Problem, not_found
from .schemas import NIL, Limit, NameIn, Page, Schema, page

router = APIRouter(prefix="/v1", tags=["building"])

_operation: TypeAdapter[Operation] = TypeAdapter(Operation)

#: Setzt ausschliesslich der Server; Angaben des Clients werden verworfen (beide Schreibweisen).
SERVER_FIELDS = frozenset({"author", "userId", "user_id", "at", "baseRevision", "base_revision", "meta"})


class BuildingSummary(Schema):
    id: UUID
    project_id: UUID
    name: str
    revision: str


class BuildingOut(BuildingSummary):
    model: dict[str, Any]


class RevisionSummary(Schema):
    seq: int
    id: str
    parent_id: str | None
    created_by: UUID


class RevisionOut(Schema):
    id: str
    parent_id: str | None
    model: dict[str, Any]


class OperationsIn(Schema):
    base_revision: str = Field(max_length=100)
    operations: Annotated[list[dict[str, Any]], Field(min_length=1, max_length=100)]


def _model(revision: Revision) -> dict[str, Any]:
    return revision.snapshot.model_dump(mode="json", by_alias=True)


def _parse(document: str) -> tuple[Revision, dict[str, Any]]:
    revision = Revision.model_validate_json(document)
    return revision, _model(revision)


async def _store(scope: Scope, building_id: UUID, seq: int, revision: Revision, limit: int) -> None:
    document = revision.model_dump_json(by_alias=True)
    if len(document.encode()) > limit:
        raise Problem(422, "Building Model überschreitet die Größengrenze")
    await scope.connection.execute(
        "INSERT INTO immo.revisions (tenant_id, building_id, seq, id, parent_id, document, created_by) "
        "VALUES ($1,$2,$3,$4,$5,$6,$7)",
        scope.tenant_id, building_id, seq, revision.id, revision.parent_id, document, scope.user_id)


async def _head(scope: Scope, building_id: UUID) -> str:
    document = await scope.connection.fetchval(
        "SELECT r.document FROM immo.buildings b JOIN immo.revisions r "
        "ON r.tenant_id = b.tenant_id AND r.building_id = b.id AND r.seq = b.head_seq "
        "WHERE b.tenant_id = $1 AND b.id = $2", scope.tenant_id, building_id)
    return str(document)


@router.post("/projects/{project_id}/buildings", status_code=201)
async def create_building(project_id: UUID, body: NameIn, request: Request, user_id: User) -> BuildingOut:
    async with authorized(request, user_id, Action.EDIT_MODEL, project=project_id) as scope:
        await quota(scope.connection, "buildings", request.app.state.settings.max_buildings_per_project,
                    "SELECT count(*) FROM immo.buildings WHERE project_id = $1", project_id)
        building_id = uuid4()
        revision = new_history(str(building_id), body.name).head
        await scope.connection.execute(
            "INSERT INTO immo.buildings (id, tenant_id, project_id, name, head_seq, head_revision) "
            "VALUES ($1,$2,$3,$4,0,$5)", building_id, scope.tenant_id, project_id, body.name, revision.id)
        await _store(scope, building_id, 0, revision, request.app.state.settings.max_model_bytes)
    return BuildingOut(id=building_id, project_id=project_id, name=body.name,
                       revision=revision.id, model=_model(revision))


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
        row = await scope.connection.fetchrow(
            "SELECT project_id, name FROM immo.buildings WHERE tenant_id = $1 AND id = $2",
            scope.tenant_id, building_id)
        document = await _head(scope, building_id)
    revision, model = await request.app.state.limiter.compute(_parse, document)
    return BuildingOut(id=building_id, project_id=row["project_id"], name=row["name"],
                       revision=revision.id, model=model)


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


@router.get("/buildings/{building_id}/revisions/{revision_id}")
async def get_revision(building_id: UUID, revision_id: str, request: Request, user_id: User) -> RevisionOut:
    async with authorized(request, user_id, Action.READ_CONTENT, building=building_id) as scope:
        document = None
        if len(revision_id) <= 100 and revision_id.isascii() and revision_id.isprintable():
            document = await scope.connection.fetchval(
                "SELECT document FROM immo.revisions WHERE tenant_id = $1 AND building_id = $2 AND id = $3",
                scope.tenant_id, building_id, revision_id)
        if document is None:
            raise not_found()
    revision, model = await request.app.state.limiter.compute(_parse, document)
    return RevisionOut(id=revision.id, parent_id=revision.parent_id, model=model)


def _stamp(element: Item | Level, at: str) -> Item | Level:
    """Ersetzt jede vom Client gelieferte Herkunft im Element, bevor die Operation gespeichert wird."""
    measured = isinstance(element, Measurement)
    meta = Meta(
        provenance=Provenance(method="user_measurement" if measured else "manual", created_at=at),
        confidence=1.0, verification="measured" if measured else "user_confirmed")
    changes: dict[str, Any] = {"existence": meta}
    for name, current in attributes(element):
        changes[name] = type(current)(value=current.value, **dict(meta))
    return replace(element, **changes)


def _apply(document: str, body: OperationsIn, user_id: UUID) -> tuple[Revision, dict[str, Any]]:
    head = Revision.model_validate_json(document)
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    operations: list[Operation] = []
    for raw in body.operations:
        data = {k: v for k, v in raw.items() if k not in SERVER_FIELDS}
        data |= {"author": "user", "userId": str(user_id), "at": at, "baseRevision": head.id}
        operation = _operation.validate_json(json.dumps(data))
        if isinstance(operation, AddElement):
            operation = replace(operation, element=_stamp(operation.element, at))
        operations.append(operation)
    revision = commit(History(revisions=(head,)), *operations).head
    return revision, _model(revision)


@router.post("/buildings/{building_id}/operations", status_code=201)
async def apply_operations(building_id: UUID, body: OperationsIn, request: Request, user_id: User) -> BuildingOut:
    """Alle Operationen atomar als eine neue Revision; veraltete baseRevision = 409."""
    async with authorized(request, user_id, Action.EDIT_MODEL, building=building_id) as scope:
        row = await scope.connection.fetchrow(
            "SELECT project_id, name, head_seq, head_revision FROM immo.buildings "
            "WHERE tenant_id = $1 AND id = $2 FOR NO KEY UPDATE", scope.tenant_id, building_id)
        if body.base_revision != row["head_revision"]:
            raise Problem(409, "Veraltete Basisrevision", currentRevision=row["head_revision"])
        if row["head_seq"] >= request.app.state.settings.max_revisions_per_building:
            raise Problem(403, "Kontingent erreicht")
        document = await _head(scope, building_id)
        try:
            revision, model = await request.app.state.limiter.compute(
                _apply, document, body, user_id, exclusive=user_id)
        except ValidationError as error:
            errors = [{"loc": [str(p) for p in e["loc"]], "msg": e["msg"]} for e in error.errors()[:20]]
            raise Problem(422, "Ungültige Operation", errors=errors) from None
        except OperationRejected as error:
            raise Problem(422, f"Operation abgewiesen: {error.reason[:500]}",
                          violations=[str(v)[:300] for v in error.violations[:20]]) from None
        except (UnicodeError, RecursionError, ValueError):
            raise Problem(422, "Ungültige Operation") from None
        seq = row["head_seq"] + 1
        await _store(scope, building_id, seq, revision, request.app.state.settings.max_model_bytes)
        await scope.connection.execute(
            "UPDATE immo.buildings SET head_seq = $3, head_revision = $4 WHERE tenant_id = $1 AND id = $2",
            scope.tenant_id, building_id, seq, revision.id)
    return BuildingOut(id=building_id, project_id=row["project_id"], name=row["name"],
                       revision=revision.id, model=model)
