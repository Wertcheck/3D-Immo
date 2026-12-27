"""Freigabelinks: Roadmap Phase 4, Tests 1 bis 4, T-09 und Negativtests auf Quellen."""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import asyncpg  # type: ignore[import-untyped]
import pytest
from apisupport import VAULT, Env, Tenant, join, objects, ready_asset, room_operations, share_body, with_variant
from immo_api import deletion, shares
from test_api_design import FLOOR, SOFA, glb_json
from test_api_limits import limited


def _open(env: Env, token: str | None, path: str = "") -> Any:
    return env.client.get(f"/v1/shared{path}", headers={"X-Share-Token": token} if token is not None else {})


def _shared(env: Env, t: Tenant, role: str = "editor", *items: Any) -> tuple[dict[str, Any], str]:
    created = env.ok(t.users[role], "POST", f"/v1/projects/{t.project}/shares", json=share_body(t, *items))
    return created["share"], created["token"]


def _both(t: Tenant) -> tuple[dict[str, Any], dict[str, Any]]:
    return ({"kind": "plan_svg", "buildingId": t.building, "levelId": "lvl1"},
            {"kind": "model_glb", "buildingId": t.building, "variantId": t.extra})


def _assert_closed(env: Env, token: str | None, object_id: str) -> None:
    reference = _open(env, "x" * 43)
    for response in (_open(env, token), _open(env, token, f"/objects/{object_id}")):
        assert response.status_code == 404
        assert (response.content, dict(response.headers)) == (reference.content, dict(reference.headers))


def test_share_shows_selected_files_of_a_fixed_state(env: Env) -> None:
    t = with_variant(env, env.tenant())
    env.ok(t.users["editor"], "POST", f"/v1/variants/{t.extra}/operations",
           json={"baseRevision": 0, "operations": [SOFA, FLOOR]})
    asset = ready_asset(env, t)
    share, token = _shared(env, t, "editor", *_both(t))
    opened = _open(env, token)
    assert opened.status_code == 200
    body = opened.json()
    assert set(body) == {"name", "expiresAt", "items"} and body["name"] == "Für die Familie"
    assert [set(i) for i in body["items"]] == [{"id", "kind", "title"}] * 2
    plan, model = (_open(env, token, f"/objects/{i['id']}") for i in body["items"])
    assert plan.headers["content-type"].startswith("image/svg+xml") and plan.text.startswith("<svg")
    assert "objects" in {n["name"] for n in glb_json(model.content)["nodes"]}
    for response in (opened, plan, model):
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["referrer-policy"] == "no-referrer"
        assert "noindex" in response.headers["x-robots-tag"]
    # spätere Änderungen erscheinen nicht
    env.ok(t.users["editor"], "POST", f"/v1/buildings/{t.building}/operations", json={
        "baseRevision": t.revision, "operations": [
            {"op": "SetAttribute", "elementId": "s1", "field": "name", "value": "Neuer Name"}]})
    assert _open(env, token, f"/objects/{body['items'][0]['id']}").content == plan.content
    assert [i["title"] for i in body["items"]] == ["Grundriss 1", "3D-Modell 1"]
    for data in (opened.content, plan.content, model.content):  # Namen von Gebäude, Projekt und Variante
        assert b"Geheim-Haus" not in data and b"Geheim-Projekt" not in data and b"Geheim-Variante" not in data
    assert "Geheim-Haus" in env.call(
        t.users["editor"], "GET", f"/v1/buildings/{t.building}/levels/lvl1/plan.svg").text
    # keine internen Kennungen, Speicherpfade oder Quellen
    internal = [t.org, t.project, t.building, t.extra, asset["id"], asset["sha256"], share["id"], *t.ids.values()]
    for data in (opened.content, plan.content, model.content, repr([dict(r.headers) for r in (
            opened, plan, model)]).encode()):
        assert not [i for i in internal if i.encode() in data]
        assert not re.search(rb"\b(lvl1|w0|n1|s1|o1|f1|provenance|sourceId|shared/)\b", data)
    log = env.db.fetch("SELECT action, actor_id::text FROM immo.audit_log WHERE tenant_id = $1 "
                       "AND action LIKE 'share.%' ORDER BY id", t.org)
    assert [r["action"] for r in log] == ["share.created", "share.viewed", "share.object_viewed",
                                          "share.object_viewed", "share.object_viewed"]
    assert {r["actor_id"] for r in log[1:]} == {share["id"]}


