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


ALLOWED: dict[Action, frozenset[str]] = {
    Action.VIEW_ORGANIZATION: frozenset({"owner", "editor", "viewer"}),
    Action.MANAGE_MEMBERS: frozenset({"owner"}),
    Action.READ_CONTENT: frozenset({"owner", "editor"}),
    Action.WRITE_PROJECT: frozenset({"owner", "editor"}),
    Action.EDIT_MODEL: frozenset({"owner", "editor"}),
}

_bearer = HTTPBearer(auto_error=False)  # nur für das OpenAPI-Schema; geprüft wird im Verifier


async def current_user(request: Request, _: object = Depends(_bearer)) -> AsyncIterator[UUID]:
    issuer, subject = request.app.state.verifier.subject(request.headers.get("authorization"))
    state = request.app.state
    with state.limiter.request((issuer, subject)):
        async with state.pool.acquire(timeout=state.settings.acquire_timeout_s) as connection:
            user_id: UUID = await connection.fetchval("SELECT immo.resolve_user($1, $2)", issuer, subject)
        yield user_id


User = Annotated[UUID, Depends(current_user)]


@dataclass(frozen=True)
class Scope:
    connection: asyncpg.Connection
    tenant_id: UUID
    user_id: UUID
    role: str


@asynccontextmanager
async def authorized(
    request: Request, user_id: UUID, action: Action, *,
    organization: UUID | None = None, project: UUID | None = None, building: UUID | None = None,
) -> AsyncIterator[Scope]:
    """Transaktion mit Mandantenkontext; die Rolle bleibt bis zum Ende gesperrt."""
    async with transaction(request.app.state.pool, request.app.state.settings.acquire_timeout_s) as connection:
        tenant = organization
        if project is not None:
            tenant = await connection.fetchval("SELECT immo.locate_project($1, $2)", user_id, project)
        elif building is not None:
            tenant = await connection.fetchval("SELECT immo.locate_building($1, $2)", user_id, building)
        if tenant is None:
            raise not_found()
        await set_tenant(connection, tenant)

        async def permitted(lock: str) -> str:
            role: str | None = await connection.fetchval(
                "SELECT role FROM immo.memberships WHERE tenant_id = $1 AND user_id = $2" + lock, tenant, user_id)
            if role is None:
                raise not_found()
            if role not in ALLOWED[action]:
                raise Problem(403, "Rolle hat dieses Recht nicht")
            return role

        if action is Action.MANAGE_MEMBERS:
            # erst prüfen, dann sperren: Unberechtigte halten die Organisation nie fest.
            # Die Organisationssperre serialisiert Rollenänderungen ohne Deadlock.
            await permitted("")
            await connection.execute("SELECT 1 FROM immo.organizations WHERE tenant_id = $1 FOR UPDATE", tenant)
        role = await permitted(" FOR SHARE")
        yield Scope(connection, tenant, user_id, role)
