"""Authentifizierung und Objektautorisierung (Rechtematrix, SECURITY_PRIVACY.md).

Nicht genannte Aktionen sind verweigert. Nichtmitglieder erhalten 404, Mitglieder ohne Recht 403.
Viewer haben keine Projektrechte: ohne Freigabefunktion gibt es für sie nichts zu sehen.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from enum import Enum
from typing import Annotated, Literal
from uuid import UUID

import asyncpg  # type: ignore[import-untyped]
from fastapi import Depends, Request
from fastapi.security import HTTPBearer

from .db import set_tenant, transaction
from .problems import Problem, not_found

Role = Literal["owner", "editor", "viewer"]


class Action(Enum):
    VIEW_ORGANIZATION = "view_organization"
    MANAGE_MEMBERS = "manage_members"
    READ_CONTENT = "read_content"
    WRITE_PROJECT = "write_project"
    EDIT_MODEL = "edit_model"
    UPLOAD = "upload"
    VIEW_PREVIEW = "view_preview"
    DOWNLOAD_ORIGINAL = "download_original"
    DELETE_CONTENT = "delete_content"
    EDIT_DESIGN = "edit_design"
    EXPORT_MODEL = "export_model"
    MANAGE_SHARES = "manage_shares"
    DELETE_ORGANIZATION = "delete_organization"
    EXPORT_DATA = "export_data"


ALLOWED: dict[Action, frozenset[str]] = {
    Action.VIEW_ORGANIZATION: frozenset({"owner", "editor", "viewer"}),
    Action.MANAGE_MEMBERS: frozenset({"owner"}),
    Action.READ_CONTENT: frozenset({"owner", "editor"}),
    Action.WRITE_PROJECT: frozenset({"owner", "editor"}),
    Action.EDIT_MODEL: frozenset({"owner", "editor"}),
    Action.UPLOAD: frozenset({"owner", "editor"}),
    Action.VIEW_PREVIEW: frozenset({"owner", "editor"}),
    Action.DOWNLOAD_ORIGINAL: frozenset({"owner"}),
    Action.DELETE_CONTENT: frozenset({"owner"}),
    Action.EDIT_DESIGN: frozenset({"owner", "editor"}),
    Action.EXPORT_MODEL: frozenset({"owner", "editor"}),
    Action.MANAGE_SHARES: frozenset({"owner", "editor"}),
    Action.DELETE_ORGANIZATION: frozenset({"owner"}),
    Action.EXPORT_DATA: frozenset({"owner"}),
}

_bearer = HTTPBearer(auto_error=False)  # nur für das OpenAPI-Schema; geprüft wird im Verifier


async def current_user(request: Request, _: object = Depends(_bearer)) -> AsyncIterator[UUID]:
    issuer, subject = await request.app.state.verifier.identify(request.headers.get("authorization"))
    state = request.app.state
    person = state.settings.vault.person(issuer, subject)
    with state.limiter.request((issuer, subject)):
        async with state.pool.acquire(timeout=state.settings.acquire_timeout_s) as connection:
            user_id: UUID = await connection.fetchval("SELECT immo.resolve_user($1, $2)", issuer, person)
        yield user_id


User = Annotated[UUID, Depends(current_user)]


@dataclass(frozen=True)
class Scope:
    connection: asyncpg.Connection
    tenant_id: UUID
    user_id: UUID
    role: str


async def permitted(connection: asyncpg.Connection, tenant_id: UUID, user_id: UUID, action: Action, *,
                    lock: bool = True) -> str:
    """Rolle, falls sie das Recht hat; mit `lock` bleibt sie bis zum Ende der Transaktion gesperrt."""
    if lock:
        # vor der Zeilensperre: hier reihen sich neue Anfragen hinter einen wartenden Rechteentzug ein
        await connection.execute("SELECT pg_advisory_xact_lock_shared(hashtextextended($1, 0))",
                                 _member_key(tenant_id, user_id))
    role: str | None = await connection.fetchval(
        "SELECT role FROM immo.memberships WHERE tenant_id = $1 AND user_id = $2" + (" FOR SHARE" if lock else ""),
        tenant_id, user_id)
    if role is None:
        raise not_found()
    if role not in ALLOWED[action]:
        raise Problem(403, "Rolle hat dieses Recht nicht")
    return role


@asynccontextmanager
async def authorized(
    request: Request, user_id: UUID, action: Action, *,
    organization: UUID | None = None, project: UUID | None = None, building: UUID | None = None,
    asset: UUID | None = None, variant: UUID | None = None, share: UUID | None = None, analysis: UUID | None = None,
) -> AsyncIterator[Scope]:
    """Transaktion mit Mandantenkontext; die Rolle bleibt bis zum Ende gesperrt."""
    async with transaction(request.app.state.pool, request.app.state.settings.acquire_timeout_s) as connection:
        tenant = organization
        for kind, object_id in (("project", project), ("building", building), ("asset", asset),
                                ("variant", variant), ("share", share), ("analysis", analysis)):
            if object_id is not None:
                tenant = await connection.fetchval(f"SELECT immo.locate_{kind}($1, $2)", user_id, object_id)
        if tenant is None:
            raise not_found()
        await set_tenant(connection, tenant)

        if action in (Action.MANAGE_MEMBERS, Action.DELETE_ORGANIZATION):
            # erst prüfen, dann sperren: Unberechtigte halten die Organisation nie fest.
            # Die Organisationssperre serialisiert Rollenänderungen. NO KEY: Mitglieder, die gerade Projekte
            # anlegen, halten ihre Mitgliedszeile und brauchen über den Fremdschlüssel KEY SHARE; mit
            # FOR UPDATE warteten beide Seiten aufeinander.
            await permitted(connection, tenant, user_id, action, lock=False)
            await connection.execute(
                "SELECT 1 FROM immo.organizations WHERE tenant_id = $1 FOR NO KEY UPDATE", tenant)
        yield Scope(connection, tenant, user_id, await permitted(connection, tenant, user_id, action))


def _member_key(tenant_id: UUID, user_id: UUID) -> str:
    return f"member:{tenant_id}:{user_id}"


async def hold_member(scope: Scope, user_id: UUID) -> None:
    """Vor jeder Änderung einer Mitgliedschaft: wartet nur auf bereits laufende Transaktionen der Person."""
    await scope.connection.execute("SELECT set_config('lock_timeout', '12s', true)")
    await scope.connection.execute("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
                                   _member_key(scope.tenant_id, user_id), timeout=13)


async def audit(scope: Scope, action: str, target: UUID, role: str | None = None) -> None:
    await scope.connection.execute(
        "INSERT INTO immo.audit_log (tenant_id, actor_id, action, target_id, role) VALUES ($1,$2,$3,$4,$5)",
        scope.tenant_id, scope.user_id, action, target, role)
