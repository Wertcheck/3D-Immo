"""Verlauf der Varianten: Revisionen, undo, restore, Name, Kontingente."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import asyncpg  # type: ignore[import-untyped]
import pytest
from apisupport import PLAIN, Env, Tenant, hang, with_variant
from immo_api import designing
from immo_api.migrate import MIGRATIONS, migrate
from test_api_design import FLOOR, SOFA, WALL, _ops
from test_api_limits import limited


def _post(env: Env, t: Tenant, action: str, role: str = "editor", **body: Any) -> Any:
    return env.call(t.users[role], "POST", f"/v1/variants/{t.extra}/{action}", json=body)


def _history(env: Env, t: Tenant, query: str = "") -> Any:
    return env.ok(t.users["editor"], "GET", f"/v1/variants/{t.extra}/revisions{query}")


def _bytes(env: Env, t: Tenant) -> tuple[int, int]:
    stored = env.db.fetch("SELECT sum(immo.plain_size(document)) FROM immo.variant_revisions WHERE variant_id = $1", t.extra)
    return stored[0][0], env.db.fetch("SELECT bytes FROM immo.variants WHERE id = $1", t.extra)[0][0]


def test_history_undo_and_restore(env: Env) -> None:
    t = with_variant(env, env.tenant())
    first, second = _ops(env, t, 0, SOFA).json(), _ops(env, t, 1, FLOOR, WALL, assistantProposal=True).json()
    undone = _post(env, t, "undo", "owner", baseRevision=2)
    assert undone.status_code == 200, undone.text
    assert undone.json()["variant"] == first["variant"] | {"revision": 3}
    assert env.ok(t.users["editor"], "GET", f"/v1/variants/{t.extra}") == undone.json()
    again = _post(env, t, "undo", baseRevision=3).json()
    assert again["variant"] == second["variant"] | {"revision": 4}  # hebt das erste auf
    empty = _post(env, t, "restore", baseRevision=4, revision=0).json()
    assert empty["variant"]["rooms"] == {} and empty["variant"]["revision"] == 5 and empty["report"]["valid"]
    seen = _history(env, t)["items"]
    assert [(r["revision"], r["author"], r["restoredFrom"], r["createdBy"]) for r in seen] == [
        (0, "user", None, t.ids["editor"]), (1, "user", None, t.ids["editor"]), (2, "assistant", None, t.ids["editor"]),
        (3, "user", 1, t.ids["owner"]), (4, "user", 2, t.ids["editor"]), (5, "user", 0, t.ids["editor"])]
    assert set(seen[0]) == {"revision", "buildingRevisionId", "author", "restoredFrom", "createdBy", "createdAt"}
    part = _history(env, t, "?limit=2&cursor=2")
    assert [r["revision"] for r in part["items"]] == [3, 4] and part["nextCursor"] == "4"
    stored, counted = _bytes(env, t)
    assert stored == counted


@pytest.mark.parametrize("action,body,status", [
    ("undo", {"baseRevision": 0}, 422), ("undo", {"baseRevision": 5}, 409),
    ("restore", {"baseRevision": 0, "revision": 7}, 404), ("restore", {"baseRevision": 3, "revision": 0}, 409),
    ("restore", {"baseRevision": 0, "revision": -1}, 422), ("restore", {"baseRevision": 0}, 422),
    ("undo", {"baseRevision": 0, "author": "x"}, 422)])
def test_refused_steps_change_nothing(env: Env, action: str, body: dict[str, Any], status: int) -> None:
    t = with_variant(env, env.tenant())
    response = _post(env, t, action, **body)
    assert response.status_code == status, response.text
    assert status != 409 or response.json()["currentRevision"] == 0
    assert len(_history(env, t)["items"]) == 1


def test_name_is_not_part_of_the_history(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    t = with_variant(env, env.tenant())
    editor, path = t.users["editor"], f"/v1/variants/{t.extra}"
    assert _ops(env, t, 0, SOFA).status_code == 200
    renamed = env.ok(editor, "PATCH", path, json={"name": 'Neu "Süd"'})
    assert renamed == {"id": t.extra, "name": 'Neu "Süd"', "buildingId": t.building, "revision": 1,
                       "buildingRevisionId": t.revision}
    assert env.ok(editor, "GET", path)["variant"]["name"] == 'Neu "Süd"'
    assert _post(env, t, "undo", baseRevision=1).json()["variant"]["name"] == 'Neu "Süd"'
    assert len(_history(env, t)["items"]) == 3
    for name in ("", " ", "x" * 201, "a\nb"):
        assert env.call(editor, "PATCH", path, json={"name": name}).status_code == 422
    # während einer Rechnung umbenannt: der neue Name bleibt
    limiter = env.app.state.limiter
    original = limiter.compute

    async def compute(*args: Any) -> Any:
        result = await original(*args)
        await asyncio.to_thread(env.ok, editor, "PATCH", path, json={"name": "Zwischendurch"})
        return result

    monkeypatch.setattr(limiter, "compute", compute)
    assert _ops(env, t, 2, FLOOR).json()["variant"]["name"] == "Zwischendurch"
    assert env.ok(editor, "GET", path)["variant"]["name"] == "Zwischendurch"
    assert env.ok(editor, "GET", f"/v1/buildings/{t.building}/variants")["items"][0]["name"] == "Zwischendurch"


def test_restored_state_of_an_older_building_is_marked(env: Env) -> None:
    t = with_variant(env, env.tenant())
    editor = t.users["editor"]
    env.ok(editor, "POST", f"/v1/buildings/{t.building}/operations", json={
        "baseRevision": t.revision, "operations": [
            {"op": "SetAttribute", "elementId": "s1", "field": "name", "value": "Neu"}]})
    assert _ops(env, t, 0, {"type": "RebaseVariant"}).json()["report"]["stale"] is False
    back = _post(env, t, "undo", baseRevision=1).json()
    assert back["report"]["stale"] is True and back["variant"]["buildingRevisionId"] == t.revision
    assert _ops(env, t, 2, {"type": "RebaseVariant"}, FLOOR).status_code == 200


def test_concurrent_undo_exactly_one_wins(env: Env) -> None:
    t = with_variant(env, env.tenant())
    assert _ops(env, t, 0, FLOOR).status_code == 200
    with ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(lambda r: _post(env, t, "undo", r, baseRevision=1).status_code, ("owner", "editor")))
    assert sorted(codes) == [200, 409] and len(_history(env, t)["items"]) == 3


@pytest.mark.parametrize("event,status", [("viewer", 403), ("removed", 404), ("variant", 404), ("change", 409)])
def test_event_while_restoring(env: Env, monkeypatch: pytest.MonkeyPatch, event: str, status: int) -> None:
    t = with_variant(env, env.tenant())
    assert _ops(env, t, 0, FLOOR).status_code == 200
    member = f"/v1/organizations/{t.org}/members/{t.ids['editor']}"
    calls: dict[str, tuple[Any, ...]] = {
        "viewer": ("PUT", member, {"role": "viewer"}), "removed": ("DELETE", member, None),
        "variant": ("DELETE", f"/v1/variants/{t.extra}", None),
        "change": ("POST", f"/v1/variants/{t.extra}/operations", {"baseRevision": 1, "operations": [WALL]})}
    limiter = env.app.state.limiter
    original = limiter.compute

    async def compute(*args: Any) -> Any:
        result = await original(*args)
        monkeypatch.setattr(limiter, "compute", original)
        method, path, body = calls[event]
        await asyncio.to_thread(env.ok, t.users["owner"], method, path, json=body)
        return result

    monkeypatch.setattr(limiter, "compute", compute)
    assert _post(env, t, "undo", baseRevision=1).status_code == status
    left = env.db.fetch("SELECT revision FROM immo.variant_revisions WHERE variant_id = $1", t.extra)
    assert len(left) == {"variant": 0, "change": 3}.get(event, 2)


def test_history_counts_and_is_bounded(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    t = with_variant(env, env.tenant())
    assert _ops(env, t, 0, SOFA).status_code == 200
    used = env.db.fetch("SELECT (SELECT sum(bytes) FROM immo.buildings WHERE tenant_id = $1)::bigint + "
                        "(SELECT sum(bytes + immo.plain_size(document)) FROM immo.variants WHERE tenant_id = $1)::bigint",
                        t.org)[0][0]
    with limited(env, max_bytes_per_organization=used + 50) as small:
        response = _post(small, t, "restore", baseRevision=1, revision=1)
        assert response.status_code == 403 and response.json()["detail"] == "Speicherkontingent erreicht"
    with limited(env, max_revisions_per_variant=2) as small:
        monkeypatch.setattr(designing, "restored", hang)  # abgewiesen, bevor gerechnet wird
        assert _post(small, t, "undo", baseRevision=1).status_code == 403
        assert _ops(small, t, 1, FLOOR).status_code == 403
    env.ok(t.users["editor"], "DELETE", f"/v1/variants/{t.extra}")
    assert not env.db.fetch("SELECT 1 FROM immo.variant_revisions WHERE tenant_id = $1", t.org)


def test_copy_starts_its_own_history(env: Env) -> None:
    t = with_variant(env, env.tenant())
    assert _ops(env, t, 0, SOFA).status_code == 200
    copy = env.ok(t.users["owner"], "POST", f"/v1/variants/{t.extra}/duplicate", json={"name": "Kopie"})["id"]
    history = env.ok(t.users["owner"], "GET", f"/v1/variants/{copy}/revisions")["items"]
    assert [(r["revision"], r["createdBy"]) for r in history] == [(0, t.ids["owner"])]


def test_migration_0005_on_filled_database(env: Env, tmp_path: Any) -> None:
    async def run() -> None:
        admin = await asyncpg.connect(**env.db.params("postgres"))
        await admin.execute("CREATE DATABASE bestand4 OWNER immo_owner")
        for path in sorted(MIGRATIONS.glob("000[1-4]*.sql")):
            (tmp_path / path.name).write_bytes(path.read_bytes())
        owner = await asyncpg.connect(**env.db.params("immo_owner", "bestand4"))
        super_ = await asyncpg.connect(**env.db.params("postgres", "bestand4"))
        try:
            assert len(await migrate(owner, tmp_path)) == 4
            user = await super_.fetchval("INSERT INTO immo.users (issuer, subject) VALUES ('i','s') RETURNING id")
            tenant = await super_.fetchval("INSERT INTO immo.organizations (tenant_id, name, created_by) "
                                           "VALUES (gen_random_uuid(), 'o', $1) RETURNING tenant_id", user)
            project = await super_.fetchval(
                "INSERT INTO immo.projects (tenant_id, name) VALUES ($1, 'p') RETURNING id", tenant)
            building = await super_.fetchval(
                "INSERT INTO immo.buildings (id, tenant_id, project_id, name, head_seq, head_revision) "
                "VALUES (gen_random_uuid(), $1, $2, 'b', 0, 'r') RETURNING id", tenant, project)
            await super_.execute("INSERT INTO immo.variants (id, tenant_id, building_id, name, revision, "
                                 "building_revision_id, document, created_by) "
                                 "VALUES (gen_random_uuid(), $1, $2, 'v', 7, 'r', '{\"ü\":1}', $3)", tenant, building, user)
            asset = await super_.fetchval(
                "INSERT INTO immo.assets (tenant_id, project_id, kind, name, content_type, size, sha256, quarantine_key, "
                "original_key, preview_key, created_by) VALUES ($1, $2, 'floorplan', 'a', 'image/png', 1, 'x', 'q', 'o', "
                "'p', $3) RETURNING id", tenant, project, user)
            await super_.execute("INSERT INTO immo.analyses (tenant_id, asset_id, method, status, started_at, created_by) "
                                 "VALUES ($1, $2, 'm', 'failed', '2026-01-02T00:00:00Z', $3)", tenant, asset, user)
            assert await migrate(owner, only=PLAIN) == ["0005_history.sql", "0006_hints.sql", "0007_backup.sql"]
            row = await super_.fetchrow("SELECT r.revision, r.document, r.created_by, v.bytes FROM immo.variant_revisions r "
                                        "JOIN immo.variants v ON v.id = r.variant_id")
            assert tuple(row) == (7, '{"ü":1}', user, 8)
            assert (await super_.fetchval("SELECT analysis_started_at FROM immo.users")).day == 2
            assert await super_.fetchval("SELECT bool_and(relforcerowsecurity) FROM pg_class "
                                         "WHERE relnamespace = 'immo'::regnamespace AND relkind = 'r'") is True
        finally:
            await owner.close()
            await super_.close()
            await admin.execute("DROP DATABASE bestand4")
            await admin.close()

    asyncio.run(run())
