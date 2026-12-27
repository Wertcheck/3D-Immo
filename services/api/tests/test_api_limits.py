"""Grenzen, Kontingente, Herkunftsstempel, Startprüfung, Sperrreihenfolge."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from typing import Any
from uuid import uuid4

import asyncpg  # type: ignore[import-untyped]
import pytest
from apisupport import VAULT, Env, add_level, announce, environment, hang, join, picture
from fastapi.testclient import TestClient
from immo_api import modeling
from immo_api.app import create_app
from immo_api.db import create_pool
from immo_api.main import _without_query


@contextmanager
def limited(env: Env, **changes: Any) -> Iterator[Env]:
    settings = replace(env.settings, **changes)
    app = create_app(settings)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield replace(env, client=client, app=app, settings=settings)


def _ops(env: Env, subject: str, building: str, base: str, *ops: Any) -> Any:
    return env.call(subject, "POST", f"/v1/buildings/{building}/operations",
                    json={"baseRevision": base, "operations": list(ops)})


def test_operation_count_is_limited(env: Env) -> None:
    t = env.tenant()
    response = _ops(env, t.users["owner"], t.building, t.revision, *[add_level(f"l{i}") for i in range(101)])
    assert response.status_code == 422


def test_rate_limit_per_user(env: Env) -> None:
    with limited(env, requests_per_minute=3) as small:
        time.sleep(max(0.0, 2 - (60 - time.monotonic() % 60)))  # nicht über die Fenstergrenze
        codes = [small.call("ratenlimit", "GET", "/v1/me").status_code for _ in range(4)]
        assert codes == [200, 200, 200, 429]
        assert small.call("anderer", "GET", "/v1/me").status_code == 200


def test_calculation_is_aborted_and_holds_nothing(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """Endlose Berechnungen belegen weder Verbindungen noch Sperren und enden mit dem Zeitbudget."""
    t = env.tenant()
    owner, other = t.users["owner"], t.users["editor"]
    original = modeling.apply
    monkeypatch.setattr(modeling, "apply", hang)
    with limited(env, request_timeout_s=3.0) as small:
        assert small.client.portal is not None
        processes = [p._process for p in small.app.state.limiter._idle]
        results: list[Any] = []
        threads = [threading.Thread(target=lambda u=user: results.append(
            _ops(small, u, t.building, t.revision, add_level()))) for user in (owner, other)]
        for thread in threads:
            thread.start()
        while small.app.state.limiter._idle:
            time.sleep(0.02)
        pool = small.app.state.pool
        assert pool.get_size() == pool.get_idle_size()  # keine Verbindung belegt
        assert _ops(small, owner, t.building, t.revision, add_level()).status_code == 429
        assert small.ok(owner, "GET", f"/v1/buildings/{t.building}")["revision"] == t.revision
        locks = env.db.fetch("SELECT 1 FROM pg_locks l JOIN pg_class c ON c.oid = l.relation "
                             "WHERE c.relnamespace = 'immo'::regnamespace AND l.mode LIKE '%Share%'")
        assert locks == []
        for thread in threads:
            thread.join(10)
        assert [r.status_code for r in results] == [503, 503]
        assert all(p.returncode is not None for p in processes)
        monkeypatch.setattr(modeling, "apply", original)
        assert _ops(small, owner, t.building, t.revision, add_level()).status_code == 201


def test_parallel_requests_per_user(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    t = env.tenant()
    monkeypatch.setattr(modeling, "apply", hang)
    with limited(env, user_concurrency=1, request_timeout_s=1.5) as small:
        thread = threading.Thread(target=_ops, args=(small, t.users["owner"], t.building, t.revision, add_level()))
        thread.start()
        while small.app.state.limiter._idle[1:]:
            time.sleep(0.02)
        assert small.call(t.users["owner"], "GET", "/v1/me").status_code == 429
        assert small.call("unbeteiligt", "GET", "/v1/me").status_code == 200
        thread.join(10)


def test_crashed_process_is_replaced(env: Env) -> None:
    t = env.tenant()
    with limited(env, model_workers=1) as small:
        assert small.client.portal is not None
        small.client.portal.call(small.app.state.limiter._idle[0].stop)
        assert _ops(small, t.users["owner"], t.building, t.revision, add_level()).status_code == 201


async def nothing() -> tuple[Any, ...]:
    return ()


def test_model_process_gets_no_secrets(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IMMO_GEHEIM", "x")
    with limited(env) as small:
        assert small.client.portal is not None
        seen = small.client.portal.call(small.app.state.limiter.compute, uuid4(), environment, nothing)
    assert "PYTHONPATH" in seen and not [name for name in seen if name.startswith("IMMO")]


def test_byte_quota(env: Env) -> None:
    t = env.tenant()
    owner = t.users["owner"]
    used = env.db.fetch("SELECT bytes FROM immo.buildings WHERE id = $1", t.building)[0][0]
    stored = env.db.fetch("SELECT sum(immo.plain_size(document)) FROM immo.revisions WHERE building_id = $1",
                          t.building)[0][0]
    assert used == stored > 0
    with limited(env, max_bytes_per_organization=used + 2000) as small:
        assert announce(small, owner, t.project, b"x" * 1500).status_code == 201
        responses = (_ops(small, owner, t.building, t.revision, add_level()),
                     announce(small, owner, t.project, b"x" * 1500),
                     small.call(owner, "POST", f"/v1/projects/{t.project}/buildings", json={"name": "x" * 200}))
        for response in responses:
            assert response.status_code == 403 and response.json()["detail"] == "Speicherkontingent erreicht"


def test_cors_is_a_narrow_list(env: Env) -> None:
    for origin in ("*", "http://example.org", "https://a.example/pfad", "null"):
        with pytest.raises(ValueError):
            replace(env.settings, cors_origins=(origin,))
    preflight = {"Access-Control-Request-Method": "PATCH", "Access-Control-Request-Headers": "authorization"}
    with limited(env, cors_origins=("https://app.example",)) as small:
        good = small.client.options("/v1/me", headers=preflight | {"Origin": "https://app.example"})
        assert good.headers["access-control-allow-origin"] == "https://app.example"
        assert "access-control-allow-credentials" not in good.headers
        denied = small.client.options("/v1/me", headers=preflight | {"Origin": "https://evil.example"})
        assert denied.status_code == 400 and "access-control-allow-origin" not in denied.headers
        # auch Fehlerantworten sind für die Web-App lesbar
        assert small.client.get("/v1/me", headers={"Origin": "https://app.example"}
                                ).headers["access-control-allow-origin"] == "https://app.example"
    assert "access-control-allow-origin" not in env.client.get("/v1/me", headers={"Origin": "https://a.example"}).headers


def test_access_log_hides_signatures() -> None:
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                               ("127.0.0.1:1", "PUT", "/v1/uploads/a/b?signature=geheim", "1.1", 204), None)
    assert _without_query(record) and "geheim" not in record.getMessage() and "/v1/uploads/a/b" in record.getMessage()


def test_member_change_while_member_creates_project_does_not_deadlock(env: Env) -> None:
    """Genau die Verschränkung der Security-Prüfung vom 2026-12-25, erzwungen."""
    t = env.tenant()

    async def run() -> int:
        member = await asyncpg.connect(**env.db.params("immo_app"))
        try:
            async with member.transaction():
                await member.execute("SELECT set_config('app.tenant_id', $1, true)", t.org)
                await member.execute("SELECT 1 FROM immo.memberships WHERE user_id = $1 FOR SHARE", t.ids["editor"])
                change = asyncio.create_task(asyncio.to_thread(
                    env.call, t.users["owner"], "PUT", f"/v1/organizations/{t.org}/members/{t.ids['editor']}",
                    json={"role": "viewer"}))
                while not await asyncio.to_thread(
                        env.db.fetch, "SELECT 1 FROM pg_stat_activity WHERE usename = 'immo_app' "
                                      "AND wait_event_type = 'Lock'"):
                    assert not change.done()
                    await asyncio.sleep(0.02)
                await member.execute("INSERT INTO immo.projects (tenant_id, name) VALUES ($1, 'x')", t.org)
            return int((await change).status_code)
        finally:
            await member.close()

    assert asyncio.run(run()) == 200


def test_mixed_load_has_no_server_errors(env: Env) -> None:
    """Rollenwechsel, Projektanlage, Bearbeitung und Löschung gleichzeitig."""
    t = env.tenant()
    owner, editor = t.users["owner"], t.users["editor"]
    second = join(env, t, f"zweiter-{t.org}", "owner")

    def roles(i: int) -> Any:
        return env.call(owner, "PUT", f"/v1/organizations/{t.org}/members/{t.ids['editor']}",
                        json={"role": ("editor", "viewer")[i % 2]})

    def create(i: int) -> Any:
        return env.call(editor, "POST", f"/v1/organizations/{t.org}/projects", json={"name": f"p{i}"})

    def churn(i: int) -> Any:
        project = env.call(second, "POST", f"/v1/organizations/{t.org}/projects", json={"name": "weg"}).json()
        with ThreadPoolExecutor(3) as inner:
            path = f"/v1/projects/{project['id']}"
            jobs = [inner.submit(env.call, second, "POST", f"{path}/buildings", json={"name": "b"}),
                    inner.submit(announce, env, second, project["id"], picture()),
                    inner.submit(env.call, second, "DELETE", path)]
            return max((j.result() for j in jobs), key=lambda r: r.status_code)

    with ThreadPoolExecutor(12) as pool:
        codes = [r.status_code for r in pool.map(lambda job: job[0](job[1]), [
            (f, i) for i in range(40) for f in (roles, create, churn)])]
    assert max(codes) < 500, sorted(set(codes))
    assert 201 in codes and 200 in codes
    gone = env.call(owner, "DELETE", f"/v1/organizations/{t.org}")
    assert gone.status_code == 204, gone.text


def test_pool_exhaustion_is_503(env: Env) -> None:
    with limited(env, acquire_timeout_s=0.3) as small:
        assert small.client.portal is not None
        pool = small.app.state.pool
        held = [small.client.portal.call(pool.acquire) for _ in range(pool.get_max_size())]
        try:
            assert small.call("voll", "GET", "/v1/me").status_code == 503
        finally:
            for connection in held:
                small.client.portal.call(pool.release, connection)


def test_quotas(env: Env) -> None:
    with limited(env, max_organizations_per_user=1, max_projects_per_organization=1,
                 max_buildings_per_project=1, max_revisions_per_building=1) as small:
        user = "kontingent"
        org = small.ok(user, "POST", "/v1/organizations", json={"name": "a"})["id"]
        projects = f"/v1/organizations/{org}/projects"
        project = small.ok(user, "POST", projects, json={"name": "p"})["id"]
        buildings = f"/v1/projects/{project}/buildings"
        created = small.ok(user, "POST", buildings, json={"name": "b"})
        first = _ops(small, user, created["id"], created["revision"], add_level())
        assert first.status_code == 201, first.text
        for response in (
            small.call(user, "POST", "/v1/organizations", json={"name": "a"}),
            small.call(user, "POST", projects, json={"name": "p"}),
            small.call(user, "POST", buildings, json={"name": "b"}),
            _ops(small, user, created["id"], first.json()["revision"], add_level("l2")),
        ):
            assert response.status_code == 403 and response.json()["detail"] == "Kontingent erreicht"


def test_stored_operations_contain_only_server_metadata(env: Env) -> None:
    t = env.tenant()
    evil = {"provenance": {"method": "device_scan", "createdAt": "1999-01-01T00:00:00Z", "sourceId": "src_evil",
                           "pipelineVersion": "evil-1", "timeRangeMs": [1, 2]},
            "confidence": 0.125, "verification": "measured"}
    op = add_level()
    element = op["element"]
    element["existence"] = evil
    for name, value in element.items():
        if isinstance(value, dict) and "value" in value:
            element[name] = {"value": value["value"], **evil}
    node = {"op": "AddElement", "levelId": "lvl1", "element": {
        "type": "node", "id": "n1", "existence": evil, "position": {"value": {"x": 0, "y": 0}, **evil}}}
    move = {"op": "MoveNode", "nodeId": "n1", "position": {"x": 5, "y": 5}, "meta": evil}
    change = {"op": "SetAttribute", "elementId": "lvl1", "field": "index", "value": 1, "meta": evil}
    response = _ops(env, t.users["editor"], t.building, t.revision, op, node, move, change)
    assert response.status_code == 201, response.text
    document = env.db.fetch("SELECT document FROM immo.revisions WHERE building_id = $1 AND seq = 1",
                            t.building)[0]["document"]
    for trace in ("device_scan", "1999-01-01", "src_evil", "evil-1", "0.125", '"measured"', "[1,2]"):
        assert trace not in document, trace


def test_app_refuses_member_of_definer(env: Env) -> None:
    env.db.fetch("CREATE ROLE probe LOGIN")
    try:
        env.db.fetch("GRANT immo_definer TO probe WITH INHERIT FALSE")

        async def run() -> None:
            await create_pool(env.db.url("probe"), VAULT)

        with pytest.raises(RuntimeError):
            asyncio.run(run())
    finally:
        env.db.fetch("DROP ROLE probe")


def test_unauthorized_member_request_does_not_wait_for_organization_lock(env: Env) -> None:
    t = env.tenant()

    async def run() -> int:
        holder = await asyncpg.connect(**env.db.params("postgres"))
        try:
            async with holder.transaction():
                await holder.execute("SELECT 1 FROM immo.organizations WHERE tenant_id = $1 FOR UPDATE", t.org)
                response = await asyncio.to_thread(
                    env.call, t.users["editor"], "GET", f"/v1/organizations/{t.org}/members")
                return int(response.status_code)
        finally:
            await holder.close()

    started = time.monotonic()
    assert asyncio.run(run()) == 403
    assert time.monotonic() - started < 3
