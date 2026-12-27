"""Verbindungspool und Mandantenkontext."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

import asyncpg  # type: ignore[import-untyped]

from .sealing import Vault, attach, check_database


async def create_pool(url: str, vault: Vault) -> asyncpg.Pool:
    async def init(connection: asyncpg.Connection) -> None:
        await attach(connection, vault)
        # Fail closed: mit einer privilegierten Rolle wäre RLS wirkungslos.
        if await connection.fetchval(PRIVILEGED):
            raise RuntimeError(
                "Datenbankrolle der Anwendung ist privilegiert, Tabellenbesitzer oder Mitglied von immo_definer")
        # je Verbindung: Eine API, die einen Schlüsselwechsel verschlafen hat, darf nichts mehr schreiben
        await check_database(connection)

    return await asyncpg.create_pool(url, min_size=1, max_size=10, command_timeout=10, timeout=10, init=init,
                                     server_settings={"lock_timeout": "5s"})


PRIVILEGED = (
    "SELECT EXISTS (SELECT FROM pg_roles r WHERE (r.rolsuper OR r.rolbypassrls) "
    "  AND pg_has_role(current_user, r.oid, 'MEMBER')) "
    "OR EXISTS (SELECT FROM pg_tables t WHERE t.schemaname = 'immo' "
    "  AND pg_has_role(current_user, t.tableowner, 'MEMBER')) "
    "OR EXISTS (SELECT FROM pg_roles r WHERE r.rolname = 'immo_definer' "
    "  AND pg_has_role(current_user, r.oid, 'MEMBER'))")


async def set_tenant(connection: asyncpg.Connection, tenant_id: UUID) -> None:
    """Entspricht SET LOCAL: gilt nur bis zum Ende der laufenden Transaktion."""
    await connection.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant_id))


@asynccontextmanager
async def transaction(pool: asyncpg.Pool, acquire_timeout: float) -> AsyncIterator[asyncpg.Connection]:
    async with pool.acquire(timeout=acquire_timeout) as connection, connection.transaction():
        yield connection
