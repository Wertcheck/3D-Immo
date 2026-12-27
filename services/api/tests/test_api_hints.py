"""Dauerhafte Hinweise auf früher Gelöschtes (P2-004)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from apisupport import Env, Tenant, with_analysis, with_hint, with_room
from test_api_analyses import _apply, _calibrate, _ops, deleted_area
from test_api_limits import limited


def _hints(env: Env, t: Tenant, role: str = "owner", query: str = "") -> Any:
    return env.ok(t.users[role], "GET", f"/v1/buildings/{t.building}/hints{query}")


def _undo(env: Env, t: Tenant, base: str) -> str:
    changed = env.ok(t.users["owner"], "POST", f"/v1/buildings/{t.building}/undo", json={"baseRevision": base})
    return str(changed["revision"])


def _insert(env: Env, t: Tenant, deletion: str, candidates: list[str], level: str = "lvl1", stamp: str = "") -> str:
    return str(env.db.fetch(
        "INSERT INTO immo.hints (tenant_id, building_id, level_id, scale_stamp, deletion_id, element_type, "
        "deleted_level_id, candidates) VALUES ($1, $2, $3, $4, $5, 'opening', 'lvl1', $6) RETURNING id",
        t.org, t.building, level, stamp, deletion, candidates)[0][0])


def test_applying_leaves_hints_for_everyone(env: Env) -> None:
    """Auch ohne die Antwort der Übernahme sichtbar; Undo, Wiederholen, Kalibrieren und Erledigen stimmen."""
    t = with_analysis(env, env.tenant())
    base = deleted_area(env, t)
    assert _hints(env, t) == {"items": [], "nextCursor": None}
    done = _apply(env, t, base).json()
    (named,) = done["uncheckedDeletions"]
    assert set(named) == {"deletionId", "elementType", "levelId", "candidates"}
    (hint,) = _hints(env, t)["items"]
    assert _hints(env, t, "editor")["items"] == [hint]
    assert hint == {"id": hint["id"], "createdAt": hint["createdAt"], "levelId": done["levelId"],
                    "deletionId": named["deletionId"], "elementType": "fixed_element",
                    "deletedLevelId": named["levelId"], "candidates": named["candidates"]}

    gone = _undo(env, t, done["building"]["revision"])
    assert _hints(env, t)["items"] == []
    back = _undo(env, t, gone)
    assert _hints(env, t)["items"] == [hint]

    # Kalibrieren löst die Hinweise der Etage ab, dessen Undo macht sie wieder gültig
    building = env.ok(t.users["owner"], "GET", f"/v1/buildings/{t.building}")
    scaled = _calibrate(env, t, building, done["levelId"], "m2").json()
    after = _hints(env, t)["items"]
    assert hint["id"] not in [h["id"] for h in after]
    assert {h["deletionId"]: h["candidates"] for h in after} == {
        d["deletionId"]: d["candidates"] for d in scaled["uncheckedDeletions"]}
    base = _undo(env, t, scaled["revision"])
    assert back != base and _hints(env, t)["items"] == [hint]

    path = f"/v1/buildings/{t.building}/hints/{hint['id']}"
    assert env.call(t.users["editor"], "DELETE", path).status_code == 204
    assert _hints(env, t)["items"] == [] and env.call(t.users["editor"], "DELETE", path).status_code == 404
    actions = env.db.fetch("SELECT action, actor_id::text FROM immo.audit_log WHERE target_id = $1", hint["id"])
    assert [tuple(r) for r in actions] == [("hint.settled", t.ids["editor"])]
    assert env.ok(t.users["owner"], "GET", f"/v1/buildings/{t.building}")["revision"] == base


def test_calibrating_stores_what_stays_open(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """Gespeichert wird genau, was die Antwort nennt, je Massstabsstand nur einmal."""
    t = with_analysis(env, env.tenant())
    applied = _apply(env, t, deleted_area(env, t))
    assert applied.status_code == 201, applied.text
    done = applied.json()
    (open_,) = done["uncheckedDeletions"]
    limiter = env.app.state.limiter
    original = limiter.calibrate

    async def calibrate(*args: Any) -> Any:
        result = await original(*args)
        result["hints"]["items"] = result["uncheckedDeletions"] = [open_ | {"candidates": []}]
        await asyncio.to_thread(_insert, env, t, "alt", [], result["hints"]["levelId"], result["hints"]["scaleStamp"])
        return result

    monkeypatch.setattr(limiter, "calibrate", calibrate)
    assert _calibrate(env, t, done["building"], done["levelId"], "m2").json()["uncheckedDeletions"] == [
        open_ | {"candidates": []}]
    assert [(h["levelId"], h["deletionId"], h["candidates"]) for h in _hints(env, t)["items"]] == [
        (done["levelId"], open_["deletionId"], [])]


def test_only_what_still_applies_is_listed(env: Env) -> None:
    t = with_room(env, env.tenant())
    removed = _ops(env, t, t.revision, {"op": "DeleteElement", "elementId": "o1"}).json()
    (deletion,) = [d["id"] for d in removed["model"]["deletions"]]
    shown = _insert(env, t, deletion, ["w9", "w1", "s1"])
    for args in ((deletion, ["w9"], "lvl2"), (deletion, [], "lvl1", "anderer"), ("fehlt", []), ("fehlt2", ["w1"])):
        _insert(env, t, *args)
    (hint,) = _hints(env, t)["items"]
    assert hint["id"] == shown and hint["candidates"] == ["w1", "s1"]

    base = _ops(env, t, removed["revision"], {"op": "DeleteElement", "elementId": "s1"}).json()["revision"]
    assert _hints(env, t)["items"][0]["candidates"] == ["w1"]
    env.db.fetch("UPDATE immo.hints SET candidates = '{s1}' WHERE id = $1", shown)
    (hint,) = _hints(env, t)["items"]  # alle genannten sind gelöscht: bleibt, bis ihn jemand erledigt
    assert hint["id"] == shown and hint["candidates"] == []
    env.ok(t.users["owner"], "POST", f"/v1/buildings/{t.building}/restore",
           json={"baseRevision": base, "revisionId": t.revision})
    assert _hints(env, t)["items"] == []  # das Gelöschte ist zurück, der Vermerk weg


def test_pages(env: Env) -> None:
    t = with_room(env, env.tenant())
    removed = _ops(env, t, t.revision, *({"op": "DeleteElement", "elementId": i} for i in ("o1", "s1"))).json()
    wanted = sorted(_insert(env, t, d["id"], []) for d in removed["model"]["deletions"])
    for n in range(7):
        _insert(env, t, f"fehlt{n}", [])
    first = _hints(env, t, query="?limit=1")
    second = _hints(env, t, query=f"?limit=1&cursor={first['nextCursor']}")
    assert [h["id"] for h in first["items"] + second["items"]] == wanted and len(wanted) == 2
    assert first["nextCursor"] and second["nextCursor"] is None


def test_hint_and_revision_are_stored_together(env: Env) -> None:
    t = with_analysis(env, env.tenant())
    base = deleted_area(env, t)
    before = env.db.fetch("SELECT bytes FROM immo.buildings WHERE id = $1", t.building)[0][0]
    with limited(env, max_bytes_per_organization=1) as small:
        assert _apply(small, t, base).status_code == 403
    assert _apply(env, t, t.revision).status_code == 409
    count = "SELECT count(*) FROM immo.hints WHERE building_id = $1"
    assert env.db.fetch(count, t.building)[0][0] == 0
    done = _apply(env, t, base).json()
    assert env.db.fetch(count, t.building)[0][0] == 1
    size = env.db.fetch("SELECT sum(immo.plain_size(r.document)) + (SELECT coalesce(sum(immo.plain_size(document)), 0) "
                        "FROM immo.conflict_states WHERE building_id = $1 AND seq > $2) FROM immo.revisions r "
                        "WHERE building_id = $1 AND seq > $2", t.building,
                        env.db.fetch("SELECT seq FROM immo.revisions WHERE id = $1", base)[0][0])[0][0]
    # Hinweise zählen zum Speicher der Organisation
    assert env.db.fetch("SELECT bytes FROM immo.buildings WHERE id = $1", t.building)[0][0] > before + size
    env.ok(t.users["owner"], "DELETE", f"/v1/buildings/{t.building}")
    assert done["uncheckedDeletions"] and env.db.fetch(count, t.building)[0][0] == 0


def test_hint_of_another_building_is_not_found(env: Env) -> None:
    t = env.tenant()
    hint = with_hint(env, t).extra
    other = env.ok(t.users["owner"], "POST", f"/v1/projects/{t.project}/buildings", json={"name": "x"})["id"]
    assert env.call(t.users["owner"], "DELETE", f"/v1/buildings/{other}/hints/{hint}").status_code == 404
    assert env.db.fetch("SELECT 1 FROM immo.hints WHERE id = $1", hint)
