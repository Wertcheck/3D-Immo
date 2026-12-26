"""Idempotency-Key beim Anlegen."""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import uuid4

import pytest
from apisupport import Env, Tenant, picture, send, share_body, with_room
from test_api_limits import limited

KINDS = {"projects": "/v1/organizations/{t.org}/projects", "buildings": "/v1/projects/{t.project}/buildings",
         "assets": "/v1/projects/{t.project}/assets", "variants": "/v1/buildings/{t.building}/variants",
         "shares": "/v1/projects/{t.project}/shares"}


def _body(t: Tenant, kind: str, name: str = "Geheim-Name") -> dict[str, Any]:
    data = picture()
    if kind == "assets":
        return {"kind": "floorplan", "contentType": "image/png", "size": len(data), "name": name,
                "sha256": hashlib.sha256(data).hexdigest()}
    return share_body(t, name=name) if kind == "shares" else {"name": name}


def _create(env: Env, t: Tenant, kind: str, key: str, body: Any, role: str = "editor") -> Any:
    return env.client.post(KINDS[kind].format(t=t), json=body, headers=env.auth(t.users[role]) | {"Idempotency-Key": key})


def _count(env: Env, t: Tenant, kind: str) -> int:
    return int(env.db.fetch(f"SELECT count(*) FROM immo.{kind} WHERE tenant_id = $1", t.org)[0][0])


@pytest.mark.parametrize("kind", ["projects", "buildings", "assets", "variants"])
def test_repeated_request_creates_once(env: Env, kind: str) -> None:
    t = with_room(env, env.tenant())
    before, key, body = _count(env, t, kind), str(uuid4()), _body(t, kind)
    first, second = _create(env, t, kind, key, body), _create(env, t, kind, key, body)
    assert first.status_code == second.status_code == 201, second.text
    assert _count(env, t, kind) == before + 1
    if kind == "assets":
        assert first.json()["asset"] == second.json()["asset"]
        assert send(env, second.json()["uploadUrl"], picture()).status_code == 204
        env.ok(t.users["editor"], "POST", f"/v1/assets/{first.json()['asset']['id']}/complete")
        late = _create(env, t, kind, key, body).json()
        assert late["asset"]["status"] == "ready"
        assert send(env, late["uploadUrl"], picture()).status_code == 404
    else:
        assert first.json() == second.json()
    # anderer Inhalt, andere Route
    other = _create(env, t, kind, key, _body(t, kind, "anders"))
    assert other.status_code == 422 and other.json()["code"] == "idempotency_key_reused"
    elsewhere = "projects" if kind != "projects" else "buildings"
    assert _create(env, t, elsewhere, key, {"name": "Geheim-Name"}).status_code == 422
    # andere Person, anderer Schlüssel, kein Schlüssel: jeweils neu
    assert _create(env, t, kind, key, body, "owner").status_code == 201
    assert _create(env, t, kind, str(uuid4()), body).status_code == 201
    assert env.call(t.users["editor"], "POST", KINDS[kind].format(t=t), json=body).status_code == 201
    assert _count(env, t, kind) == before + 4


def test_share_token_is_never_given_or_stored_twice(env: Env) -> None:
    t = with_room(env, env.tenant())
    key, body = str(uuid4()), _body(t, "shares")
    first = _create(env, t, "shares", key, body)
    assert first.status_code == 201
    second = _create(env, t, "shares", key, body)
    assert second.status_code == 409 and second.json()["code"] == "share_already_created"
    assert second.json()["shareId"] == first.json()["share"]["id"] and "token" not in second.json()
    assert first.json()["token"] not in second.text and _count(env, t, "shares") == 1
    rows = env.db.fetch("SELECT k::text FROM immo.idempotency_keys k WHERE tenant_id = $1", t.org)
    assert len(rows) == 1
    for secret in (first.json()["token"], hashlib.sha256(first.json()["token"].encode()).hexdigest(), key, "Geheim"):
        assert secret not in rows[0][0]


@pytest.mark.parametrize("kind", ["buildings", "variants", "shares"])
def test_parallel_requests_create_once(env: Env, kind: str) -> None:
    t = with_room(env, env.tenant())
    before, key, body = _count(env, t, kind), str(uuid4()), _body(t, kind)
    with ThreadPoolExecutor(4) as pool:
        codes = [r.status_code for r in pool.map(lambda _: _create(env, t, kind, key, body), range(4))]
    assert _count(env, t, kind) == before + 1
    assert 201 in codes and set(codes) <= {201, 409, 429}, codes


