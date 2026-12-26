"""Analyse von Grundrissen und ihre Übernahme als neue Etage. Nichts wird ohne Nutzeraktion übernommen."""

from __future__ import annotations

from datetime import datetime
from math import hypot
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

import asyncpg  # type: ignore[import-untyped]
from fastapi import APIRouter, Request, Response
from immo_floorplan import Analysis
from immo_floorplan.analysis import VERSION
from pydantic import Field

from . import proposing
from .access import Action, Scope, User, audit, authorized
from .building import (
    BuildingOut, RevisionId, UncheckedDeletion, append, building_head, head_document, latest_conflicts,
)
from .limits import extend_budget
from .problems import Problem, not_found
from .schemas import NIL, Limit, Page, Schema, page

router = APIRouter(prefix="/v1", tags=["analyses"])

Point = tuple[float, float]


class PlanWall(Schema):
    a: Point
    b: Point
    thickness: float
    confidence: float
    """Heuristik, nicht kalibriert: nie als Wahrscheinlichkeit anzeigen."""


class PlanOpening(Schema):
    kind: Literal["door", "window", "passage"]
    a: Point
    b: Point
    confidence: float


class PlanScaleHint(Schema):
    ratio: int
    """Gelesene Angabe 1:ratio; nur ein Hinweis, wird nicht angewendet."""
    mm_per_unit: float


class PlanResult(Schema):
    """Koordinaten der aufrechten Originaldarstellung wie `Asset.info`: Ursprung oben links, y nach unten."""

    unit: Literal["px", "pt"]
    width: float
    height: float
    walls: list[PlanWall]
    openings: list[PlanOpening]
    rooms: list[list[Point]]
    """Je Raum der äussere Ring ohne Löcher."""
    scale_hints: list[PlanScaleHint]
    warnings: list[str]


class AnalysisOut(Schema):
    id: UUID
    asset_id: UUID
    status: Literal["queued", "running", "done", "failed"]
    method: str
    reason: str | None
    result: PlanResult | None
    applied_level_ids: list[str]
    """Daraus angelegte Etagen, neueste zuerst, höchstens 100. Kann inzwischen gelöschte oder zurückgenommene nennen."""
    created_at: datetime
    finished_at: datetime | None


class Include(Schema):
    """Wände und Knoten werden immer übernommen."""

    openings: bool = True
    rooms: bool = True


class ApplyIn(Schema):
    building_id: UUID
    base_revision: RevisionId
    include: Include = Include()


class RejectedElement(Schema):
    element_id: str
    element_type: str
    reason: str


class Applied(Schema):
    building: BuildingOut
    level_id: str
    applied_level_ids: list[str]
    """Wie `Analysis.appliedLevelIds`, einschliesslich dieser Etage."""
    conflict_ids: list[str]
    """Offene Rückfragen zu früher Gelöschtem; Inhalte unter GET /buildings/{id}/conflicts."""
    rejected: Annotated[list[RejectedElement], Field(max_length=2000)]
    """Nicht übernommen, z. B. eine Tür in einer strittigen Wand. Abgewähltes steht hier nicht."""
    unchecked_deletions: list[UncheckedDeletion]
    """Früher Gelöschtes, das hier unbemerkt wieder dabei sein könnte. Bleibt unter GET /buildings/{id}/hints."""


def _display(document: str) -> PlanResult:
    found = Analysis.model_validate_json(document)
    points = [(v.x, v.y) for v in found.vertices]
    openings = []
    for o in found.openings:
        wall = found.walls[o.wall]
        (ax, ay), (bx, by) = points[wall.start], points[wall.end]
        length = hypot(bx - ax, by - ay) or 1.0
        a, b = ((round(ax + (bx - ax) * d / length, 2), round(ay + (by - ay) * d / length, 2))
                for d in (o.offset, o.offset + o.width))
        openings.append(PlanOpening(kind=o.kind, a=a, b=b, confidence=o.confidence))
    return PlanResult(
        unit=found.unit, width=found.width, height=found.height, openings=openings,
        walls=[PlanWall(a=points[w.start], b=points[w.end], thickness=w.thickness, confidence=w.confidence)
               for w in found.walls],
        rooms=[[points[v] for v in room.rings[0]] for room in found.rooms],
        scale_hints=[PlanScaleHint(ratio=h.ratio, mm_per_unit=h.mm_per_unit) for h in found.scale_hints],
        warnings=list(found.warnings))


