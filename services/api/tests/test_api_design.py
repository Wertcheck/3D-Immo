"""Varianten, Katalog, Vorschläge, Exporte."""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import Any

import pytest
from apisupport import Env, Tenant, add_level, with_room, with_variant
from immo_api import designing


def _ops(env: Env, t: Tenant, base: int, *operations: Any, **more: Any) -> Any:
    return env.call(t.users["editor"], "POST", f"/v1/variants/{t.extra}/operations",
                    json={"baseRevision": base, "operations": list(operations)} | more)


SOFA = {"type": "AddFurniture", "id": "f1", "spaceId": "s1", "itemId": "sofa-m", "anchor": {"at": "wall", "wallId": "w2"}}
FLOOR = {"type": "SetSurface", "spaceId": "s1", "target": {"surface": "floor"}, "materialId": "oak"}
WALL = {"type": "SetSurface", "spaceId": "s1", "target": {"surface": "wall", "wallId": "w0", "side": "left"},
        "materialId": "navy"}


def glb_json(data: bytes) -> dict[str, Any]:
    assert data[:4] == b"glTF" and int.from_bytes(data[8:12], "little") == len(data)
    size = int.from_bytes(data[12:16], "little")
    rest = data[20 + size:]
    assert len(rest) == 8 + int.from_bytes(rest[:4], "little") and rest[4:8] == b"BIN\0"
    document: dict[str, Any] = json.loads(data[20:20 + size])
    return document


def test_catalog(env: Env) -> None:
    body = env.ok("jemand", "GET", "/v1/catalog")
    assert "sofa-m" in {i["id"] for i in body["items"]} and body["examplePrices"] is True
    assert all(entry["license"] for kind in ("items", "lights", "materials") for entry in body[kind])


def test_variant_lifecycle(env: Env) -> None:
    t = with_variant(env, env.tenant())
    editor, path = t.users["editor"], f"/v1/variants/{t.extra}"
    view = env.ok(editor, "GET", path)
    assert set(view) == {"variant", "resolved", "report"} and view["report"]["valid"]
    assert view["variant"]["buildingRevisionId"] == t.revision and view["variant"]["revision"] == 0
    changed = _ops(env, t, 0, SOFA, FLOOR)
    assert changed.status_code == 200, changed.text
    assert changed.json()["variant"]["revision"] == 1 and len(changed.json()["resolved"]["objects"]) == 1
    assert env.ok(editor, "GET", path) == changed.json()
    assert env.ok(editor, "GET", f"{path}/check") == changed.json()["report"]
    stale = _ops(env, t, 0, FLOOR)
    assert stale.status_code == 409 and stale.json()["currentRevision"] == 1
    copy = env.ok(editor, "POST", f"{path}/duplicate", json={"name": "Kopie"})
    assert copy["name"] == "Kopie" and copy["revision"] == 0 and copy["rooms"] == changed.json()["variant"]["rooms"]
    listed = env.ok(editor, "GET", f"/v1/buildings/{t.building}/variants")["items"]
    assert {(v["id"], v["name"], v["revision"]) for v in listed} == {
        (t.extra, "Geheim-Variante", 1), (copy["id"], "Kopie", 0)}
    env.ok(editor, "DELETE", path)
    assert env.call(editor, "GET", path).status_code == 404
    assert env.ok(editor, "GET", f"/v1/variants/{copy['id']}")["resolved"]["objects"]


@pytest.mark.parametrize("operation,code", [
    ({"type": "AddFurniture", "id": "f1", "spaceId": "s1", "itemId": "sofa-m", "pose": {"x": 0, "y": 0}},
     "rule_violation"),
    (SOFA | {"itemId": "fehlt"}, "unknown_item"), (SOFA | {"spaceId": "fehlt"}, "unknown_space"),
    ({"type": "Nope"}, None), (SOFA | {"unbekannt": 1}, None), (SOFA | {"id": "\ud800"}, None)])