def test_token_is_strong_and_stored_only_as_hash(env: Env, caplog: Any) -> None:
    t = with_variant(env, env.tenant())
    share, token = _shared(env, t)
    _, second = _shared(env, t)
    assert len(token) == 43 and token != second
    _open(env, token)
    for (table,) in env.db.fetch("SELECT table_name FROM information_schema.tables WHERE table_schema = 'immo'"):
        assert not env.db.fetch(f"SELECT 1 FROM immo.{table} x WHERE x::text LIKE '%' || $1 || '%'", token)
    listed = env.ok(t.users["owner"], "GET", f"/v1/projects/{t.project}/shares")["items"]
    assert share in listed and "token" not in json.dumps(listed).lower()
    assert token not in caplog.text


def test_token_reaches_nothing_else(env: Env) -> None:
    t, other = with_variant(env, env.tenant()), with_variant(env, env.tenant())
    asset = ready_asset(env, t)
    share, token = _shared(env, t)
    hidden, _ = _shared(env, t, "owner", *_both(t))
    foreign, _ = _shared(env, other)
    for object_id in (hidden["items"][0]["id"], foreign["items"][0]["id"], asset["id"], t.extra, t.building,
                      share["id"], str(uuid4())):
        _assert_closed_object = _open(env, token, f"/objects/{object_id}")
        assert _assert_closed_object.status_code == 404
    paths = [f"/v1/assets/{asset['id']}/{p}" for p in ("preview", "original")] + [
        f"/v1/buildings/{t.building}", f"/v1/variants/{t.extra}", f"/v1/projects/{t.project}/shares",
        f"/v1/organizations/{t.org}/export", "/v1/me"]
    for path in paths:
        for headers in ({"X-Share-Token": token}, {"Authorization": f"Bearer {token}"}):
            assert env.client.get(path, headers=headers).status_code == 401
    assert env.client.get("/v1/shared", params={"token": token}).status_code == 404


def test_sources_cannot_be_shared(env: Env) -> None:
    t = with_variant(env, env.tenant())
    asset = ready_asset(env, t)
    for item in ({"kind": "asset", "buildingId": t.building}, {"kind": "original", "assetId": asset["id"]},
                 {"kind": "plan_svg", "buildingId": t.building, "levelId": "lvl1", "assetId": asset["id"]},
                 {"kind": "plan_svg", "buildingId": t.building}, {"kind": "plan_pdf", "buildingId": t.building},
                 {"kind": "plan_svg", "buildingId": t.building, "levelId": "lvl1", "variantId": t.extra}):
        assert env.call(t.users["owner"], "POST", f"/v1/projects/{t.project}/shares",
                        json=share_body(t, item)).status_code == 422
    assert not [p for p in objects(env, t.org) if p.parent.name == "shared"]


def test_viewer_can_neither_create_nor_revoke(env: Env) -> None:
    """Roadmap 1 bis 4: Viewer verweigert, Bestand unverändert, Owner und Editor dürfen."""
    t = with_variant(env, env.tenant())
    viewer, path = t.users["viewer"], f"/v1/projects/{t.project}/shares"
    for creator, revoker in (("owner", "editor"), ("editor", "owner")):
        share, token = _shared(env, t, creator)
        before = env.ok(t.users["owner"], "GET", path)
        assert env.call(viewer, "POST", path, json=share_body(t)).status_code == 403
        assert env.call(viewer, "DELETE", f"/v1/shares/{share['id']}").status_code == 403
        assert env.call(viewer, "GET", path).status_code == 403
        assert env.ok(t.users["owner"], "GET", path) == before and _open(env, token).status_code == 200
        env.ok(t.users[revoker], "DELETE", f"/v1/shares/{share['id']}")
        _assert_closed(env, token, share["items"][0]["id"])


def test_expiry(env: Env) -> None:
    t = with_variant(env, env.tenant())
    now = datetime.now(UTC)
    for bad in ((now - timedelta(seconds=1)).isoformat(), (now + timedelta(days=31)).isoformat(),
                (now + timedelta(days=1)).replace(tzinfo=None).isoformat(), None):
        assert env.call(t.users["owner"], "POST", f"/v1/projects/{t.project}/shares",
                        json=share_body(t, expiresAt=bad)).status_code == 422
    share, token = _shared(env, t)
    env.db.fetch("UPDATE immo.shares SET expires_at = now() - interval '1 second' WHERE id = $1", share["id"])
    _assert_closed(env, token, share["items"][0]["id"])
    _assert_closed(env, None, share["items"][0]["id"])
    _assert_closed(env, "", share["items"][0]["id"])
    _assert_closed(env, "x" * 5000, share["items"][0]["id"])


