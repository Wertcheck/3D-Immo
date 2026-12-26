"""Cross-Tenant und Rechtematrix für jede Route. Die Erwartung steht hier, nicht im Anwendungscode."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

import pytest
from apisupport import Env, Tenant, add_level, announce, picture, ready_asset, share_body, with_analysis, with_hint, with_room
from apisupport import plan_png, with_variant
from fastapi.routing import APIRoute

ALL = ("owner", "editor", "viewer")
WRITERS = ("owner", "editor")


@dataclass(frozen=True)
class Case:
    allowed: tuple[str, ...]
    url: Callable[[Tenant], str]
    body: Callable[[Tenant], Any] | None = None
    prepare: Callable[[Env, Tenant], Tenant] = lambda env, tenant: tenant


def _with_asset(env: Env, t: Tenant) -> Tenant:
    return replace(t, extra=ready_asset(env, t)["id"])


def _with_plan(env: Env, t: Tenant) -> Tenant:
    return replace(t, extra=ready_asset(env, t, plan_png())["id"])


def _with_listed_analysis(env: Env, t: Tenant) -> Tenant:
    t = with_analysis(env, t)
    return replace(t, extra=env.ok(t.users["owner"], "GET", f"/v1/analyses/{t.extra}")["assetId"])


def _with_change(env: Env, t: Tenant) -> Tenant:
    changed = env.ok(t.users["owner"], "POST", f"/v1/buildings/{t.building}/operations",
                     json={"baseRevision": t.revision, "operations": [add_level("geheim")]})
    return replace(t, revision=changed["revision"], extra=t.revision)


def _with_share(env: Env, t: Tenant) -> Tenant:
    t = with_room(env, t)
    created = env.ok(t.users["owner"], "POST", f"/v1/projects/{t.project}/shares", json=share_body(t))
    return replace(t, extra=created["share"]["id"])


def _with_changed_variant(env: Env, t: Tenant) -> Tenant:
    t = with_variant(env, t)
    env.ok(t.users["owner"], "POST", f"/v1/variants/{t.extra}/operations",
           json={"baseRevision": 0, "operations": [{"type": "SetBudget", "budget": {"limit": 500}}]})
    return t


OWNER = ("owner",)
VARIANT = "/v1/variants/{variant_id}"
PLAN = "/v1/buildings/{building_id}/levels/{level_id}/plan"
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
    ("POST", "/v1/buildings/{building_id}/undo"): Case(
        WRITERS, lambda t: f"/v1/buildings/{t.building}/undo", lambda t: {"baseRevision": t.revision}, _with_change),
    ("POST", "/v1/buildings/{building_id}/restore"): Case(
        WRITERS, lambda t: f"/v1/buildings/{t.building}/restore",
        lambda t: {"baseRevision": t.revision, "revisionId": t.extra}, _with_change),
    ("GET", "/v1/buildings/{building_id}/conflicts"): Case(
        WRITERS, lambda t: f"/v1/buildings/{t.building}/conflicts"),
    ("GET", "/v1/buildings/{building_id}/hints"): Case(
        WRITERS, lambda t: f"/v1/buildings/{t.building}/hints", prepare=with_hint),
    ("DELETE", "/v1/buildings/{building_id}/hints/{hint_id}"): Case(
        WRITERS, lambda t: f"/v1/buildings/{t.building}/hints/{t.extra}", prepare=with_hint),
    ("DELETE", "/v1/buildings/{building_id}"): Case(OWNER, lambda t: f"/v1/buildings/{t.building}"),
    ("DELETE", "/v1/projects/{project_id}"): Case(OWNER, lambda t: f"/v1/projects/{t.project}"),
    ("DELETE", ORG): Case(OWNER, lambda t: f"/v1/organizations/{t.org}"),
    ("GET", ORG + "/export"): Case(OWNER, lambda t: f"/v1/organizations/{t.org}/export"),
    ("POST", "/v1/projects/{project_id}/assets"): Case(
        WRITERS, lambda t: f"/v1/projects/{t.project}/assets",
        lambda t: {"kind": "photo", "contentType": "image/png", "size": 1, "sha256": "0" * 64, "name": "x"}),
    ("GET", "/v1/projects/{project_id}/assets"): Case(
        WRITERS, lambda t: f"/v1/projects/{t.project}/assets", prepare=_with_asset),
    ("GET", "/v1/assets/{asset_id}"): Case(WRITERS, lambda t: f"/v1/assets/{t.extra}", prepare=_with_asset),
    ("POST", "/v1/assets/{asset_id}/complete"): Case(
        WRITERS, lambda t: f"/v1/assets/{t.extra}/complete", prepare=_with_asset),
    ("GET", "/v1/assets/{asset_id}/preview"): Case(
        WRITERS, lambda t: f"/v1/assets/{t.extra}/preview", prepare=_with_asset),
    ("GET", "/v1/assets/{asset_id}/original"): Case(
        OWNER, lambda t: f"/v1/assets/{t.extra}/original", prepare=_with_asset),
    ("DELETE", "/v1/assets/{asset_id}"): Case(OWNER, lambda t: f"/v1/assets/{t.extra}", prepare=_with_asset),
    ("POST", "/v1/buildings/{building_id}/variants"): Case(
        WRITERS, lambda t: f"/v1/buildings/{t.building}/variants", lambda t: {"name": "x"}),
    ("GET", "/v1/buildings/{building_id}/variants"): Case(
        WRITERS, lambda t: f"/v1/buildings/{t.building}/variants", prepare=with_variant),
    ("GET", VARIANT): Case(WRITERS, lambda t: f"/v1/variants/{t.extra}", prepare=with_variant),
    ("GET", VARIANT + "/check"): Case(WRITERS, lambda t: f"/v1/variants/{t.extra}/check", prepare=with_variant),
    ("DELETE", VARIANT): Case(WRITERS, lambda t: f"/v1/variants/{t.extra}", prepare=with_variant),
    ("POST", VARIANT + "/duplicate"): Case(
        WRITERS, lambda t: f"/v1/variants/{t.extra}/duplicate", lambda t: {"name": "x"}, with_variant),
    ("POST", VARIANT + "/operations"): Case(
        WRITERS, lambda t: f"/v1/variants/{t.extra}/operations",
        lambda t: {"baseRevision": 0, "operations": [{"type": "SetBudget", "budget": {"limit": 500}}]}, with_variant),
    ("PATCH", VARIANT): Case(WRITERS, lambda t: f"/v1/variants/{t.extra}", lambda t: {"name": "neu"}, with_variant),
    ("GET", VARIANT + "/revisions"): Case(
        WRITERS, lambda t: f"/v1/variants/{t.extra}/revisions", prepare=with_variant),
    ("POST", VARIANT + "/undo"): Case(
        WRITERS, lambda t: f"/v1/variants/{t.extra}/undo", lambda t: {"baseRevision": 1}, _with_changed_variant),
    ("POST", VARIANT + "/restore"): Case(
        WRITERS, lambda t: f"/v1/variants/{t.extra}/restore", lambda t: {"baseRevision": 1, "revision": 0},
        _with_changed_variant),
    ("POST", VARIANT + "/suggest"): Case(
        WRITERS, lambda t: f"/v1/variants/{t.extra}/suggest", lambda t: {"spaceId": "s1"}, with_variant),
    ("GET", PLAN + ".svg"): Case(
        WRITERS, lambda t: f"/v1/buildings/{t.building}/levels/lvl1/plan.svg", prepare=with_room),
    ("GET", PLAN + ".pdf"): Case(
        WRITERS, lambda t: f"/v1/buildings/{t.building}/levels/lvl1/plan.pdf", prepare=with_room),
    ("GET", "/v1/buildings/{building_id}/model.glb"): Case(
        WRITERS, lambda t: f"/v1/buildings/{t.building}/model.glb?variant={t.extra}", prepare=with_variant),
    ("POST", "/v1/projects/{project_id}/shares"): Case(
        WRITERS, lambda t: f"/v1/projects/{t.project}/shares", share_body, with_room),
    ("POST", "/v1/assets/{asset_id}/analyses"): Case(
        WRITERS, lambda t: f"/v1/assets/{t.extra}/analyses", prepare=_with_plan),
    ("GET", "/v1/assets/{asset_id}/analyses"): Case(
        WRITERS, lambda t: f"/v1/assets/{t.extra}/analyses", prepare=_with_listed_analysis),
    ("GET", "/v1/analyses/{analysis_id}"): Case(
        WRITERS, lambda t: f"/v1/analyses/{t.extra}", prepare=with_analysis),
    ("DELETE", "/v1/analyses/{analysis_id}"): Case(
        WRITERS, lambda t: f"/v1/analyses/{t.extra}", prepare=with_analysis),
    ("POST", "/v1/analyses/{analysis_id}/apply"): Case(
        WRITERS, lambda t: f"/v1/analyses/{t.extra}/apply",
        lambda t: {"buildingId": t.building, "baseRevision": t.revision}, with_analysis),
    ("GET", "/v1/projects/{project_id}/shares"): Case(
        WRITERS, lambda t: f"/v1/projects/{t.project}/shares", prepare=_with_share),
    ("DELETE", "/v1/shares/{share_id}"): Case(WRITERS, lambda t: f"/v1/shares/{t.extra}", prepare=_with_share),
}
#: Zugang nur mit Freigabe-Token; Negativtests in test_api_shares.py
SHARED = {("GET", "/v1/shared"), ("GET", "/v1/shared/objects/{object_id}")}
#: Statt eines Tokens gilt die Signatur; Negativtests in test_api_assets.py
SIGNED = {("PUT", "/v1/uploads/{tenant_id}/{name}")}
OPEN = {("GET", "/healthz")}
#: Routen ohne fremde Objekt-ID; eigene Cross-Tenant-Tests unten
UNSCOPED = {("GET", "/v1/me"), ("GET", "/v1/catalog"), ("GET", "/v1/features"), ("POST", "/v1/organizations")}
EVERY = sorted(CASES) + sorted(UNSCOPED)
ALL_ROUTES = set(CASES) | UNSCOPED | SIGNED | SHARED | OPEN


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
        "SELECT name FROM immo.organizations WHERE tenant_id = $1",
        "SELECT id::text, status FROM immo.assets WHERE tenant_id = $1 ORDER BY 1",
        "SELECT id::text, name, revision, document FROM immo.variants WHERE tenant_id = $1 ORDER BY 1",
        "SELECT variant_id::text, revision FROM immo.variant_revisions WHERE tenant_id = $1 ORDER BY 1, 2",
        "SELECT target_id::text FROM immo.idempotency_keys WHERE tenant_id = $1 ORDER BY 1",
        "SELECT id::text, candidates FROM immo.hints WHERE tenant_id = $1 ORDER BY 1",
        "SELECT id::text, name, expires_at FROM immo.shares WHERE tenant_id = $1 ORDER BY 1",
        "SELECT id::text, object_key FROM immo.share_items WHERE tenant_id = $1 ORDER BY 1",
        "SELECT id::text, status, attempts FROM immo.analyses WHERE tenant_id = $1 ORDER BY 1",
        "SELECT at, action FROM immo.audit_log WHERE tenant_id = $1 ORDER BY id",
    )
    return [[tuple(r) for r in env.db.fetch(q, tenant.org)] for q in queries]


def _send(env: Env, subject: str | None, key: tuple[str, str], tenant: Tenant) -> Any:
    case = CASES[key]
    return env.client.request(key[0], case.url(tenant), headers=env.auth(subject) if subject else {},
                              json=case.body(tenant) if case.body else None)


def test_every_route_has_isolation_and_role_tests(env: Env) -> None:
    assert _routes(env.app.routes) == ALL_ROUTES
    documented = {(m.upper(), p) for p, item in env.app.openapi()["paths"].items() for m in item}
    assert documented == ALL_ROUTES


@pytest.mark.parametrize("role", ALL)
@pytest.mark.parametrize("key", sorted(CASES), ids=" ".join)
def test_foreign_tenant_gets_404_and_changes_nothing(env: Env, key: tuple[str, str], role: str) -> None:
    victim, attacker = CASES[key].prepare(env, env.tenant()), env.tenant()
    before = _snapshot(env, victim)
    response = _send(env, attacker.users[role], key, victim)
    assert response.status_code == 404, response.text
    assert response.headers["content-type"] == "application/problem+json"
    assert "Geheim" not in response.text
    assert _snapshot(env, victim) == before


@pytest.mark.parametrize("key", sorted(CASES), ids=" ".join)
def test_matrix(env: Env, key: tuple[str, str]) -> None:
    for role in ALL:
        tenant = CASES[key].prepare(env, env.tenant())
        before = _snapshot(env, tenant)
        response = _send(env, tenant.users[role], key, tenant)
        if role in CASES[key].allowed:
            assert response.status_code in (200, 201, 202, 204), (role, response.text)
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


def test_healthz_reveals_nothing(env: Env) -> None:
    response = env.client.get("/healthz")
    assert response.status_code == 200 and response.json() == {"status": "ok"}


def test_foreign_target_revision_and_asset_stay_hidden(env: Env) -> None:
    own, other = env.tenant(), _with_change(env, env.tenant())
    response = env.call(own.users["owner"], "POST", f"/v1/buildings/{own.building}/restore",
                        json={"baseRevision": own.revision, "revisionId": other.revision})
    assert response.status_code == 404
    assert announce(env, own.users["owner"], other.project, picture()).status_code == 404
    own, other = with_variant(env, env.tenant()), with_variant(env, env.tenant())
    owner = own.users["owner"]
    assert env.call(owner, "GET", f"/v1/buildings/{own.building}/model.glb?variant={other.extra}").status_code == 404
    for item in ({"kind": "plan_svg", "buildingId": other.building, "levelId": "lvl1"},
                 {"kind": "model_glb", "buildingId": own.building, "variantId": other.extra}):
        assert env.call(owner, "POST", f"/v1/projects/{own.project}/shares",
                        json=share_body(own, item)).status_code == 404
    # eigenes Gebäude, aber ein anderes Projekt
    project = env.ok(owner, "POST", f"/v1/organizations/{own.org}/projects", json={"name": "zweites"})["id"]
    assert env.call(owner, "POST", f"/v1/projects/{project}/shares", json=share_body(own)).status_code == 404
