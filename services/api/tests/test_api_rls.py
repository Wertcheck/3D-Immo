"""RLS und Rollen direkt in SQL, ohne die Anwendung; Migrationen."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import asyncpg  # type: ignore[import-untyped]
import pytest
from apisupport import Database, Env, Tenant
from immo_api.db import create_pool
from immo_api.migrate import migrate

TABLES = ("organizations", "memberships", "projects", "buildings", "revisions")


def _as_app(db: Database, body: Callable[[asyncpg.Connection], Awaitable[Any]], user: str = "immo_app") -> Any:
    async def run() -> Any:
        connection = await asyncpg.connect(**db.params(user))
        try:
            return await body(connection)
        finally:
            await connection.close()

    return asyncio.run(run())


async def _tenant(c: asyncpg.Connection, t: Tenant) -> None:
    await c.execute("SELECT set_config('app.tenant_id', $1, true)", t.org)


def test_rls_reads_only_own_tenant(env: Env) -> None:
    a, b = env.tenant(), env.tenant()

    async def body(c: asyncpg.Connection) -> None:
        for table in TABLES:
            assert await c.fetch(f"SELECT * FROM immo.{table}") == []
        async with c.transaction():
            await _tenant(c, a)
            for table in TABLES:
                seen = {str(r["tenant_id"]) for r in await c.fetch(f"SELECT tenant_id FROM immo.{table}")}
                assert seen == {a.org}, table
                assert await c.fetch(f"SELECT 1 FROM immo.{table} WHERE tenant_id = $1", b.org) == []
        # dieselbe Verbindung danach (Pool-Wiederverwendung): kein Kontext mehr
        for table in TABLES:
            assert await c.fetch(f"SELECT * FROM immo.{table}") == []

    _as_app(env.db, body)


def test_rls_blocks_cross_tenant_writes(env: Env) -> None:
    a, b = env.tenant(), env.tenant()
    attempts: tuple[tuple[str, tuple[Any, ...], type[Exception]], ...] = (
        ("INSERT INTO immo.projects (tenant_id, name) VALUES ($1, 'x')", (b.org,),
         asyncpg.InsufficientPrivilegeError),
        ("INSERT INTO immo.memberships VALUES ($1, $2, 'owner')", (b.org, a.ids["owner"]),
         asyncpg.InsufficientPrivilegeError),
        # eigener Mandant, fremdes Elternobjekt
        ("INSERT INTO immo.buildings VALUES (gen_random_uuid(), $1, $2, 'x', 0, 'r')", (a.org, b.project),
         asyncpg.ForeignKeyViolationError),
        ("INSERT INTO immo.revisions VALUES ($1, $2, 9, 'r', NULL, '{}', $3)", (a.org, b.building, a.ids["owner"]),
         asyncpg.ForeignKeyViolationError),
        ("UPDATE immo.revisions SET document = '{}'", (), asyncpg.InsufficientPrivilegeError),
        ("DELETE FROM immo.revisions", (), asyncpg.InsufficientPrivilegeError),
        ("UPDATE immo.projects SET tenant_id = $1", (b.org,), asyncpg.InsufficientPrivilegeError),
        ("SELECT * FROM immo.users", (), asyncpg.InsufficientPrivilegeError),
        ("SELECT * FROM immo.audit_log", (), asyncpg.InsufficientPrivilegeError),
    )

    async def body(c: asyncpg.Connection) -> None:
        for sql, args, error in attempts:
            with pytest.raises(error):
                async with c.transaction():
                    await _tenant(c, a)
                    await c.execute(sql, *args)
        async with c.transaction():
            await _tenant(c, a)
            assert await c.execute("UPDATE immo.projects SET name = 'x' WHERE id = $1", b.project) == "UPDATE 0"
            assert await c.execute("DELETE FROM immo.memberships WHERE tenant_id = $1", b.org) == "DELETE 0"

    _as_app(env.db, body)


def test_definer_functions_are_narrow(env: Env) -> None:
    a, b = env.tenant(), env.tenant()

    async def body(c: asyncpg.Connection) -> None:
        user = a.ids["owner"]
        assert str(await c.fetchval("SELECT immo.locate_project($1, $2)", user, a.project)) == a.org
        assert await c.fetchval("SELECT immo.locate_project($1, $2)", user, b.project) is None
        assert str(await c.fetchval("SELECT immo.locate_building($1, $2)", user, a.building)) == a.org
        assert await c.fetchval("SELECT immo.locate_building($1, $2)", user, b.building) is None
        rows = await c.fetch("SELECT * FROM immo.my_memberships($1)", user)
        assert [(str(r["tenant_id"]), r["role"]) for r in rows] == [(a.org, "owner")]
        first = await c.fetchval("SELECT immo.resolve_user('i', 's')")
        assert first == await c.fetchval("SELECT immo.resolve_user('i', 's')")
        assert first != await c.fetchval("SELECT immo.resolve_user('j', 's')")

    _as_app(env.db, body)


def test_catalog_hardening(env: Env) -> None:
    db = env.db
    tables = db.fetch("SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class c "
                      "WHERE relnamespace = 'immo'::regnamespace AND relkind = 'r'")
    assert len(tables) == 7 and all(r[1] and r[2] for r in tables)
    roles = db.fetch("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname LIKE 'immo\\_%'")
    assert len(roles) == 3 and not any(r[0] or r[1] for r in roles)
    functions = db.fetch(
        "SELECT p.proname, pg_get_userbyid(p.proowner) AS owner, p.prosecdef, p.proconfig, "
        "has_function_privilege('public', p.oid, 'EXECUTE') AS public "
        "FROM pg_proc p WHERE pronamespace = 'immo'::regnamespace")
    assert len(functions) == 5
    for f in functions:
        assert f["owner"] == "immo_definer" and f["prosecdef"] and not f["public"], f["proname"]
        assert f["proconfig"] == ["search_path=pg_catalog, pg_temp"]


@pytest.mark.parametrize("user", ["postgres", "immo_owner"])
def test_app_refuses_privileged_role(env: Env, user: str) -> None:
    async def run() -> None:
        await create_pool(env.db.url(user))

    with pytest.raises(RuntimeError):
        asyncio.run(run())


def test_migrate_again_on_filled_database_is_noop(env: Env) -> None:
    env.tenant()

    async def body(c: asyncpg.Connection) -> None:
        assert await migrate(c) == []

    _as_app(env.db, body, user="immo_owner")