_COLUMNS = "id, asset_id, status, method, reason, result, applied_level_ids, created_at, finished_at"
MAX_APPLIED = 100


def _out(row: asyncpg.Record) -> AnalysisOut:
    fields = {name: row[name] for name in _COLUMNS.split(", ")}
    return AnalysisOut(**fields | {"result": _display(row["result"]) if row["result"] else None})


async def _quota(scope: Scope, settings: Any) -> None:
    """Unter Sperre je Person, dann je Organisation, bis Transaktionsende."""
    load = await scope.connection.fetchrow(
        "SELECT * FROM immo.analysis_load($1, $2)", scope.tenant_id, scope.user_id)
    if (load["user_active"] >= settings.active_analyses_per_user
            or load["tenant_active"] >= settings.active_analyses_per_organization):
        raise Problem(429, "Zu viele laufende Analysen", {"Retry-After": "10"})
    if (load["user_recent"] >= settings.daily_analyses_per_user
            or load["tenant_recent"] >= settings.daily_analyses_per_organization):
        raise Problem(429, "Tageskontingent für Analysen erreicht", {"Retry-After": "3600"})


@router.post("/assets/{asset_id}/analyses", status_code=202)
async def request_analysis(asset_id: UUID, request: Request, user_id: User) -> AnalysisOut:
    """Eine Analyse je Datei und Verfahrensversion. Nur eine gescheiterte wird neu gestartet, unter derselben ID."""
    state = request.app.state
    async with authorized(request, user_id, Action.EDIT_MODEL, asset=asset_id) as scope:
        for key in (f"analyses:{user_id}", f"analyses:{scope.tenant_id}"):
            await scope.connection.execute("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", key)
        row = await scope.connection.fetchrow(
            f"SELECT {_COLUMNS} FROM immo.analyses WHERE tenant_id = $1 AND asset_id = $2 AND method = $3",
            scope.tenant_id, asset_id, VERSION)
        if row is not None and row["status"] != "failed":
            return _out(row)
        asset = await scope.connection.fetchrow(
            "SELECT kind, status FROM immo.assets WHERE tenant_id = $1 AND id = $2", scope.tenant_id, asset_id)
        if asset is None:
            raise not_found()
        if asset["kind"] != "floorplan":
            raise Problem(422, "Nur Grundrisse werden ausgewertet")
        if asset["status"] != "ready":
            raise Problem(409, "Datei ist nicht geprüft")
        await _quota(scope, state.settings)
        row = await scope.connection.fetchrow(
            "INSERT INTO immo.analyses (tenant_id, asset_id, method, created_by) VALUES ($1, $2, $3, $4) "
            "ON CONFLICT (asset_id, method) DO UPDATE SET status = 'queued', reason = NULL, attempts = 0, "
            f"finished_at = NULL, created_by = excluded.created_by, created_at = now() RETURNING {_COLUMNS}",
            scope.tenant_id, asset_id, VERSION, user_id)
        await audit(scope, "analysis.requested", row["id"])
    state.analysis_wake.set()
    return _out(row)


@router.get("/assets/{asset_id}/analyses")
async def list_analyses(asset_id: UUID, request: Request, user_id: User,
                        limit: Limit = 50, cursor: UUID = NIL) -> Page[AnalysisOut]:
    async with authorized(request, user_id, Action.READ_CONTENT, asset=asset_id) as scope:
        rows = await scope.connection.fetch(
            f"SELECT {_COLUMNS} FROM immo.analyses WHERE tenant_id = $1 AND asset_id = $2 AND id > $3 "
            "ORDER BY id LIMIT $4", scope.tenant_id, asset_id, cursor, limit + 1)
    return page([_out(r) for r in rows], limit, "id")


@router.get("/analyses/{analysis_id}")
async def get_analysis(analysis_id: UUID, request: Request, user_id: User) -> AnalysisOut:
    async with authorized(request, user_id, Action.READ_CONTENT, analysis=analysis_id) as scope:
        row = await scope.connection.fetchrow(
            f"SELECT {_COLUMNS} FROM immo.analyses WHERE tenant_id = $1 AND id = $2", scope.tenant_id, analysis_id)
        if row is None:
            raise not_found()
    return _out(row)