@pytest.mark.parametrize("what", ["share", "variant", "building", "project", "organization"])
def test_deletion_ends_share_at_once(env: Env, what: str) -> None:
    t = with_variant(env, env.tenant())
    share, token = _shared(env, t, "editor", *_both(t))
    path = {"share": f"/v1/shares/{share['id']}", "variant": f"/v1/variants/{t.extra}",
            "building": f"/v1/buildings/{t.building}", "project": f"/v1/projects/{t.project}",
            "organization": f"/v1/organizations/{t.org}"}[what]
    assert len(objects(env, t.org)) == 2
    env.ok(t.users["owner"], "DELETE", path)
    _assert_closed(env, token, share["items"][0]["id"])
    assert objects(env, t.org) == []
    for table in ("shares", "share_items"):
        assert env.db.fetch(f"SELECT 1 FROM immo.{table} WHERE tenant_id = $1", t.org) == []


@pytest.mark.parametrize("change", ["viewer", "removed"])
def test_share_ends_with_the_right_of_its_creator(env: Env, change: str) -> None:
    t = with_variant(env, env.tenant())
    share, token = _shared(env, t, "editor")
    _, kept = _shared(env, t, "owner")
    member = f"/v1/organizations/{t.org}/members/{t.ids['editor']}"
    if change == "viewer":
        env.ok(t.users["owner"], "PUT", member, json={"role": "viewer"})
    else:
        env.ok(t.users["owner"], "DELETE", member)
    _assert_closed(env, token, share["items"][0]["id"])
    env.ok(t.users["owner"], "PUT", member, json={"role": "editor"})
    _assert_closed(env, token, share["items"][0]["id"])  # lebt nicht wieder auf
    assert _open(env, kept).status_code == 200


def test_open_share_checks_creator_itself(env: Env) -> None:
    """Auch ohne den Aufräumschritt der Anwendung gilt der Link nicht mehr."""
    t = with_variant(env, env.tenant())
    share, token = _shared(env, t, "editor")
    env.db.fetch("UPDATE immo.memberships SET role = 'viewer' WHERE user_id = $1", t.ids["editor"])
    _assert_closed(env, token, share["items"][0]["id"])


def test_failed_creation_leaves_nothing(env: Env) -> None:
    t = with_variant(env, env.tenant())
    good, _ = _both(t)
    response = env.call(t.users["owner"], "POST", f"/v1/projects/{t.project}/shares",
                        json=share_body(t, good, good | {"levelId": "fehlt"}))
    assert response.status_code == 404
    with limited(env, max_shares_per_project=0) as small:
        assert small.call(t.users["owner"], "POST", f"/v1/projects/{t.project}/shares",
                          json=share_body(t)).status_code == 403
    assert objects(env, t.org) == []
    assert env.ok(t.users["owner"], "GET", f"/v1/projects/{t.project}/shares")["items"] == []


def test_token_requests_are_rate_limited(env: Env) -> None:
    with limited(env, shared_requests_per_minute=5) as small:
        codes = [_open(small, f"falsch-{i}").status_code for i in range(7)]
    assert codes[:3] == [404] * 3 and codes[-1] == 429  # Fenstergrenze kann einmal neu zählen


def test_titles_are_neutral_unless_given(env: Env) -> None:
    t = with_variant(env, env.tenant())
    plan, model = _both(t)
    share, token = _shared(env, t, "editor", plan, plan | {"title": "Erdgeschoss"}, plan, model)
    assert [i["title"] for i in share["items"]] == ["Grundriss 1", "Erdgeschoss", "Grundriss 3", "3D-Modell 1"]
    assert "Erdgeschoss" in _open(env, token, f"/objects/{share['items'][1]['id']}").text
    for title in ("", " ", "x" * 71, "a\nb"):
        assert env.call(t.users["owner"], "POST", f"/v1/projects/{t.project}/shares",
                        json=share_body(t, plan | {"title": title})).status_code == 422


