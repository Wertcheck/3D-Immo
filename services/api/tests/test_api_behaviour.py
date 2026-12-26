"""Revisionen, Autorschaft, Konflikte, Grenzen, Audit."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from apisupport import Env, Tenant, add_level, join
from immo_model.history import Revision
from immo_model.operations import AddElement


def _post(env: Env, t: Tenant, base: str, *ops: Any, role: str = "editor") -> Any:
    return env.call(t.users[role], "POST", f"/v1/buildings/{t.building}/operations",
                    json={"baseRevision": base, "operations": list(ops)})


def test_operations_create_revision_and_stale_base_is_409(env: Env) -> None:
    t = env.tenant()
    first = _post(env, t, t.revision, add_level())
    assert first.status_code == 201, first.text
    new = first.json()["revision"]
    assert [level["id"] for level in first.json()["model"]["levels"]] == ["lvl1"]
    stale = _post(env, t, t.revision, add_level("lvl2"))
    assert stale.status_code == 409 and stale.json()["currentRevision"] == new
    path = f"/v1/buildings/{t.building}"
    assert env.ok(t.users["owner"], "GET", path)["revision"] == new
    assert env.ok(t.users["owner"], "GET", f"{path}/revisions/{t.revision}")["model"]["levels"] == []
    listed = env.ok(t.users["owner"], "GET", f"{path}/revisions?limit=1")
    assert listed["items"][0]["id"] == t.revision and listed["nextCursor"] == "0"
    rest = env.ok(t.users["owner"], "GET", f"{path}/revisions?limit=1&cursor=0")
    assert rest["items"][0]["id"] == new and rest["nextCursor"] is None


@pytest.mark.parametrize("names", [("author", "userId", "baseRevision"), ("author", "user_id", "base_revision")])
def test_author_and_user_come_from_identity(env: Env, names: tuple[str, str, str]) -> None:
    t = env.tenant()
    spoofed = add_level() | dict(zip(names, ("pipeline", t.ids["owner"], "rev_fake"), strict=True))
    spoofed["at"] = "2000-01-01T00:00:00Z"
    response = _post(env, t, t.revision, spoofed)
    assert response.status_code == 201, response.text
    row = env.db.fetch("SELECT document, created_by::text FROM immo.revisions "
                       "WHERE building_id = $1 AND seq = 1", t.building)[0]
    assert row["created_by"] == t.ids["editor"]
    stored = Revision.model_validate_json(row["document"])
    (op,) = stored.operations
    assert isinstance(op, AddElement)
    assert (op.author, op.user_id, op.base_revision) == ("user", t.ids["editor"], t.revision)
    assert not op.at.startswith("2000")
    existence = stored.snapshot.levels[0].existence
    assert existence.verification == "user_confirmed" and not existence.provenance.created_at.startswith("2000")


def test_rejected_operations_are_atomic(env: Env) -> None:
    t = env.tenant()
    for bad in ({"op": "Nope"}, {"op": "DeleteElement", "elementId": "fehlt"}, {"op": "AddElement"},
                add_level() | {"unknown": 1}):
        response = _post(env, t, t.revision, add_level(), bad)
        assert response.status_code == 422, (bad, response.text)
    assert env.ok(t.users["owner"], "GET", f"/v1/buildings/{t.building}")["revision"] == t.revision


def test_concurrent_writes_exactly_one_wins(env: Env) -> None:
    t = env.tenant()
    writers = [join(env, t, f"schreiber-{t.org}-{i}") for i in range(8)]  # je Nutzer läuft nur eine Berechnung
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda w: env.call(
            w, "POST", f"/v1/buildings/{t.building}/operations",
            json={"baseRevision": t.revision, "operations": [add_level()]}).status_code, writers))
    assert sorted(codes) == [201] + [409] * 7


def test_last_owner_and_unknown_member(env: Env) -> None:
    t = env.tenant()
    base = f"/v1/organizations/{t.org}/members"
    owner = t.users["owner"]
    assert env.call(owner, "DELETE", f"{base}/{t.ids['owner']}").status_code == 409
    assert env.call(owner, "PUT", f"{base}/{t.ids['owner']}", json={"role": "viewer"}).status_code == 409
    unknown = "00000000-0000-0000-0000-000000000001"
    assert env.call(owner, "PUT", f"{base}/{unknown}", json={"role": "viewer"}).status_code == 404
    env.ok(owner, "PUT", f"{base}/{t.ids['editor']}", json={"role": "owner"})
    env.ok(owner, "DELETE", f"{base}/{t.ids['owner']}")
    actions = [r["action"] for r in env.db.fetch(
        "SELECT action FROM immo.audit_log WHERE tenant_id = $1 ORDER BY id", t.org)]
    assert actions == ["organization.created", "member.set", "member.set", "member.set", "member.removed"]


def test_pagination(env: Env) -> None:
    t = env.tenant()
    path = f"/v1/organizations/{t.org}/members?limit=2"
    first = env.ok(t.users["owner"], "GET", path)
    second = env.ok(t.users["owner"], "GET", f"{path}&cursor={first['nextCursor']}")
    assert len(first["items"]) == 2 and len(second["items"]) == 1 and second["nextCursor"] is None


def test_problem_format_and_limits(env: Env) -> None:
    t = env.tenant()
    owner = t.users["owner"]
    for response, status in (
        (env.call(owner, "POST", "/v1/organizations", json={"name": "a\u0000b"}), 422),
        (env.call(owner, "POST", "/v1/organizations", json={"name": "x", "tenantId": t.org}), 422),
        (env.call(owner, "GET", "/v1/projects/kein-uuid"), 422),
        (env.call(owner, "GET", "/v1/unbekannt"), 404),
        (env.call(owner, "DELETE", "/v1/me"), 405),
        (env.call(owner, "POST", "/v1/organizations", content=b"x" * 1_000_001), 413),
        (env.call(owner, "POST", "/v1/organizations", content=b"{",
                  ), 422),
    ):
        assert response.status_code == status, response.text
        assert response.headers["content-type"] == "application/problem+json"
        assert response.json()["status"] == status


def test_surrogate_in_model_string_is_no_500(env: Env) -> None:
    t = env.tenant()
    body = ('{"baseRevision":"%s","operations":[{"op":"DeleteElement","elementId":"\\ud800"}]}' % t.revision)
    response = env.client.post(f"/v1/buildings/{t.building}/operations", content=body.encode(),
                               headers=env.auth(t.users["owner"]) | {"Content-Type": "application/json"})
    assert 400 <= response.status_code < 500, response.text