@router.delete("/analyses/{analysis_id}", status_code=204)
async def delete_analysis(analysis_id: UUID, request: Request, user_id: User) -> Response:
    """Bricht eine wartende oder laufende Analyse ab oder verwirft ihr Ergebnis; übernommene Etagen bleiben.

    Eine laufende Rechnung endet nach höchstens etwa 2 s. Kontingent und Rang in der Warteschlange bleiben verbraucht.
    """
    async with authorized(request, user_id, Action.EDIT_MODEL, analysis=analysis_id) as scope:
        if await scope.connection.fetchval("DELETE FROM immo.analyses WHERE tenant_id = $1 AND id = $2 RETURNING 1",
                                           scope.tenant_id, analysis_id) is None:
            raise not_found()
        await audit(scope, "analysis.deleted", analysis_id)
        await scope.connection.execute("INSERT INTO immo.deletion_journal (tenant_id, kind, object_id) "
                                       "VALUES ($1, 'analysis', $2)", scope.tenant_id, analysis_id)
    request.app.state.analysis_wake.set()  # ein weiterer Auftrag derselben Person darf jetzt laufen
    return Response(status_code=204)


@router.post("/analyses/{analysis_id}/apply", status_code=201)
async def apply_analysis(analysis_id: UUID, body: ApplyIn, request: Request, response: Response,
                         user_id: User) -> Applied:
    """Übernimmt die Erkennung als neue Etage ohne Massstab; veraltete baseRevision = 409.

    Autor, Quelle, Methode, Massstabsstatus und Zeit setzt der Server.
    """
    state, settings = request.app.state, request.app.state.settings
    level_id = f"lvl_{uuid4().hex}"

    async def check(scope: Scope) -> asyncpg.Record:
        row = await scope.connection.fetchrow(
            "SELECT a.status, a.asset_id, s.project_id FROM immo.analyses a JOIN immo.assets s "
            "ON s.tenant_id = a.tenant_id AND s.id = a.asset_id WHERE a.tenant_id = $1 AND a.id = $2",
            scope.tenant_id, analysis_id)
        if row is None:
            raise not_found()
        head = await building_head(scope, body.building_id)
        if head["project_id"] != row["project_id"]:
            raise not_found()
        if row["status"] != "done":
            raise Problem(409, "Analyse ist nicht fertig")
        await building_head(scope, body.building_id, base=body.base_revision,
                            max_revisions=settings.max_revisions_per_building - 1)  # es können zwei werden
        return row

    async def load() -> tuple[Any, ...]:
        async with authorized(request, user_id, Action.EDIT_MODEL, analysis=analysis_id) as scope:
            row = await check(scope)
            result = await scope.connection.fetchval(
                "SELECT result FROM immo.analyses WHERE tenant_id = $1 AND id = $2", scope.tenant_id, analysis_id)
            return (await head_document(scope, body.building_id), result,
                    await latest_conflicts(scope, body.building_id, 2 * settings.max_model_bytes),
                    str(user_id), str(analysis_id), str(row["asset_id"]), level_id, body.include.model_dump())

    applied: list[str] = []

    async def confirm(scope: Scope) -> None:  # inzwischen könnten Datei oder Analyse gelöscht sein
        await check(scope)
        levels = await scope.connection.fetchval(
            "UPDATE immo.analyses SET applied_level_ids = (ARRAY[$3::text] || applied_level_ids)[1:$4] "
            "WHERE tenant_id = $1 AND id = $2 RETURNING applied_level_ids",
            scope.tenant_id, analysis_id, level_id, MAX_APPLIED)
        if levels is None:
            raise not_found()
        applied.extend(levels)
        await audit(scope, "analysis.applied", analysis_id)

    async with authorized(request, user_id, Action.EDIT_MODEL, analysis=analysis_id) as scope:
        await check(scope)
    extend_budget(request, 2 * settings.apply_timeout_s + settings.request_timeout_s)
    done = await state.limiter.accept(user_id, scope.tenant_id, proposing.accept, load)
    building = await append(request, response, user_id, body.building_id, body.base_revision, *done["revisions"],
                            confirm=confirm)
    return Applied(building=building, level_id=level_id, applied_level_ids=applied, conflict_ids=done["conflictIds"],
                   rejected=[RejectedElement(**r) for r in done["rejected"]],
                   unchecked_deletions=[UncheckedDeletion(**d) for d in done["uncheckedDeletions"]])
