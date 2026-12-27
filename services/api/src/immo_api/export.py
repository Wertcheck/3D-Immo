"""Datenexport des Mandanten als ZIP, fortlaufend erzeugt."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from io import RawIOBase
from typing import Any
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

from fastapi import APIRouter, Request, Response
from fastapi.responses import StreamingResponse

from .access import Action, User, audit, authorized
from .deletion import ACTIVE
from .limits import extend_budget
from .sealing import SealError

router = APIRouter(prefix="/v1", tags=["export"])

_EXTENSION = {"image/png": "png", "image/jpeg": "jpg", "application/pdf": "pdf"}
#: Datei im ZIP -> Abfrage; $1 ist der Mandant
_LISTS = {
    "organization.json": "SELECT tenant_id AS id, name, created_by, created_at FROM immo.organizations "
                         "WHERE tenant_id = $1",
    "members.json": "SELECT user_id, role FROM immo.memberships WHERE tenant_id = $1 ORDER BY user_id",
    "projects.json": "SELECT id, name, created_at FROM immo.projects WHERE tenant_id = $1 ORDER BY id",
    "buildings.json": "SELECT id, project_id, name, head_revision, created_at FROM immo.buildings "
                      "WHERE tenant_id = $1 ORDER BY id",
    "hints.json": "SELECT id, building_id, level_id, scale_stamp, deletion_id, element_type, deleted_level_id, "
                  "candidates, created_at FROM immo.hints WHERE tenant_id = $1 ORDER BY id",
    "assets.json": "SELECT id, project_id, kind, name, content_type, size, sha256, status, reason, info, created_by, "
                   "created_at FROM immo.assets WHERE tenant_id = $1 ORDER BY id",
    "variants.json": "SELECT id, building_id, name, revision, created_by, created_at FROM immo.variants "
                     "WHERE tenant_id = $1 ORDER BY id",
    "analyses.json": "SELECT id, asset_id, method, status, reason, applied_level_ids, created_by, created_at, "
                     "finished_at FROM immo.analyses WHERE tenant_id = $1 ORDER BY id",
    "shares.json": "SELECT id, project_id, name, expires_at, created_by, created_at FROM immo.shares s "
                   f"WHERE tenant_id = $1 AND {ACTIVE} ORDER BY id",
    "share_items.json": "SELECT id, share_id, kind, title, building_id, building_revision_id, variant_id "
                        "FROM immo.share_items WHERE tenant_id = $1 "
                        "AND share_id IN (SELECT s.id FROM immo.shares s WHERE s.tenant_id = $1 "
                        f"AND {ACTIVE}) ORDER BY id",
}


class _Sink(RawIOBase):
    """Sammelt, was ZipFile schreibt, bis es an den Client geht."""

    def __init__(self) -> None:
        self._parts: list[bytes] = []

    def writable(self) -> bool:
        return True

    def write(self, data: Any) -> int:
        self._parts.append(bytes(data))
        return len(self._parts[-1])

    def take(self) -> bytes:
        parts, self._parts = self._parts, []
        return b"".join(parts)


async def _zip(request: Request, user_id: UUID, tenant: UUID) -> AsyncIterator[bytes]:
    """Kurze Transaktion je Objekt: Der Owner muss es bis zum Ende bleiben, Gelöschtes entfällt."""
    sink = _Sink()
    with request.app.state.limiter.alone(("export", tenant)), ZipFile(sink, "w", ZIP_DEFLATED) as archive:
        async with authorized(request, user_id, Action.EXPORT_DATA, organization=tenant) as scope:
            lists = {name: [dict(r) for r in await scope.connection.fetch(sql, tenant)]
                     for name, sql in _LISTS.items()}
            files = [(f"assets/{r['id']}/{part}.{extension}", r[f"{part}_key"]) for r in await scope.connection.fetch(
                "SELECT id, content_type, original_key, preview_key FROM immo.assets "
                "WHERE tenant_id = $1 AND status = 'ready' ORDER BY id", tenant)
                for part, extension in (("original", _EXTENSION[r["content_type"]]), ("preview", "png"))]
            files += [(f"shares/{r['id']}.{r['kind'][-3:]}", r["object_key"]) for r in await scope.connection.fetch(
                "SELECT id, kind, object_key FROM immo.share_items WHERE tenant_id = $1 AND share_id = ANY ($2) "
                "ORDER BY id", tenant, [r["id"] for r in lists["shares.json"]])]
        for asset in lists["assets.json"]:
            asset["info"] = json.loads(asset["info"]) if asset["info"] else None
        about = {"format": "immo-export-1",
                 "notIncluded": ["Zugriffsprotokoll, Löschjournal und Idempotenzschlüssel", "nicht geprüfte oder abgewiesene Dateien",
                                 "bei der Prüfung entfernte Bildmetadaten",
                                 "in missing.json genannte Dateien: verzeichnet, aber nicht im Speicher oder beschädigt"]}
        for name, rows in ({"about.json": about} | lists).items():
            archive.writestr(name, json.dumps(rows, default=str, ensure_ascii=False, indent=1))
        yield sink.take()
        for building in lists["buildings.json"]:
            seq = 0
            while True:
                async with authorized(request, user_id, Action.EXPORT_DATA, organization=tenant) as scope:
                    row = await scope.connection.fetchrow(
                        "SELECT seq, created_by, created_at, document FROM immo.revisions "
                        "WHERE tenant_id = $1 AND building_id = $2 AND seq >= $3 ORDER BY seq LIMIT 1",
                        tenant, building["id"], seq)
                if row is None:
                    break
                seq = row["seq"] + 1
                text = '{"seq":%d,"createdBy":"%s","createdAt":"%s","revision":%s}' % (
                    row["seq"], row["created_by"], row["created_at"].isoformat(), row["document"])
                await asyncio.to_thread(
                    archive.writestr, f"buildings/{building['id']}/revisions/{row['seq']:06d}.json", text)
                yield sink.take()
        for variant in lists["variants.json"]:
            number = 0
            while True:
                async with authorized(request, user_id, Action.EXPORT_DATA, organization=tenant) as scope:
                    row = await scope.connection.fetchrow(
                        "SELECT revision, author, restored_from, created_by, created_at, document "
                        "FROM immo.variant_revisions WHERE tenant_id = $1 AND variant_id = $2 AND revision >= $3 "
                        "ORDER BY revision LIMIT 1", tenant, variant["id"], number)
                if row is None:
                    break
                number = row["revision"] + 1
                facts = {"author": row["author"], "restoredFrom": row["restored_from"],
                         "createdBy": str(row["created_by"]), "createdAt": row["created_at"].isoformat()}
                archive.writestr(f"variants/{variant['id']}/revisions/{row['revision']:06d}.json",
                                 f'{json.dumps(facts)[:-1]}, "variant": {row["document"]}}}')
                yield sink.take()
        for table, column in (("variants", "document"), ("analyses", "result")):
            for item in lists[f"{table}.json"]:
                async with authorized(request, user_id, Action.EXPORT_DATA, organization=tenant) as scope:
                    document = await scope.connection.fetchval(
                        f"SELECT {column} FROM immo.{table} WHERE tenant_id = $1 AND id = $2", tenant, item["id"])
                if document is not None:
                    archive.writestr(f"{table}/{item['id']}.json", document)
                    yield sink.take()
        missing: list[str] = []  # verzeichnet, aber nicht im Speicher; auch während des Exports Gelöschtes
        for name, key in files:
            async with authorized(request, user_id, Action.EXPORT_DATA, organization=tenant):
                pass
            try:
                _, chunks = await request.app.state.store.read(key)
            except (FileNotFoundError, SealError):
                missing.append(name)
                continue
            entry = ZipInfo(name)
            entry.compress_type = ZIP_STORED
            with archive.open(entry, "w", force_zip64=True) as file:
                async for chunk in chunks:
                    file.write(chunk)
                    yield sink.take()
        archive.writestr("missing.json", json.dumps(missing))
    yield sink.take()


@router.get("/organizations/{organization_id}/export", response_class=Response)
async def export_organization(organization_id: UUID, request: Request, user_id: User) -> Response:
    async with authorized(request, user_id, Action.EXPORT_DATA, organization=organization_id) as scope:
        await audit(scope, "organization.exported", organization_id)
    extend_budget(request, request.app.state.settings.transfer_timeout_s)
    stream = _zip(request, user_id, organization_id)
    first = await anext(stream)  # Fehler bis hierhin ergeben noch eine normale Antwort

    async def body() -> AsyncIterator[bytes]:
        yield first
        async for chunk in stream:
            yield chunk

    return StreamingResponse(body(), media_type="application/zip", headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f"attachment; filename=immo-export-{organization_id}.zip"})
