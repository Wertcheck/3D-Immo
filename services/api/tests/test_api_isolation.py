"""Cross-Tenant und Rechtematrix für jede Route. Die Erwartung steht hier, nicht im Anwendungscode."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest
from apisupport import Env, Tenant, add_level
from fastapi.routing import APIRoute

ALL = ("owner", "editor", "viewer")
WRITERS = ("owner", "editor")


@dataclass(frozen=True)
class Case:
    allowed: tuple[str, ...]
    url: Callable[[Tenant], str]
    body: Callable[[Tenant], Any] | None = None


ORG = "/v1/organizations/{organization_id}"
CASES: dict[tuple[str, str], Case] = {
    ("GET", ORG): Case(ALL, lambda t: f"/v1/organizations/{t.org}"),
    ("GET", ORG + "/members"): Case(("owner",), lambda t: f"/v1/organizations/{t.org}/members"),
    ("PUT", ORG + "/members/{member_id}"): Case(
        ("owner",), lambda t: f"/v1/organizations/{t.org}/members/{t.ids['viewer']}", lambda t: {"role": "editor"}),
    ("DELETE", ORG + "/members/{member_id}"): Case(
        ("owner",), lambda t: f"/v1/organizations/{t.org}/members/{t.ids['viewer']}"),
    ("POST", ORG + "/projects"): Case(WRITERS, lambda t: f"/v1/organizations/{t.org}/projects",
                                      lambda t: {"name": "x"}),
    ("GET", ORG + "/projects"): Case(WRITERS, lambda t: f"/v1/organizations/{t.org}/projects"),
    ("GET", "/v1/projects/{project_id}"): Case(WRITERS, lambda t: f"/v1/projects/{t.project}"),
    ("PATCH", "/v1/projects/{project_id}"): Case(WRITERS, lambda t: f"/v1/projects/{t.project}",
                                                 lambda t: {"name": "neu"}),
    ("POST", "/v1/projects/{project_id}/buildings"): Case(
        WRITERS, lambda t: f"/v1/projects/{t.project}/buildings", lambda t: {"name": "x"}),
    ("GET", "/v1/projects/{project_id}/buildings"): Case(WRITERS, lambda t: f"/v1/projects/{t.project}/buildings"),
    ("GET", "/v1/buildings/{building_id}"): Case(WRITERS, lambda t: f"/v1/buildings/{t.building}"),
    ("GET", "/v1/buildings/{building_id}/revisions"): Case(
        WRITERS, lambda t: f"/v1/buildings/{t.building}/revisions"),
    ("GET", "/v1/buildings/{building_id}/revisions/{revision_id}"): Case(
        WRITERS, lambda t: f"/v1/buildings/{t.building}/revisions/{t.revision}"),
    ("POST", "/v1/buildings/{building_id}/operations"): Case(
        WRITERS, lambda t: f"/v1/buildings/{t.building}/operations",
        lambda t: {"baseRevision": t.revision, "operations": [add_level()]}),
}
#: Routen ohne fremde Objekt-ID; eigene Cross-Tenant-Tests unten
UNSCOPED = {("GET", "/v1/me"), ("POST", "/v1/organizations")}
EVERY = sorted(CASES) + sorted(UNSCOPED)


def _routes(routes: Any) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for route in routes:
        if isinstance(route, APIRoute):
            found |= {(method, route.path) for method in route.methods or ()}
        elif hasattr(route, "original_router"):  # eingebundener Router
            found |= _routes(route.original_router.routes)
        else:
            raise AssertionError(f"Unbekannte Routenart: {route!r}")
    return found


def _snapshot(env: Env, tenant: Tenant) -> list[list[Any]]:
    queries = (
        "SELECT user_id::text, role FROM immo.memberships WHERE tenant_id = $1 ORDER BY 1",
        "SELECT id::text, name FROM immo.projects WHERE tenant_id = $1 ORDER BY 1",
        "SELECT id::text, head_revision FROM immo.buildings WHERE tenant_id = $1 ORDER BY 1",
        "SELECT building_id::text, seq FROM immo.revisions WHERE tenant_id = $1 ORDER BY 1, 2",
    )
    return [[tuple(r) for r in env.db.fetch(q, tenant.org)] for q in queries]


def _send(env: Env, subject: str | None, key: tuple[str, str], tenant: Tenant) -> Any:
    case = CASES[key]
    return env.client.request(key[0], case.url(tenant), headers=env.auth(subject) if subject else {},
                              json=case.body(tenant) if case.body else None)


def test_every_route_has_isolation_and_role_tests(env: Env) -> None:
    assert _routes(env.app.routes) == set(CASES) | UNSCOPED
    documented = {(m.upper(), p) for p, item in env.app.openapi()["paths"].items() for m in item}
    assert documented == set(CASES) | UNSCOPED


@pytest.mark.parametrize("role", ALL)
@pytest.mark.parametrize("key", sorted(CASES), ids=" ".join)
def test_foreign_tenant_gets_404_and_changes_nothing(env: Env, key: tuple[str, str], role: str) -> None:
    victim, attacker = env.tenant(), env.tenant()
    before = _snapshot(env, victim)
    response = _send(env, attacker.users[role], key, victim)
    assert response.status_code == 404, response.text
    assert response.headers["content-type"] == "application/problem+json"
    assert "Geheim" not in response.text
    assert _snapshot(env, victim) == before


@pytest.mark.parametrize("key", sorted(CASES), ids=" ".join)
def test_matrix(env: Env, key: tuple[str, str]) -> None:
    for role in ALL:
        tenant = env.tenant()
        before = _snapshot(env, tenant)
        response = _send(env, tenant.users[role], key, tenant)
        if role in CASES[key].allowed:
            assert response.status_code in (200, 201, 204), (role, response.text)
        else:
            assert response.status_code == 403, (role, response.text)
            assert "Geheim" not in response.text and "levels" not in response.text
            assert _snapshot(env, tenant) == before


@pytest.mark.parametrize("key", EVERY, ids=" ".join)
def test_without_token_401(env: Env, key: tuple[str, str]) -> None:
    tenant = env.tenant()
    url = CASES[key].url(tenant) if key in CASES else key[1]
    response = env.client.request(key[0], url, json={"name": "x"} if key[0] == "POST" else None)
    assert response.status_code == 401, response.text
    assert response.headers["www-authenticate"] == "Bearer"


MIXED = {
    "/v1/projects/{project}": lambda own, other: f"/v1/projects/{other.project}",
    "/v1/revision": lambda own, other: f"/v1/buildings/{own.building}/revisions/{other.revision}",
    "/v1/building": lambda own, other: f"/v1/buildings/{other.building}",
}


@pytest.mark.parametrize("name", MIXED)
def test_foreign_child_id_under_own_parent(env: Env, name: str) -> None:
    own, other = env.tenant(), env.tenant()
    assert env.call(own.users["owner"], "GET", MIXED[name](own, other)).status_code == 404


def test_me_and_create_stay_within_own_tenant(env: Env) -> None:
    a, b = env.tenant(), env.tenant()
    before = _snapshot(env, a)
    created = env.ok(b.users["owner"], "POST", "/v1/organizations", json={"name": "neu"})
    mine = env.ok(b.users["owner"], "GET", "/v1/me")["organizations"]
    assert {o["id"] for o in mine} == {b.org, created["id"]}
    assert _snapshot(env, a) == before


def test_removed_member_loses_access(env: Env) -> None:
    t = env.tenant()
    env.ok(t.users["owner"], "DELETE", f"/v1/organizations/{t.org}/members/{t.ids['editor']}")
    assert env.call(t.users["editor"], "GET", f"/v1/buildings/{t.building}").status_code == 404
