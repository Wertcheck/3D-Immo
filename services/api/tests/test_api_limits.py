"""Grenzen, Kontingente, Herkunftsstempel, Startprüfung, Sperrreihenfolge."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from typing import Any

import asyncpg  # type: ignore[import-untyped]
import pytest
from apisupport import Env, add_level
from fastapi.testclient import TestClient
from immo_api import building as building_module
from immo_api.app import create_app
from immo_api.db import create_pool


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


def test_parallelism_time_budget_and_event_loop(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    release, running = threading.Event(), threading.Event()
    original = building_module._apply

    def slow(*args: Any) -> Any:
        running.set()
        release.wait(20)
        return original(*args)

    t = env.tenant()
    owner = t.users["owner"]
    second = env.ok(owner, "POST", f"/v1/projects/{t.project}/buildings", json={"name": "b"})
    monkeypatch.setattr(building_module, "_apply", slow)
    with limited(env, user_concurrency=1, request_timeout_s=1.5) as small:
        results: list[Any] = []
        thread = threading.Thread(target=lambda: results.append(
            _ops(small, owner, t.building, t.revision, add_level())))
        thread.start()
        try:
            assert running.wait(5)
            # Event-Loop ist frei; derselbe Nutzer bekommt keine zweite gleichzeitige Anfrage
            assert small.call("unbeteiligt", "GET", "/v1/me").status_code == 200
            assert small.call(owner, "GET", "/v1/me").status_code == 429
            thread.join(10)
            assert results[0].status_code == 503
            # der Thread läuft noch: keine weitere Berechnung dieses Nutzers
            assert _ops(small, owner, second["id"], second["revision"], add_level()).status_code == 429
        finally:
            release.set()
            thread.join(10)
    assert env.ok(owner, "GET", f"/v1/buildings/{t.building}")["revision"] == t.revision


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
            await create_pool(env.db.url("probe"))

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