def _maximum(env: Env, t: Tenant, count: int) -> list[str]:
    """`count` Freigaben des Editors mit je 10 Dateien, direkt geschrieben."""
    env.db.fetch(
        "INSERT INTO immo.shares (tenant_id, project_id, name, token_hash, expires_at, created_by) "
        "SELECT $1::uuid, $2, $6, encode(sha256(convert_to($4::text || n, 'UTF8')), 'hex'), "
        "now() + interval '5 days', $3 FROM generate_series(1, $5::int) n",
        t.org, t.project, t.ids["editor"], t.org, count, "x")
    env.db.fetch(
        "INSERT INTO immo.share_items (tenant_id, share_id, position, kind, title, building_id, "
        "building_revision_id, object_key, size) SELECT s.tenant_id, s.id, n, 'plan_svg', $3, $2, 'r', "
        "s.tenant_id || '/shared/' || md5(s.id::text || n) || md5(n || s.id::text), 1 "
        "FROM immo.shares s, generate_series(1, 10) n WHERE s.tenant_id = $1", t.org, t.building, "t")
    for row in env.db.fetch("SELECT object_key FROM immo.share_items WHERE tenant_id = $1", t.org):
        path = env.settings.storage_root / row["object_key"]
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as file:
            sealed = VAULT.file_writer(row["object_key"], file)
            sealed.write(b"x")
            sealed.close()
    return [f"{t.org}{n}" for n in range(1, count + 1)]


@pytest.mark.parametrize("role", ["viewer", None])
def test_removal_works_with_the_maximum_number_of_shares(env: Env, role: str | None) -> None:
    """S-1: Der Rechteentzug darf nicht von der Zahl der Freigaben abhängen."""
    t = env.tenant()
    tokens = _maximum(env, t, env.settings.max_shares_per_creator)
    assert _open(env, tokens[0]).status_code == 200
    path = f"/v1/organizations/{t.org}/members/{t.ids['editor']}"
    started = time.monotonic()
    if role:
        env.ok(t.users["owner"], "PUT", path, json={"role": role})
    else:
        env.ok(t.users["owner"], "DELETE", path)
    assert time.monotonic() - started < 3
    assert {_open(env, token).status_code for token in tokens[::25]} == {404}
    assert objects(env, t.org) == []
    journal = env.db.fetch("SELECT 1 FROM immo.deletion_journal WHERE tenant_id = $1 AND kind = 'share'", t.org)
    assert len(journal) == len(tokens)


