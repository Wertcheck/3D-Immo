"""Sperren und Plätze bei Freigaben: Restbefunde N-1 bis N-4 und S-2 der Nachprüfung vom 2026-12-25."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import ExitStack, asynccontextmanager
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import asyncpg  # type: ignore[import-untyped]
import pytest
from apisupport import Env, Tenant, objects, share_body, with_room
from immo_api import deletion, shares
from immo_api.main import _refuse_open_proxy
from test_api_lifecycle import _sweep

WEEK = timedelta(days=7)


def _organizations(env: Env, count: int, ended: int) -> list[str]:
    """`count` Organisationen mit je einem Projekt und einer Freigabe, davon `ended` beendet."""
    user = env.ok("sperren", "GET", "/v1/me")["userId"]
    prefix = uuid4().hex[:20]
    env.db.fetch(
        "WITH n AS (SELECT gen_random_uuid() AS id, i FROM generate_series(1, $2::int) i), "
        "o AS (INSERT INTO immo.organizations (tenant_id, name, created_by) SELECT id, $5, $1 FROM n RETURNING 1), "
        "p AS (INSERT INTO immo.projects (id, tenant_id, name) SELECT id, id, $5 FROM n RETURNING 1), "
        "s AS (INSERT INTO immo.shares (id, tenant_id, project_id, name, token_hash, expires_at, created_by) "
        "  SELECT id, id, id, $5, $3 || i, now() + interval '5 days', $1 FROM n RETURNING 1) "
        "INSERT INTO immo.share_ends (tenant_id, share_id) SELECT id, id FROM n WHERE i <= $4::int",
        user, count, prefix, ended, "x")
    return [str(r[0]) for r in env.db.fetch("SELECT tenant_id FROM immo.shares WHERE starts_with(token_hash, $1)", prefix)]


def _forget(env: Env, tenants: list[str]) -> None:
    for table in ("share_ends", "organizations"):
        env.db.fetch(f"DELETE FROM immo.{table} WHERE tenant_id = ANY ($1::uuid[])", tenants)


def test_cleanup_locks_only_what_is_due(env: Env) -> None:
    """N-1: Die Sperrtabelle wächst mit dem Stapel, nicht mit der Zahl der Mandanten mit Freigaben."""
    _sweep(env)
    tenants = _organizations(env, 3000, 5)

    async def run() -> tuple[int, int]:
        connection = await asyncpg.connect(**env.db.params("immo_app"))
        try:
            async with connection.transaction():
                rows = await connection.fetch("SELECT * FROM immo.clear_shares(NULL, $1, NULL, 100)", WEEK)
                held = await connection.fetchval("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' "
                                                 "AND pid = pg_backend_pid()")
                return len(rows), held
        finally:
            await connection.close()

    try:
        assert asyncio.run(run()) == (5, 5)  # hier haben Projekt und Mandant dieselbe ID
        assert len(env.db.fetch("SELECT 1 FROM immo.shares WHERE tenant_id = ANY ($1::uuid[])", tenants)) == 2995
    finally:
        _forget(env, tenants)


def test_locked_projects_do_not_displace_the_others(env: Env) -> None:
    """N-1: Auch wenn ein ganzer Stapel gesperrt ist, kommen die dahinter an die Reihe."""
    _sweep(env)
    tenants = sorted(_organizations(env, 230, 230))

    async def run() -> int:
        holder = await asyncpg.connect(**env.db.params("postgres"))
        try:
            async with holder.transaction():
                await holder.execute("SELECT pg_advisory_xact_lock(hashtextextended('delete:' || t, 0)) "
                                     "FROM unnest($1::text[]) t", tenants[:210])
                await asyncio.to_thread(_sweep, env)
                return int(await holder.fetchval(
                    "SELECT count(*) FROM immo.shares WHERE tenant_id = ANY ($1::uuid[])", tenants))
        finally:
            await holder.close()

    try:
        assert asyncio.run(run()) == 210
        _sweep(env)
        assert not env.db.fetch("SELECT 1 FROM immo.shares WHERE tenant_id = ANY ($1::uuid[])", tenants)
    finally:
        _forget(env, tenants)


def test_cleanup_enforces_a_minimum_age(env: Env) -> None:
    """Die App kann mit einem falschen Alter keine laufenden Freigaben entfernen."""
    tenants = _organizations(env, 3, 0)
    env.db.fetch("UPDATE immo.shares SET expires_at = now() - interval '1 hour' WHERE tenant_id = $1", tenants[0])
    env.db.fetch("UPDATE immo.shares SET expires_at = now() - interval '2 days' WHERE tenant_id = $1", tenants[1])
    try:
        for age in (timedelta(days=-30), timedelta(0)):
            env.db.fetch("SELECT * FROM immo.clear_shares(NULL, $1, NULL, 100)", age, user="immo_app")
        left = env.db.fetch("SELECT tenant_id::text FROM immo.shares WHERE tenant_id = ANY ($1::uuid[])", tenants)
        assert {r[0] for r in left} == {tenants[0], tenants[2]}
    finally:
        _forget(env, tenants)


def _create(env: Env, t: Tenant) -> Any:
    return env.call(t.users["editor"], "POST", f"/v1/projects/{t.project}/shares", json=share_body(t))


def _after_first_step(monkeypatch: pytest.MonkeyPatch, step: Callable[[], Awaitable[Any]]) -> None:
    """Führt `step` zwischen den beiden Schritten einer Löschung aus."""
    original = deletion.authorized

    @asynccontextmanager
    async def authorized(*args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        async with original(*args, **kwargs) as scope:
            yield scope
        await step()

    monkeypatch.setattr(deletion, "authorized", authorized)


@pytest.mark.parametrize("what", ["project", "building", "organization"])
def test_share_created_between_the_steps_of_a_deletion_ends_first(
        env: Env, monkeypatch: pytest.MonkeyPatch, what: str) -> None:
    """N-2: Eine Freigabe, die kurz vor der Löschung noch entsteht, ist während der Löschung schon zu."""
    t = with_room(env, env.tenant())
    paths = {"project": f"/v1/projects/{t.project}", "building": f"/v1/buildings/{t.building}",
             "organization": f"/v1/organizations/{t.org}"}
    seen: list[Any] = []
    original = deletion.audit

    async def create() -> None:
        seen.append(await asyncio.to_thread(_create, env, t))

    async def deleting(scope: Any, action: str, *args: Any) -> None:  # Zeilen sind gelöscht, noch kein Commit
        token = seen[0].json()["token"]
        seen.append(await asyncio.to_thread(env.client.get, "/v1/shared", headers={"X-Share-Token": token}))
        await create()
        await original(scope, action, *args)

    _after_first_step(monkeypatch, create)
    monkeypatch.setattr(deletion, "audit", deleting)
    done = env.call(t.users["owner"], "DELETE", paths[what])
    assert [r.status_code for r in seen[:2]] == [201, 404] and seen[2].status_code >= 400
    assert done.status_code == 204 and done.headers["x-ended-shares"] == "1"
    monkeypatch.undo()
    assert not env.db.fetch("SELECT 1 FROM immo.shares WHERE tenant_id = $1", t.org)
    _sweep(env)
    assert objects(env, t.org) == []


def test_no_share_is_stored_while_a_deletion_holds_the_project(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    t = with_room(env, env.tenant())
    original = shares._render
    for key in (t.project, t.org):
        async def render(*args: Any, key: str = key) -> int:
            size = await original(*args)
            await holder.execute("SELECT pg_advisory_lock(hashtextextended($1, 0))", f"delete:{key}")
            return size

        monkeypatch.setattr(shares, "_render", render)
        assert env.client.portal is not None
        holder = env.client.portal.call(lambda: asyncpg.connect(**env.db.params("postgres")))
        try:
            response = _create(env, t)
        finally:
            env.client.portal.call(holder.close)
        assert response.status_code == 409, response.text
    assert objects(env, t.org) == [] and not env.db.fetch("SELECT 1 FROM immo.shares WHERE tenant_id = $1", t.org)


def test_deletion_checks_the_right_again(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    t = env.tenant()

    async def demote() -> None:
        await asyncio.to_thread(env.db.fetch, "UPDATE immo.memberships SET role = 'editor' WHERE user_id = $1",
                                t.ids["owner"])

    _after_first_step(monkeypatch, demote)
    for path in (f"/v1/projects/{t.project}", f"/v1/organizations/{t.org}"):
        env.db.fetch("UPDATE immo.memberships SET role = 'owner' WHERE user_id = $1", t.ids["owner"])
        assert env.call(t.users["owner"], "DELETE", path).status_code == 403
    assert env.db.fetch("SELECT 1 FROM immo.projects WHERE id = $1", t.project)


def test_organization_deletion_locks_the_organization_first(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """N-4: Während jemand die Organisation verwaltet, wartet die Löschung, ohne Mitglieder zu sperren."""
    t = env.tenant()

    async def run() -> int:
        manager = await asyncpg.connect(**env.db.params("postgres"))
        reached, go_on = asyncio.Event(), asyncio.Event()
        loop = asyncio.get_running_loop()

        async def pause() -> None:
            loop.call_soon_threadsafe(reached.set)
            await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(go_on.wait(), loop))

        _after_first_step(monkeypatch, pause)
        try:
            gone = asyncio.create_task(asyncio.to_thread(
                env.call, t.users["owner"], "DELETE", f"/v1/organizations/{t.org}"))
            await reached.wait()
            async with manager.transaction():
                await manager.execute(
                    "SELECT 1 FROM immo.organizations WHERE tenant_id = $1 FOR NO KEY UPDATE", t.org)
                go_on.set()
                while not await manager.fetchval("SELECT count(*) FROM pg_stat_activity WHERE usename = 'immo_app' "
                                                 "AND wait_event_type = 'Lock'"):
                    assert not gone.done()
                    await asyncio.sleep(0.02)
                await manager.execute(
                    "SELECT 1 FROM immo.memberships WHERE tenant_id = $1 FOR UPDATE NOWAIT", t.org)
            return int((await gone).status_code)
        finally:
            await manager.close()

    assert asyncio.run(run()) == 204


def test_slots_per_account_behind_the_organizations(env: Env) -> None:
    """S-2: Mehrere Organisationen eines Kontos teilen sich eine Grenze."""
    limiter, settings = env.app.state.limiter, env.settings
    a, b = with_room(env, env.tenant()), with_room(env, env.tenant())
    tokens = [_create(env, t).json()["token"] for t in (a, b)]
    assert settings.max_shared_requests >= 20 * settings.shared_requests_per_account
    with ExitStack() as held:
        for _ in range(settings.shared_requests_per_account):
            held.enter_context(limiter.capped(("shared-account", UUID(a.ids["owner"])), 99))
        codes = [env.client.get("/v1/shared", headers={"X-Share-Token": x}).status_code for x in tokens]
        assert codes == [429, 200]
    assert not [k for k in limiter._active if "shared" in str(k)]


def test_uvicorn_environment_is_checked_too(monkeypatch: pytest.MonkeyPatch) -> None:
    """N-3: uvicorn liest jede Option auch aus UVICORN_*."""
    monkeypatch.setenv("UVICORN_FORWARDED_ALLOW_IPS", "10.0.0.1")
    _refuse_open_proxy([])
    for value in ("*", "10.0.0.1, *", "0.0.0.0/0", "::/0"):
        monkeypatch.setenv("UVICORN_FORWARDED_ALLOW_IPS", value)
        with pytest.raises(RuntimeError):
            _refuse_open_proxy([])
