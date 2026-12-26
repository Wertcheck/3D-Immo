"""Verbindungspool und Mandantenkontext."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

import asyncpg  # type: ignore[import-untyped]


async def create_pool(url: str) -> asyncpg.Pool:
    pool = await asyncpg.create_pool(url, min_size=1, max_size=10, command_timeout=10, timeout=10,
                                     server_settings={"lock_timeout": "5s"})
    # Fail closed: mit einer privilegierten Rolle wäre RLS wirkungslos.
    unsafe = await pool.fetchval(
        "SELECT EXISTS (SELECT FROM pg_roles r WHERE (r.rolsuper OR r.rolbypassrls) "
        "  AND pg_has_role(current_user, r.oid, 'MEMBER')) "
        "OR EXISTS (SELECT FROM pg_tables t WHERE t.schemaname = 'immo' "
        "  AND pg_has_role(current_user, t.tableowner, 'MEMBER')) "
        "OR EXISTS (SELECT FROM pg_roles r WHERE r.rolname = 'immo_definer' "
        "  AND pg_has_role(current_user, r.oid, 'MEMBER'))")
    if unsafe:
        await pool.close()
        raise RuntimeError("Datenbankrolle der Anwendung ist privilegiert, Tabellenbesitzer oder Mitglied von immo_definer")
    return pool


async def set_tenant(connection: asyncpg.Connection, tenant_id: UUID) -> None:
    """Entspricht SET LOCAL: gilt nur bis zum Ende der laufenden Transaktion."""
    await connection.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant_id))


@asynccontextmanager
async def transaction(pool: asyncpg.Pool, acquire_timeout: float) -> AsyncIterator[asyncpg.Connection]:
    async with pool.acquire(timeout=acquire_timeout) as connection, connection.transaction():
        yield connection