def test_rejected_operations_change_nothing(env: Env, operation: Any, code: str | None) -> None:
    t = with_variant(env, env.tenant())
    body = json.dumps({"baseRevision": 0, "operations": [FLOOR, operation]}).encode()
    response = env.client.post(f"/v1/variants/{t.extra}/operations", content=body,
                               headers=env.auth(t.users["editor"]) | {"Content-Type": "application/json"})
    assert response.status_code == 422 and response.json().get("code") == code, response.text
    assert env.ok(t.users["editor"], "GET", f"/v1/variants/{t.extra}")["variant"]["revision"] == 0


def test_author_is_set_by_server(env: Env) -> None:
    t = with_variant(env, env.tenant())
    lock = {"type": "LockFurniture", "id": "f1", "locked": True}
    assert _ops(env, t, 0, SOFA | {"author": "assistant"}, lock | {"author": "assistant"}).status_code == 200
    remove = {"type": "RemoveFurniture", "id": "f1", "author": "user"}
    refused = _ops(env, t, 1, remove, assistantProposal=True)
    assert refused.status_code == 422 and refused.json()["code"] == "locked"
    forbidden = _ops(env, t, 1, lock | {"author": "user"}, assistantProposal=True)
    assert forbidden.status_code == 422 and forbidden.json()["code"] == "forbidden"
    assert _ops(env, t, 1, remove).status_code == 200


def test_suggestion_changes_nothing_until_accepted(env: Env) -> None:
    t = with_variant(env, env.tenant())
    editor, path = t.users["editor"], f"/v1/variants/{t.extra}"
    before = env.ok(editor, "GET", path)
    proposal = env.ok(editor, "POST", f"{path}/suggest",
                      json={"spaceId": "s1", "wishes": {"text": "helles Wohnzimmer", "budget": 5000}})
    assert proposal["operations"] and proposal["baseRevision"] == 0
    assert env.ok(editor, "GET", path) == before
    accepted = _ops(env, t, 0, *proposal["operations"], assistantProposal=True)
    assert accepted.status_code == 200 and accepted.json()["report"]["valid"], accepted.text
    for wishes in ({"text": "x" * 3000}, {"fremd": 1}, {"style": "nein"}):
        assert env.call(editor, "POST", f"{path}/suggest",
                        json={"spaceId": "s1", "wishes": wishes}).status_code == 422


def test_changed_building_needs_rebase(env: Env) -> None:
    t = with_variant(env, env.tenant())
    editor = t.users["editor"]
    new = env.ok(editor, "POST", f"/v1/buildings/{t.building}/operations", json={
        "baseRevision": t.revision, "operations": [
            {"op": "SetAttribute", "elementId": "s1", "field": "name", "value": "Neu"}]})["revision"]
    assert env.ok(editor, "GET", f"/v1/variants/{t.extra}")["report"]["stale"] is True
    assert _ops(env, t, 0, FLOOR).json()["code"] == "stale_building"
    export = f"/v1/buildings/{t.building}/model.glb?variant={t.extra}"
    assert env.call(editor, "GET", export).status_code == 409
    rebased = _ops(env, t, 0, {"type": "RebaseVariant", "buildingRevisionId": "rev_gelogen"}, FLOOR)
    assert rebased.status_code == 200, rebased.text
    assert rebased.json()["variant"]["buildingRevisionId"] == new and not rebased.json()["report"]["stale"]
    assert env.call(editor, "GET", export).status_code == 200


def test_concurrent_design_changes_exactly_one_wins(env: Env) -> None:
    t = with_variant(env, env.tenant())
    users = (t.users["owner"], t.users["editor"])
    with ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(lambda u: env.call(u, "POST", f"/v1/variants/{t.extra}/operations", json={
            "baseRevision": 0, "operations": [FLOOR]}).status_code, users))
    assert sorted(codes) == [200, 409]


def test_parallel_reads_of_one_user_wait_instead_of_failing(env: Env) -> None:
    t = with_variant(env, env.tenant())
    with ThreadPoolExecutor(4) as pool:
        codes = list(pool.map(lambda _: env.call(
            t.users["editor"], "GET", f"/v1/variants/{t.extra}").status_code, range(4)))
    assert codes == [200] * 4


