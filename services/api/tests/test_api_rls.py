"""RLS und Rollen direkt in SQL, ohne die Anwendung; Migrationen."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import asyncpg  # type: ignore[import-untyped]
import pytest
from apisupport import (
    VAULT, Database, Env, Tenant, announce, picture, share_body, with_analysis, with_hint, with_variant,
)
from immo_api.db import create_pool
from immo_api.migrate import migrate

TABLES = ("organizations", "memberships", "projects", "buildings", "revisions", "assets", "conflict_states",
          "object_deletions", "variants", "shares", "share_items", "share_ends", "analyses", "variant_revisions",
          "idempotency_keys", "hints")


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
    for t in (a, b):
        asset = announce(env, t.users["owner"], t.project, picture()).json()["asset"]["id"]
        env.ok(t.users["owner"], "DELETE", f"/v1/assets/{asset}")
        announce(env, t.users["owner"], t.project, picture())
        with_analysis(env, t)
        v = with_variant(env, t)
        env.ok(t.users["owner"], "POST", f"/v1/projects/{t.project}/shares", json=share_body(v))
        env.db.fetch("INSERT INTO immo.idempotency_keys VALUES ($1, $2, 'k', 'r', $1)", t.org, t.ids["owner"])
        env.db.fetch("INSERT INTO immo.share_ends (tenant_id, share_id) VALUES ($1, $1)", t.org)
        env.db.fetch("INSERT INTO immo.conflict_states VALUES ($1, $2, 'c', 0, 'open', NULL, '{}')", t.org, t.building)
        with_hint(env, t)

    async def body(c: asyncpg.Connection) -> None:
        for table in TABLES:
            assert await c.fetch(f"SELECT tenant_id FROM immo.{table}") == []
        async with c.transaction():
            await _tenant(c, a)
            for table in TABLES:
                seen = {str(r["tenant_id"]) for r in await c.fetch(f"SELECT tenant_id FROM immo.{table}")}
                assert seen == {a.org}, table
                assert await c.fetch(f"SELECT 1 FROM immo.{table} WHERE tenant_id = $1", b.org) == []
        # dieselbe Verbindung danach (Pool-Wiederverwendung): kein Kontext mehr
        for table in TABLES:
            assert await c.fetch(f"SELECT tenant_id FROM immo.{table}") == []

    _as_app(env.db, body)


def test_rls_blocks_cross_tenant_writes(env: Env) -> None:
    a, b = env.tenant(), env.tenant()
    foreign_asset = announce(env, b.users["owner"], b.project, picture()).json()["asset"]["id"]
    foreign_variant = with_variant(env, b).extra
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
        ("INSERT INTO immo.conflict_states VALUES ($1, $2, 'c', 0, 'open', NULL, '{}')", (a.org, b.building),
         asyncpg.ForeignKeyViolationError),
        ("INSERT INTO immo.deletion_journal (tenant_id, kind, object_id) VALUES ($1, 'project', $1)", (b.org,),
         asyncpg.InsufficientPrivilegeError),
        ("DELETE FROM immo.deletion_journal", (), asyncpg.InsufficientPrivilegeError),
        ("DELETE FROM immo.audit_log", (), asyncpg.InsufficientPrivilegeError),
        ("DELETE FROM immo.conflict_states", (), asyncpg.InsufficientPrivilegeError),
        ("DELETE FROM immo.object_deletions", (), asyncpg.InsufficientPrivilegeError),
        ("UPDATE immo.assets SET original_key = 'x'", (), asyncpg.InsufficientPrivilegeError),
        ("INSERT INTO immo.shares (tenant_id, project_id, name, token_hash, expires_at, created_by) "
         "VALUES ($1, $2, 'x', 'h', now(), $3)", (a.org, b.project, a.ids["owner"]),
         asyncpg.ForeignKeyViolationError),
        ("SELECT token_hash FROM immo.shares", (), asyncpg.InsufficientPrivilegeError),
        ("UPDATE immo.shares SET expires_at = now()", (), asyncpg.InsufficientPrivilegeError),
        ("DELETE FROM immo.share_items", (), asyncpg.InsufficientPrivilegeError),
        ("INSERT INTO immo.share_ends (tenant_id, share_id) VALUES ($1, $1)", (b.org,),
         asyncpg.InsufficientPrivilegeError),
        ("DELETE FROM immo.share_ends", (), asyncpg.InsufficientPrivilegeError),
        ("INSERT INTO immo.analyses (tenant_id, asset_id, method, created_by) VALUES ($1, $2, 'x', $3)",
         (a.org, foreign_asset, a.ids["owner"]), asyncpg.ForeignKeyViolationError),
        ("UPDATE immo.analyses SET asset_id = NULL", (), asyncpg.InsufficientPrivilegeError),
        ("INSERT INTO immo.variant_revisions (tenant_id, variant_id, revision, building_revision_id, document, author, "
         "created_by) VALUES ($1, $2, 9, 'r', '{}', 'user', $3)", (a.org, foreign_variant, a.ids["owner"]),
         asyncpg.ForeignKeyViolationError),
        ("UPDATE immo.variant_revisions SET document = '{}'", (), asyncpg.InsufficientPrivilegeError),
        ("DELETE FROM immo.variant_revisions", (), asyncpg.InsufficientPrivilegeError),
        ("INSERT INTO immo.idempotency_keys VALUES ($1, $2, 'k', 'r', $1)", (b.org, a.ids["owner"]),
         asyncpg.InsufficientPrivilegeError),
        ("UPDATE immo.idempotency_keys SET target_id = $1", (a.org,), asyncpg.InsufficientPrivilegeError),
        ("DELETE FROM immo.idempotency_keys", (), asyncpg.InsufficientPrivilegeError),
        ("INSERT INTO immo.hints (tenant_id, building_id, level_id, scale_stamp, deletion_id, element_type, "
         "deleted_level_id, candidates) VALUES ($1, $2, 'l', '', 'd', 'wall', 'l', '{}')", (a.org, b.building),
         asyncpg.ForeignKeyViolationError),
        ("INSERT INTO immo.hints (tenant_id, building_id, level_id, scale_stamp, deletion_id, element_type, "
         "deleted_level_id, candidates) VALUES ($1, $2, 'l', '', 'd', 'wall', 'l', '{}')", (b.org, b.building),
         asyncpg.InsufficientPrivilegeError),
        ("UPDATE immo.hints SET candidates = '{}'", (), asyncpg.InsufficientPrivilegeError),
        ("UPDATE immo.users SET analysis_started_at = NULL", (), asyncpg.InsufficientPrivilegeError),
        ("UPDATE immo.variants SET tenant_id = $1", (b.org,), asyncpg.InsufficientPrivilegeError),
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
            for table in ("organizations", "projects", "buildings", "assets", "variants", "shares", "analyses", "hints"):
                assert await c.execute(f"DELETE FROM immo.{table} WHERE tenant_id = $1", b.org) == "DELETE 0"

    _as_app(env.db, body)


def test_definer_functions_are_narrow(env: Env) -> None:
    a, b = env.tenant(), env.tenant()
    x = with_analysis(env, a)

    async def body(c: asyncpg.Connection) -> None:
        user = a.ids["owner"]
        assert str(await c.fetchval("SELECT immo.locate_project($1, $2)", user, a.project)) == a.org
        assert await c.fetchval("SELECT immo.locate_project($1, $2)", user, b.project) is None
        assert str(await c.fetchval("SELECT immo.locate_building($1, $2)", user, a.building)) == a.org
        assert await c.fetchval("SELECT immo.locate_building($1, $2)", user, b.building) is None
        rows = await c.fetch("SELECT * FROM immo.my_memberships($1)", user)
        assert [(str(r["tenant_id"]), r["role"]) for r in rows] == [(a.org, "owner")]
        assert str(await c.fetchval("SELECT immo.locate_analysis($1, $2)", user, x.extra)) == a.org
        assert await c.fetchval("SELECT immo.locate_analysis($1, $2)", b.ids["owner"], x.extra) is None
        first = await c.fetchval("SELECT immo.resolve_user('i', $1)", "h1:" + 64 * "0")
        assert first == await c.fetchval("SELECT immo.resolve_user('i', $1)", "h1:" + 64 * "0")
        assert first != await c.fetchval("SELECT immo.resolve_user('j', $1)", "h1:" + 64 * "0")

    _as_app(env.db, body)


def test_catalog_hardening(env: Env) -> None:
    db = env.db
    tables = db.fetch("SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class c "
                      "WHERE relnamespace = 'immo'::regnamespace AND relkind = 'r'")
    assert len(tables) == 20 and all(r[1] and r[2] for r in tables)
    roles = db.fetch("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname LIKE 'immo\\_%'")
    assert len(roles) == 3 and not any(r[0] or r[1] for r in roles)
    functions = db.fetch(
        "SELECT p.proname, pg_get_userbyid(p.proowner) AS owner, p.prosecdef, p.proconfig, "
        "has_function_privilege('public', p.oid, 'EXECUTE') AS public "
        "FROM pg_proc p WHERE pronamespace = 'immo'::regnamespace")
    assert len(functions) == 24
    for f in functions:
        if f["proname"] == "plain_size":  # reine Rechnung ohne Zugriff auf Tabellen
            assert not f["prosecdef"] and not f["public"]
            continue
        assert f["owner"] == "immo_definer" and f["prosecdef"] and not f["public"], f["proname"]
        assert f["proconfig"] == ["search_path=pg_catalog, pg_temp"]


@pytest.mark.parametrize("user", ["postgres", "immo_owner"])
def test_app_refuses_privileged_role(env: Env, user: str) -> None:
    async def run() -> None:
        await create_pool(env.db.url(user), VAULT)

    with pytest.raises(RuntimeError):
        asyncio.run(run())


def test_migrate_again_on_filled_database_is_noop(env: Env) -> None:
    env.tenant()

    async def body(c: asyncpg.Connection) -> None:
        assert await migrate(c) == []

    _as_app(env.db, body, user="immo_owner")
