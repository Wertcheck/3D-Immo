"""Löschen mit Journal, Beenden von Freigaben und Aufräumen des Object Storage.

Rechteentzug, Widerruf und das Ende von Freigaben sind kurze eigene Transaktionen und warten nie auf eine laufende
Löschung. Das Entfernen der Zeilen und Dateien folgt getrennt und ist wiederholbar.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from typing import Any, Literal
from uuid import UUID

import asyncpg  # type: ignore[import-untyped]
from fastapi import Request, Response

from .access import Action, Scope, audit, authorized, permitted
from .config import Settings
from .db import set_tenant
from .limits import extend_budget
from .problems import not_found
from .storage import URL_LIFETIME_S, FileStore

_log = logging.getLogger(__name__)
Kind = Literal["organization", "project", "building", "asset", "variant"]
#: Tabelle, Schlüsselspalte, nötiges Recht, zugehöriges Projekt (bei Organisationen sie selbst)
_TARGETS: dict[Kind, tuple[str, str, Action, str]] = {
    "organization": ("organizations", "tenant_id", Action.DELETE_ORGANIZATION, "t.tenant_id"),
    "project": ("projects", "id", Action.DELETE_CONTENT, "t.id"),
    "building": ("buildings", "id", Action.DELETE_CONTENT, "t.project_id"),
    "asset": ("assets", "id", Action.DELETE_CONTENT, "t.project_id"),
    "variant": ("variants", "id", Action.EDIT_DESIGN,
                "(SELECT b.project_id FROM immo.buildings b WHERE b.tenant_id = t.tenant_id AND b.id = t.building_id)"),
}
_ITEM = "EXISTS (SELECT FROM immo.share_items i WHERE i.tenant_id = s.tenant_id AND i.share_id = s.id AND i.{} = $2)"
_ENDED_BY = {
    "organization": "s.tenant_id = $2", "project": "s.project_id = $2", "share": "s.id = $2",
    "building": _ITEM.format("building_id"), "variant": _ITEM.format("variant_id"), "creator": "s.created_by = $2",
}
ACTIVE = "NOT EXISTS (SELECT FROM immo.share_ends e WHERE e.tenant_id = s.tenant_id AND e.share_id = s.id)"
#: Reserve über Gültigkeit der Upload-Adresse und Übertragungsdauer hinaus
_MARGIN_S = 600


def deletion_key(object_id: UUID) -> str:
    """Advisory-Sperre einer Löschung: Projekt, bei Organisationen sie selbst."""
    return f"delete:{object_id}"


async def end_shares(scope: Scope, by: Literal["organization", "project", "building", "variant", "share", "creator"],
                     object_id: UUID) -> int:
    """Beendet Freigaben mit dem Commit, ohne ihre Zeilen zu sperren; danach `clear_shares` aufrufen."""
    count: int = await scope.connection.fetchval(
        "WITH ended AS (INSERT INTO immo.share_ends (tenant_id, share_id) "
        f"  SELECT s.tenant_id, s.id FROM immo.shares s WHERE s.tenant_id = $1 AND {_ENDED_BY[by]} AND {ACTIVE} "
        "  ORDER BY s.id ON CONFLICT DO NOTHING RETURNING share_id), "
        "logged AS (INSERT INTO immo.audit_log (tenant_id, actor_id, action, target_id) "
        "  SELECT $1, $3, 'share.ended', share_id FROM ended) "
        "SELECT count(*) FROM ended", scope.tenant_id, object_id, scope.user_id)
    return count


async def end_project_shares(scope: Scope, project_id: UUID, building_id: UUID | None = None) -> int:
    """Eine Quelle fällt weg (Regel 6). Solange Modelle nicht auf Dateien verweisen, enden vorsorglich alle Freigaben
    des Projekts oder des Gebäudes, und gerade entstehende im Projekt schlagen fehl."""
    await scope.connection.execute("UPDATE immo.projects SET share_epoch = share_epoch + 1 "
                                   "WHERE tenant_id = $1 AND id = $2", scope.tenant_id, project_id)
    if building_id is not None:
        return await end_shares(scope, "building", building_id)
    return await end_shares(scope, "project", project_id)


async def delete(request: Request, user_id: UUID, kind: Kind, object_id: UUID) -> Response:
    """Beendet betroffene Freigaben sofort; löscht danach Zeilen samt Abhängigen und Objekte.

    Die Löschung selbst hält keine Mitgliedszeile, damit sie keinen Rechteentzug aufhält.
    Scheitert sie, bleiben die Freigaben beendet.
    """
    state, settings = request.app.state, request.app.state.settings
    table, column, action, project = _TARGETS[kind]
    target: dict[str, UUID] = {kind: object_id}
    async with authorized(request, user_id, action, **target) as scope:
        tenant = scope.tenant_id
        project_id = await scope.connection.fetchval(
            f"SELECT {project} FROM immo.{table} t WHERE t.tenant_id = $1 AND t.{column} = $2", tenant, object_id)
        if project_id is None:
            raise not_found()
        ended = 0 if kind == "asset" else await end_shares(scope, kind, object_id)
    extend_budget(request, settings.deletion_timeout_s)
    async with state.pool.acquire(timeout=settings.acquire_timeout_s) as connection:
        # Bis zur Rückgabe der Verbindung. Löschungen in einem Projekt laufen nacheinander (Gebäude und Variante
        # sperrten sich sonst gegenseitig), und neue Freigaben entstehen dort nicht mehr.
        await connection.execute("SELECT pg_advisory_lock(hashtextextended($1, 0))", deletion_key(project_id))
        async with connection.transaction():
            await set_tenant(connection, tenant)
            scope = Scope(connection, tenant, user_id, await permitted(connection, tenant, user_id, action))
            # was seit der ersten Transaktion noch entstand, endet vor der langen Löschung
            ended += await (end_project_shares(scope, project_id) if kind == "asset"
                            else end_shares(scope, kind, object_id))
        async with connection.transaction():
            await set_tenant(connection, tenant)
            if kind == "organization":
                # zuerst die Organisation, wie jede Verwaltung; dann laufende Transaktionen der Mitglieder abwarten
                await connection.execute(
                    "SELECT 1 FROM immo.organizations WHERE tenant_id = $1 FOR NO KEY UPDATE", tenant)
                await connection.execute(
                    "SELECT 1 FROM immo.memberships WHERE tenant_id = $1 ORDER BY user_id FOR UPDATE", tenant)
            if await connection.fetchval(f"DELETE FROM immo.{table} WHERE tenant_id = $1 AND {column} = $2 RETURNING 1",
                                         tenant, object_id, timeout=settings.deletion_timeout_s) is None:
                raise not_found()
            await audit(scope, f"{kind}.deleted", object_id)
            await connection.execute("INSERT INTO immo.deletion_journal (tenant_id, kind, object_id) "
                                     "VALUES ($1, $2, $3)", tenant, kind, object_id)
            keys = [r["key"] for r in await connection.fetch(  # vom Trigger in dieser Transaktion angemeldet
                "SELECT key FROM immo.object_deletions WHERE tenant_id = $1 AND created_at = now()", tenant)]
    await delete_objects(state, keys, settings.request_timeout_s)
    await clear_shares(request, scope.tenant_id)
    return Response(status_code=204, headers={"X-Ended-Shares": str(ended)})


async def delete_objects(state: Any, keys: list[str], timeout_s: float | None = None) -> None:
    """Sofort versuchen; was scheitert oder zu lange dauert, holt `sweep` nach."""
    failed = len(keys)
    try:
        async with asyncio.timeout(timeout_s or state.settings.cleanup_timeout_s):
            failed = len(await state.store.delete(keys))
    except TimeoutError:
        pass
    if failed:
        _log.error("%d Objekte noch nicht gelöscht", failed)


async def _clear(pool: asyncpg.Pool, store: FileStore, settings: Settings, tenant_id: UUID | None) -> None:
    after: UUID | None = None
    while True:
        async with pool.acquire(timeout=settings.acquire_timeout_s) as connection:
            rows = await connection.fetch("SELECT share_id, object_key FROM immo.clear_shares($1, $2, $3, 100)",
                                          tenant_id, timedelta(seconds=settings.share_retention_s), after)
        if not rows:
            return
        after = rows[-1]["share_id"]  # auch an gesperrten vorbei; die holt der nächste Durchgang
        # nur einmal und vor der Zeile geschrieben: sofort löschbar; Misslungenes bleibt angemeldet
        await store.delete([r["object_key"] for r in rows if r["object_key"]])


async def clear_shares(request: Request, tenant_id: UUID) -> None:
    """Räumt beendete Freigaben nach dem Commit weg. Der Vorgang selbst ist schon wirksam und scheitert hier nie."""
    state, settings = request.app.state, request.app.state.settings
    extend_budget(request, settings.request_timeout_s)
    try:
        async with asyncio.timeout(settings.cleanup_timeout_s):
            await _clear(state.pool, state.store, settings, tenant_id)
    except Exception as error:  # noqa: BLE001 - `sweep` wiederholt
        _log.warning("Beendete Freigaben noch nicht entfernt: %s", type(error).__name__)


async def sweep(pool: asyncpg.Pool, store: FileStore, settings: Settings, *, age_s: float | None = None) -> None:
    """Verfallene Uploads, beendete Freigaben und angemeldete Objekte entfernen.

    Anmeldungen bleiben, bis kein begonnener Upload und keine Prüfung das Objekt mehr schreiben kann.
    """
    if age_s is None:
        age_s = URL_LIFETIME_S + settings.transfer_timeout_s + _MARGIN_S
    store.drop_parts(age_s)
    while True:
        async with pool.acquire(timeout=settings.acquire_timeout_s) as connection:
            if not await connection.fetchval("SELECT immo.expire_idempotency_keys($1, 5000)",
                                             timedelta(seconds=settings.idempotency_expiry_s)):
                break
    async with pool.acquire(timeout=settings.acquire_timeout_s) as connection:
        await connection.execute("SELECT immo.expire_uploads($1)", timedelta(seconds=settings.upload_expiry_s))
    try:
        await _clear(pool, store, settings, None)
    except (asyncpg.PostgresError, TimeoutError) as error:  # z. B. eine Löschung hält Einträge fest
        _log.warning("Beendete Freigaben noch nicht entfernt: %s", type(error).__name__)
    after, failed = "", 0
    while True:
        async with pool.acquire(timeout=settings.acquire_timeout_s) as connection:
            keys = [r[0] for r in await connection.fetch(
                "SELECT immo.due_objects($1, $2, 500)", timedelta(seconds=age_s), after)]
        if not keys:
            break
        after = keys[-1]
        left = set(await store.delete(keys))  # bleiben angemeldet, ohne die übrigen aufzuhalten
        failed += len(left)
        async with pool.acquire(timeout=settings.acquire_timeout_s) as connection:
            await connection.execute("SELECT immo.forget_objects($1)", [k for k in keys if k not in left])
    if failed:
        _log.error("%d Objekte lassen sich nicht löschen", failed)


async def sweep_forever(pool: asyncpg.Pool, store: FileStore, settings: Settings) -> None:
    while True:
        try:
            await sweep(pool, store, settings)
        except Exception as error:  # noqa: BLE001 - nächster Durchgang versucht es erneut
            _log.warning("Aufräumen fehlgeschlagen: %s", type(error).__name__)
        await asyncio.sleep(settings.sweep_interval_s)