def test_exports_carry_state_but_no_internals(env: Env) -> None:
    t = with_variant(env, env.tenant())
    editor = t.users["editor"]
    assert _ops(env, t, 0, SOFA, FLOOR, WALL).status_code == 200
    base = f"/v1/buildings/{t.building}"
    svg = env.call(editor, "GET", f"{base}/levels/lvl1/plan.svg")
    pdf = env.call(editor, "GET", f"{base}/levels/lvl1/plan.pdf")
    empty = env.call(editor, "GET", f"{base}/model.glb")
    glb = env.call(editor, "GET", f"{base}/model.glb?variant={t.extra}")
    for response, kind in ((svg, "image/svg+xml"), (pdf, "application/pdf"), (glb, "model/gltf-binary")):
        assert response.status_code == 200, response.text
        assert response.headers["content-type"].split(";")[0] == kind
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["content-disposition"].startswith("attachment")
    assert t.revision[:40] in svg.text and "kein Aufmass" in svg.text and "Massstab" in svg.text
    assert pdf.content.startswith(b"%PDF-") and t.revision[:40].encode() in pdf.content
    document = glb_json(glb.content)
    assert document["asset"]["extras"] == {"revision": t.revision, "scale": "calibrated", "notice": designing.NOTICE}
    assert "objects" in {n["name"] for n in document["nodes"]}
    assert "objects" not in {n["name"] for n in glb_json(empty.content)["nodes"]}

    def colors(data: bytes) -> set[tuple[float, ...]]:
        return {tuple(m["pbrMetallicRoughness"]["baseColorFactor"]) for m in glb_json(data)["materials"]}

    assert len(colors(glb.content) - colors(empty.content)) >= 3  # Boden, Wand, Sofa
    for data in (svg.content, pdf.content, glb.content):
        assert not re.search(rb"\b(lvl1|w0|n1|s1|o1|f1|provenance|manual|sourceId)\b", data)
        assert t.ids["editor"].encode() not in data
    actions = [r["action"] for r in env.db.fetch(
        "SELECT action FROM immo.audit_log WHERE target_id = $1 ORDER BY id", t.building)]
    assert actions == ["plan_svg.exported", "plan_pdf.exported", "model_glb.exported", "model_glb.exported"]


def test_uncalibrated_level(env: Env) -> None:
    t = env.tenant()
    level = add_level()
    level["element"]["scaleStatus"]["value"] = "uncalibrated"
    env.ok(t.users["editor"], "POST", f"/v1/buildings/{t.building}/operations",
           json={"baseRevision": t.revision, "operations": [level]})
    base = f"/v1/buildings/{t.building}"
    blocked = env.call(t.users["editor"], "GET", f"{base}/model.glb")
    assert blocked.status_code == 422 and blocked.json()["code"] == "not_calibrated"
    assert env.call(t.users["editor"], "GET", f"{base}/levels/lvl1/plan.svg").status_code == 200
    assert env.call(t.users["editor"], "GET", f"{base}/levels/fehlt/plan.svg").status_code == 404


def test_variant_limits(env: Env) -> None:
    from test_api_limits import limited

    t = with_room(env, env.tenant())
    path, owner = f"/v1/buildings/{t.building}/variants", t.users["owner"]
    with limited(env, max_variants_per_building=1, max_variant_bytes=400) as small:
        first = small.ok(owner, "POST", path, json={"name": "a"})
        assert small.call(owner, "POST", path, json={"name": "b"}).status_code == 403
        assert _ops(small, replace(t, extra=first["id"]), 0, SOFA, FLOOR).status_code == 422
    used = env.db.fetch("SELECT sum(bytes) FROM immo.buildings WHERE tenant_id = $1", t.org)[0][0]
    with limited(env, max_bytes_per_organization=int(used) + 10) as small:
        assert small.call(owner, "POST", path, json={"name": "b"}).json()["detail"] == "Speicherkontingent erreicht"