def test_removal_does_not_depend_on_cleanup(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    from test_api_lifecycle import _sweep

    t = env.tenant()
    tokens = _maximum(env, t, 5)

    async def broken(*_: Any) -> None:
        raise OSError

    monkeypatch.setattr(deletion, "_clear", broken)
    env.ok(t.users["owner"], "DELETE", f"/v1/organizations/{t.org}/members/{t.ids['editor']}")
    assert _open(env, tokens[0]).status_code == 404 and len(objects(env, t.org)) == 50
    assert env.ok(t.users["owner"], "GET", f"/v1/projects/{t.project}/shares")["items"] == []
    monkeypatch.undo()
    _sweep(env)
    assert objects(env, t.org) == []
    assert not env.db.fetch("SELECT 1 FROM immo.share_ends WHERE tenant_id = $1", t.org)


def test_share_quotas(env: Env) -> None:
    t = with_variant(env, env.tenant())
    path = f"/v1/projects/{t.project}/shares"
    with limited(env, max_shares_per_creator=1, max_shares_per_organization=2) as small:
        first = small.ok(t.users["editor"], "POST", path, json=share_body(t))["share"]["id"]
        assert small.call(t.users["editor"], "POST", path, json=share_body(t)).status_code == 403
        small.ok(t.users["owner"], "POST", path, json=share_body(t))
        third = join(env, t, f"dritter-{t.org}")
        assert small.call(third, "POST", path, json=share_body(t)).status_code == 403
        small.ok(t.users["editor"], "DELETE", f"/v1/shares/{first}")
        small.ok(third, "POST", path, json=share_body(t))


@contextmanager
def _long_deletion(env: Env, t: Tenant) -> Iterator[None]:
    """Eine laufende Löschung des Projekts, die ihre Zeilen gesperrt hält."""
    ready, stop = threading.Event(), threading.Event()

    async def hold() -> None:
        connection = await asyncpg.connect(**env.db.params("postgres"))
        transaction = connection.transaction()
        await transaction.start()
        await connection.execute("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", f"delete:{t.project}")
        await connection.execute("DELETE FROM immo.projects WHERE id = $1", t.project)
        ready.set()
        await asyncio.to_thread(stop.wait)
        await transaction.rollback()
        await connection.close()

    thread = threading.Thread(target=lambda: asyncio.run(hold()))
    thread.start()
    ready.wait(10)
    try:
        yield
    finally:
        stop.set()
        thread.join(10)


def test_revocation_and_removal_during_a_long_deletion(env: Env) -> None:
    """S-4: Beides wartet nicht auf die Sperren der Löschung, auch wenn die Person dauernd selbst Sperren hält."""
    t = with_variant(env, env.tenant())
    share, token = _shared(env, t, "owner")
    _, other = _shared(env, t, "editor")
    with _long_deletion(env, t):
        started = time.monotonic()
        env.ok(t.users["owner"], "DELETE", f"/v1/shares/{share['id']}")
        assert _open(env, token).status_code == 404 and time.monotonic() - started < 3
        stop = threading.Event()

        def flood() -> None:
            while not stop.is_set():
                env.call(t.users["editor"], "PATCH", f"/v1/projects/{t.project}", json={"name": "x"})

        threads = [threading.Thread(target=flood) for _ in range(4)]
        for index, thread in enumerate(threads):
            thread.start()
            time.sleep(0.5 * (index > 0))
        started = time.monotonic()
        response = env.call(t.users["owner"], "DELETE", f"/v1/organizations/{t.org}/members/{t.ids['editor']}")
        took = time.monotonic() - started
        stop.set()
        for thread in threads:
            thread.join(20)
        assert response.status_code == 204 and took < 12, (response.text, took)
        assert _open(env, other).status_code == 404


@pytest.mark.parametrize("what", ["file", "source", "undo"])
def test_lost_source_ends_shares(env: Env, what: str) -> None:
    """S-3, vorsichtig bis Modelle auf Dateien verweisen."""
    t = with_variant(env, env.tenant())
    asset = ready_asset(env, t)
    path = f"/v1/buildings/{t.building}"
    source = {"op": "AddSource", "source": {"id": "src1", "kind": "floorplan"}}
    revision = env.ok(t.users["editor"], "POST", f"{path}/operations", json={
        "baseRevision": t.revision, "operations": [source]})["revision"]
    _, token = _shared(env, t)
    second = env.ok(t.users["owner"], "POST", f"/v1/projects/{t.project}/buildings", json={"name": "zweites"})
    env.ok(t.users["owner"], "POST", f"/v1/buildings/{second['id']}/operations", json={
        "baseRevision": second["revision"], "operations": room_operations()})
    _, elsewhere = _shared(env, t, "editor", {"kind": "plan_svg", "buildingId": second["id"], "levelId": "lvl1"})
    if what == "file":
        response = env.call(t.users["owner"], "DELETE", f"/v1/assets/{asset['id']}")
    elif what == "source":
        response = env.call(t.users["owner"], "POST", f"{path}/operations", json={
            "baseRevision": revision, "operations": [{"op": "DeleteSource", "sourceId": "src1"}]})
    else:
        response = env.call(t.users["owner"], "POST", f"{path}/undo", json={"baseRevision": revision})
    assert response.status_code < 300, response.text
    # Undo behält nach immo_model alle Quellen
    assert response.headers.get("x-ended-shares") == {"file": "2", "source": "1", "undo": None}[what]
    assert _open(env, token).status_code == (200 if what == "undo" else 404)
    assert _open(env, elsewhere).status_code == (404 if what == "file" else 200)


@pytest.mark.parametrize("event,status", [
    ("viewer", 403), ("removed", 404), ("asset", 409), ("variant", 404), ("building", 404), ("project", 404)])
def test_event_while_share_is_being_created(env: Env, monkeypatch: pytest.MonkeyPatch, event: str, status: int) -> None:
    t = with_variant(env, env.tenant())
    asset = ready_asset(env, t)
    owner, member = t.users["owner"], f"/v1/organizations/{t.org}/members/{t.ids['editor']}"
    calls: dict[str, tuple[Any, ...]] = {
        "viewer": ("PUT", member, {"role": "viewer"}), "removed": ("DELETE", member),
        "asset": ("DELETE", f"/v1/assets/{asset['id']}"), "variant": ("DELETE", f"/v1/variants/{t.extra}"),
        "building": ("DELETE", f"/v1/buildings/{t.building}"), "project": ("DELETE", f"/v1/projects/{t.project}")}
    method, path, *body = calls[event]
    original = shares._render

    async def render(*args: Any) -> int:
        size = await original(*args)
        if args[2].kind == "model_glb":  # nach der letzten Datei, vor dem Speichern
            await asyncio.to_thread(env.ok, owner, method, path, json=body[0] if body else None)
        return size

    monkeypatch.setattr(shares, "_render", render)
    response = env.call(t.users["editor"], "POST", f"/v1/projects/{t.project}/shares", json=share_body(t, *_both(t)))
    assert response.status_code == status, response.text
    assert not [p for p in objects(env, t.org) if p.parent.name == "shared"]
    assert not env.db.fetch("SELECT 1 FROM immo.shares WHERE tenant_id = $1", t.org)


def test_creation_and_deletion_in_parallel_leave_no_open_share(env: Env) -> None:
    """Ohne erzwungene Reihenfolge: danach ist jeder Link zu, dessen Inhalt fehlt, und nichts bleibt liegen."""
    from test_api_lifecycle import _sweep

    for _ in range(4):
        t = with_variant(env, env.tenant())
        with ThreadPoolExecutor(3) as pool:
            jobs = [pool.submit(env.call, t.users[role], "POST", f"/v1/projects/{t.project}/shares",
                                json=share_body(t, *_both(t))) for role in ("owner", "editor")]
            gone = pool.submit(env.call, t.users["owner"], "DELETE", f"/v1/variants/{t.extra}")
            responses = [job.result() for job in jobs]
            assert gone.result().status_code == 204
        assert {r.status_code for r in responses} <= {201, 404, 409}
        for response in responses:
            if response.status_code == 201:
                assert _open(env, response.json()["token"]).status_code == 404
        _sweep(env)
        assert not [p for p in objects(env, t.org) if p.parent.name == "shared"]


def test_private_headers_on_every_answer(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """S-8: auch an Fehlern der Middleware und an der Antwort mit dem Token."""
    t = with_variant(env, env.tenant())
    created = env.call(t.users["owner"], "POST", f"/v1/projects/{t.project}/shares", json=share_body(t))
    token = created.json()["token"]
    responses = [created, _open(env, token), _open(env, "falsch"), _open(env, token, "/objects/keine-id"),
                 _open(env, token, "/unbekannt"), env.client.post("/v1/shared")]
    with limited(env, shared_requests_per_minute=1) as small:
        responses += [_open(small, "x") for _ in range(3)]
    with limited(env, request_timeout_s=0.3) as small:
        async def slow(*_: Any) -> Any:
            await asyncio.sleep(5)

        monkeypatch.setattr(shares, "_items", slow)
        responses.append(_open(small, token))

        async def broken(*_: Any) -> Any:
            raise RuntimeError

        monkeypatch.setattr(shares, "_items", broken)
        responses.append(_open(small, token))
    assert {200, 201, 404, 405, 422, 429, 500, 503} == {r.status_code for r in responses}
    for response in responses:
        assert response.headers["cache-control"] == "no-store", response.status_code
        assert response.headers["referrer-policy"] == "no-referrer" and "noindex" in response.headers["x-robots-tag"]


def test_slots_per_share_and_organization(env: Env) -> None:
    """S-2: Inhaber eines Links oder ein Mandant können die gemeinsamen Plätze nicht füllen."""
    a, b = with_variant(env, env.tenant()), with_variant(env, env.tenant())
    (one, first), (_, second), (_, foreign) = _shared(env, a), _shared(env, a, "owner"), _shared(env, b)
    limiter, settings = env.app.state.limiter, env.settings
    assert settings.requests_per_share < settings.shared_requests_per_organization < settings.max_shared_requests
    with ExitStack() as held:
        for _ in range(settings.requests_per_share):
            held.enter_context(limiter.capped(("shared", UUID(one["id"])), 99))
        assert [_open(env, x).status_code for x in (first, second, foreign)] == [429, 200, 200]
        for _ in range(settings.shared_requests_per_organization):
            held.enter_context(limiter.capped(("shared", UUID(a.org)), 99))
        assert [_open(env, x).status_code for x in (second, foreign)] == [429, 200]
    assert _open(env, first).status_code == 200 and not [k for k in limiter._active if "shared" in str(k)]
