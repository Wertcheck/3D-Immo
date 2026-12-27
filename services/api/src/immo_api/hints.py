"""Hinweise auf früher Gelöschtes, das auf einer neuen Etage unbemerkt wieder dabei sein könnte.

Gespeichert werden sie mit der Revision (`building._store`). Was davon noch gilt, folgt beim Lesen aus dem Kopfstand,
damit Undo, Wiederherstellen und Löschen ohne eigene Pflege stimmen.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Request, Response

from .access import Action, User, audit, authorized
from .building import head_model
from .deletion import check_deletable, confirm_deletions, note
from .problems import not_found
from .schemas import NIL, Limit, Page, Schema, page

router = APIRouter(prefix="/v1", tags=["building"])


class Hint(Schema):
    id: UUID
    level_id: str
    """Etage, auf der es wieder dabei sein könnte."""
    deletion_id: str
    element_type: str
    """Art des Gelöschten; es kann als anderes Bauteil erscheinen."""
    deleted_level_id: str
    """Etage, auf der gelöscht wurde; kann inzwischen fehlen."""
    candidates: list[str]
    """Noch vorhandene Elemente, die es sein könnten, höchstens 5. Leer: unbekannt oder inzwischen alle gelöscht."""
    created_at: datetime


@router.get("/buildings/{building_id}/hints")
async def list_hints(building_id: UUID, request: Request, user_id: User,
                     limit: Limit = 50, cursor: UUID = NIL) -> Page[Hint]:
    """Offene Hinweise zu den Etagen des aktuellen Stands.

    Gelöschte Kandidaten werden nicht genannt; der Hinweis bleibt trotzdem, denn die Liste kann unvollständig sein.
    """
    async with authorized(request, user_id, Action.READ_CONTENT, building=building_id) as scope:
        if not await scope.connection.fetchval(
                "SELECT EXISTS (SELECT FROM immo.hints WHERE tenant_id = $1 AND building_id = $2 AND id > $3)",
                scope.tenant_id, building_id, cursor):
            return Page[Hint](items=[])
        model = await head_model(scope, building_id)
        levels = model["levels"]
        deletions = [d["id"] for d in model.get("deletions", ())]
        elements = {e["id"] for level in levels for part in level.values() if isinstance(part, list) for e in part}
        rows = await scope.connection.fetch(
            "SELECT id, level_id, deletion_id, element_type, deleted_level_id, candidates, created_at FROM immo.hints "
            "WHERE tenant_id = $1 AND building_id = $2 AND id > $3 AND (level_id, scale_stamp) IN "
            "(SELECT * FROM unnest($4::text[], $5::text[])) AND deletion_id IN (SELECT unnest($6::text[])) "
            "ORDER BY id LIMIT $7", scope.tenant_id, building_id, cursor, [x["id"] for x in levels],
            [x.get("scaleStamp", "") for x in levels], deletions, limit + 1)
    return page([Hint(**dict(r) | {"candidates": [c for c in r["candidates"] if c in elements]}) for r in rows],
                limit, "id")


@router.delete("/buildings/{building_id}/hints/{hint_id}", status_code=204)
async def settle_hint(building_id: UUID, hint_id: UUID, request: Request, user_id: User) -> Response:
    """Als erledigt entfernen; am Gebäude ändert sich nichts. Gilt auch nach Undo; ein späteres Kalibrieren kann es
    erneut nennen."""
    check_deletable(request)
    async with authorized(request, user_id, Action.EDIT_MODEL, building=building_id) as scope:
        if await scope.connection.fetchval(
                "DELETE FROM immo.hints WHERE tenant_id = $1 AND building_id = $2 AND id = $3 RETURNING 1",
                scope.tenant_id, building_id, hint_id) is None:
            raise not_found()
        await audit(scope, "hint.settled", hint_id)
        await note(scope, "hint", hint_id)
    await confirm_deletions(request)
    return Response(status_code=204)