def test_right_is_checked_before_the_key(env: Env) -> None:
    t = env.tenant()
    key, body = str(uuid4()), _body(t, "buildings")
    assert _create(env, t, "buildings", key, body).status_code == 201
    member = f"/v1/organizations/{t.org}/members/{t.ids['editor']}"
    env.ok(t.users["owner"], "PUT", member, json={"role": "viewer"})
    response = _create(env, t, "buildings", key, body)
    assert response.status_code == 403 and "Geheim" not in response.text
    env.ok(t.users["owner"], "DELETE", member)
    assert _create(env, t, "buildings", key, body).status_code == 404


def test_deleted_target_is_not_created_again(env: Env) -> None:
    t = env.tenant()
    key, body = str(uuid4()), _body(t, "buildings")
    created = _create(env, t, "buildings", key, body).json()["id"]
    env.ok(t.users["owner"], "DELETE", f"/v1/buildings/{created}")
    response = _create(env, t, "buildings", key, body)
    assert response.status_code == 409 and response.json()["code"] == "idempotency_target_deleted"
    assert _count(env, t, "idempotency_keys") == 1
    env.ok(t.users["owner"], "DELETE", f"/v1/organizations/{t.org}")
    assert _count(env, t, "idempotency_keys") == 0


def test_failed_request_does_not_use_up_the_key(env: Env) -> None:
    t = env.tenant()
    key, body = str(uuid4()), _body(t, "buildings")
    with limited(env, max_buildings_per_project=1) as small:
        assert _create(small, t, "buildings", key, body).status_code == 403
    assert _create(env, t, "buildings", key, body).status_code == 201


@pytest.mark.parametrize("key", ["kurz", "x" * 129, "mit leerzeichen und so", "a" * 20 + "\"'"])
def test_malformed_keys(env: Env, key: str) -> None:
    t = env.tenant()
    response = _create(env, t, "projects", key, {"name": "x"})
    assert response.status_code == 422 and json.dumps(key) not in response.text


def test_stored_keys_per_person_are_limited(env: Env) -> None:
    t = env.tenant()
    first = str(uuid4())
    with limited(env, max_idempotency_keys_per_user=3) as small:
        def create(key: str, role: str = "editor") -> Any:
            return _create(small, t, "projects", key, {"name": "x"}, role)

        created = create(first)
        # verschiedene Schlüssel zugleich rutschen nicht durch
        with ThreadPoolExecutor(4) as pool:
            codes = [r.status_code for r in pool.map(create, [str(uuid4()) for _ in range(4)])]
        assert sorted(codes) == [201, 201, 429, 429] and _count(env, t, "idempotency_keys") == 3
        projects = _count(env, t, "projects")
        refused = create(str(uuid4()))
        assert refused.status_code == 429 and refused.json()["code"] == "idempotency_key_limit"
        assert refused.headers["Retry-After"] == "3600" and _count(env, t, "projects") == projects
        assert create(first).json() == created.json()  # Wiederholungen gelten weiter
        assert create(str(uuid4()), "owner").status_code == 201
        assert small.call(t.users["editor"], "POST", f"/v1/organizations/{t.org}/projects",
                          json={"name": "x"}).status_code == 201


def test_keys_expire(env: Env) -> None:
    from test_api_lifecycle import _sweep

    t = env.tenant()
    old, new = str(uuid4()), str(uuid4())
    assert _create(env, t, "projects", old, {"name": "a"}).status_code == 201
    env.db.fetch("UPDATE immo.idempotency_keys SET created_at = now() - interval '25 hours' WHERE tenant_id = $1", t.org)
    assert _create(env, t, "projects", new, {"name": "a"}).status_code == 201
    env.db.fetch("INSERT INTO immo.idempotency_keys SELECT $1, $2, 'k' || n, 'r', $1, now() - interval '2 days' "
                 "FROM generate_series(1, 6000) n", t.org, t.ids["owner"])  # mehr als eine Teilmenge
    _sweep(env)
    assert _count(env, t, "idempotency_keys") == 1
    # ein zu kurzes Alter löscht nichts Frisches
    env.db.fetch("SELECT immo.expire_idempotency_keys(interval '0', 100)", user="immo_app")
    assert _count(env, t, "idempotency_keys") == 1
