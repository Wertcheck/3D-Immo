"""Grundriss-Analyse und Übernahme: Ablauf, Störungen, Kontingente, Herkunft."""

from __future__ import annotations

import ast
import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import immo_floorplan
import pytest
from apisupport import Env, Tenant, hang, join, pdf_plan, picture, plan_analysis, plan_png, ready_asset, with_analysis
from immo_api import jobs, modeling, proposing, worker
from immo_api.config import from_env
from immo_api.problems import Problem
from immo_floorplan import Analysis
from immo_model.history import Revision
from test_api_lifecycle import _seed, _with_conflicts
from test_api_limits import limited


def _request(env: Env, t: Tenant, data: bytes | None = None, role: str = "editor") -> dict[str, Any]:
    asset = ready_asset(env, t, data or plan_png())
    row: dict[str, Any] = env.ok(t.users[role], "POST", f"/v1/assets/{asset['id']}/analyses")
    return row


def _run(env: Env) -> bool:
    assert env.client.portal is not None
    done: bool = env.client.portal.call(jobs.run_next, env.app.state)
    return done


def _get(env: Env, t: Tenant, row: dict[str, Any]) -> Any:
    return env.ok(t.users["owner"], "GET", f"/v1/analyses/{row['id']}")


def _apply(env: Env, t: Tenant, base: str, role: str = "editor", **changes: Any) -> Any:
    return env.call(t.users[role], "POST", f"/v1/analyses/{t.extra}/apply",
                    json={"buildingId": t.building, "baseRevision": base} | changes)


def _ops(env: Env, t: Tenant, base: str, *operations: Any, role: str = "editor") -> Any:
    return env.call(t.users[role], "POST", f"/v1/buildings/{t.building}/operations",
                    json={"baseRevision": base, "operations": list(operations)})


@pytest.fixture(autouse=True)
def _empty_queue(env: Env) -> None:
    env.db.fetch("DELETE FROM immo.analyses WHERE status IN ('queued', 'running')")


def test_upload_analysis_apply_calibrate(env: Env) -> None:
    t = env.tenant()
    editor = t.users["editor"]
    with limited(env, analysis_workers=1) as live:
        row = _request(live, t)
        assert row["status"] in ("queued", "running") and row["result"] is None and row["method"] == "fp-0.1.0"
        path = f"/v1/analyses/{row['id']}"
        deadline = time.monotonic() + 30
        while (seen := live.ok(editor, "GET", path))["status"] in ("queued", "running"):
            assert time.monotonic() < deadline
            time.sleep(0.05)
        again = live.call(editor, "POST", f"/v1/assets/{row['assetId']}/analyses")
        assert again.status_code == 202 and again.json() == seen  # idempotent
        assert live.ok(editor, "GET", f"/v1/assets/{row['assetId']}/analyses") == {"items": [seen], "nextCursor": None}
    assert seen["status"] == "done" and seen["reason"] is None and seen["finishedAt"]
    plan = seen["result"]
    assert (plan["unit"], plan["width"], plan["height"]) == ("px", 1000, 700)
    assert set(plan) == {"unit", "width", "height", "walls", "openings", "rooms", "scaleHints", "warnings"}
    assert len(plan["walls"]) == 7 and len(plan["rooms"]) == 2 and plan["warnings"]
    window, passage = sorted(plan["openings"], key=lambda o: str(o["kind"]), reverse=True)
    assert set(window) == {"kind", "a", "b", "confidence"} and passage["kind"] == "passage"
    # wie gezeichnet, im Koordinatensystem der Datei
    assert sorted([window["a"], window["b"]]) == [pytest.approx([200, 109], abs=4), pytest.approx([320, 109], abs=4)]
    assert sorted([passage["a"], passage["b"]]) == [pytest.approx([497, 300], abs=4), pytest.approx([497, 380], abs=4)]

    t = replace(t, extra=row["id"])
    response = _apply(env, t, t.revision)
    assert response.status_code == 201, response.text
    applied = response.json()
    assert set(applied) == {"building", "levelId", "appliedLevelIds", "conflictIds", "rejected", "uncheckedDeletions"}
    assert applied["conflictIds"] == applied["rejected"] == applied["uncheckedDeletions"] == []
    assert applied["appliedLevelIds"] == [applied["levelId"]] and seen["appliedLevelIds"] == []
    building = applied["building"]
    (level,) = building["model"]["levels"]
    assert level["id"] == applied["levelId"] and level["scaleStatus"]["value"] == "uncalibrated"
    assert len(level["walls"]) == 7 and len(level["spaces"]) == 2 and len(level["openings"]) == 2
    assert building["model"]["sources"] == [
        {"id": f"asset:{row['assetId']}", "kind": "floorplan", "status": "active"}]
    assert env.ok(editor, "GET", f"/v1/buildings/{t.building}") == building

    # Herkunft: Automation mit eigener Identität, übernommen von der angemeldeten Person
    rows = env.db.fetch("SELECT document, created_by::text FROM immo.revisions WHERE building_id = $1 ORDER BY seq",
                        t.building)
    source, proposal = (Revision.model_validate_json(r["document"]) for r in rows[1:])
    assert [r["created_by"] for r in rows[1:]] == [t.ids["editor"]] * 2 and proposal.parent_id == source.id
    assert source.operations[0].author == "user" and source.operations[0].user_id == t.ids["editor"]
    assert {(o.author, o.user_id) for o in proposal.operations if o.op != "RestoreRevision"} == {
        ("pipeline", "service:floorplan")}
    assert proposal.accepted_by == t.ids["editor"] and proposal.proposal_id == f"analysis:{row['id']}"
    wall = level["walls"][0]
    assert wall["existence"]["verification"] == "unverified"
    assert wall["existence"]["provenance"].items() >= {
        "method": "floorplan_extraction", "sourceId": f"asset:{row['assetId']}", "pipelineVersion": "fp-0.1.0"}.items()

    calibrated = _ops(env, t, building["revision"], {
        "op": "CalibrateScale", "levelId": level["id"], "measurementId": "m1", "value": 4000,
        "first": {"ref": "node", "nodeId": wall["startNode"]}, "second": {"ref": "node", "nodeId": wall["endNode"]}})
    assert calibrated.status_code == 201, calibrated.text
    assert calibrated.json()["model"]["levels"][0]["scaleStatus"]["value"] == "calibrated"
    actions = [r[0] for r in env.db.fetch("SELECT action FROM immo.audit_log WHERE target_id = $1 ORDER BY id", row["id"])]
    assert actions == ["analysis.requested", "analysis.applied"]
    assert env.db.fetch("SELECT 1 FROM immo.audit_log WHERE action = 'asset.analyzed' AND target_id = $1",
                        row["assetId"])


def test_pdf_runs_too(env: Env) -> None:
    t = env.tenant()
    asset = ready_asset(env, t, pdf_plan(), "application/pdf")
    row = env.ok(t.users["owner"], "POST", f"/v1/assets/{asset['id']}/analyses")
    assert _run(env)
    result = _get(env, t, row)["result"]
    assert (result["unit"], result["width"], result["height"]) == ("pt", 1000, 700) and len(result["walls"]) == 7
    assert result["warnings"] and all(text in jobs.KNOWN_TEXTS for text in result["warnings"])


def test_deleted_elements_come_back_only_as_conflicts(env: Env) -> None:
    t = with_analysis(env, env.tenant())
    first = _apply(env, t, t.revision).json()
    level = first["building"]["model"]["levels"][0]
    removed = _ops(env, t, first["building"]["revision"], *(
        {"op": "DeleteElement", "elementId": o["id"]} for o in level["openings"]))
    assert removed.status_code == 201, removed.text
    second = _apply(env, t, removed.json()["revision"]).json()
    new = next(x for x in second["building"]["model"]["levels"] if x["id"] == second["levelId"])
    assert new["openings"] == [] and len(new["walls"]) == 7
    assert len(second["conflictIds"]) == 2 and second["rejected"] == []
    path = f"/v1/buildings/{t.building}/conflicts"
    assert [c["id"] for c in env.ok(t.users["owner"], "GET", f"{path}?status=open")["items"]] == second["conflictIds"]
    # dieselbe Quelle nur einmal; die zweite Übernahme ist eine einzige Revision
    assert len(second["building"]["model"]["sources"]) == 1
    assert len(env.ok(t.users["owner"], "GET", f"/v1/buildings/{t.building}/revisions")["items"]) == 5
    decided = _ops(env, t, second["building"]["revision"], *(
        {"op": "ResolveConflict", "conflictId": c, "choice": c == second["conflictIds"][0] and "take_proposed"
         or "keep_existing"} for c in second["conflictIds"]))
    assert decided.status_code == 201, decided.text
    assert env.ok(t.users["owner"], "GET", f"{path}?status=open")["items"] == []


def _calibrate(env: Env, t: Tenant, building: Any, level_id: str, mark: str) -> Any:
    level = next(x for x in building["model"]["levels"] if x["id"] == level_id)
    at = {n["id"]: n["position"]["value"] for n in level["nodes"]}
    a, b = max(((w["startNode"], w["endNode"]) for w in level["walls"]),
               key=lambda w: (abs(at[w[0]]["x"] - at[w[1]]["x"]), w))
    return _ops(env, t, building["revision"], {
        "op": "CalibrateScale", "levelId": level_id, "measurementId": mark, "value": 8000,
        "first": {"ref": "node", "nodeId": a}, "second": {"ref": "node", "nodeId": b}})


def deleted_area(env: Env, t: Tenant) -> str:
    """Etage aus `t.extra`, kalibriert, mit einer gelöschten Fläche über einer Wand; liefert die Revision."""
    first = _apply(env, t, t.revision).json()
    building = _calibrate(env, t, first["building"], first["levelId"], "m1").json()
    level = building["model"]["levels"][0]
    at = {n["id"]: n["position"]["value"] for n in level["nodes"]}
    wall = level["walls"][0]
    a, b = at[wall["startNode"]], at[wall["endNode"]]
    x0, x1 = sorted((a["x"], b["x"]))
    y0, y1 = sorted((a["y"], b["y"]))
    outline = [{"x": x, "y": y} for x, y in ((x0 - 100, y0 - 100), (x1 + 100, y0 - 100), (x1 + 100, y1 + 100),
                                             (x0 - 100, y1 + 100))]
    value = {"value": 0, "provenance": {"method": "manual", "createdAt": "2026-01-01T00:00:00Z"}, "confidence": 1.0,
             "verification": "user_confirmed"}
    meta = {k: v for k, v in value.items() if k != "value"}
    added = _ops(env, t, building["revision"], {"op": "AddElement", "levelId": level["id"], "element": {
        "type": "fixed_element", "id": "fx1", "existence": meta, "kind": value | {"value": "other"},
        "outline": value | {"value": outline}, "baseHeight": value, "height": value | {"value": 900}}})
    assert added.status_code == 201, added.text
    removed = _ops(env, t, added.json()["revision"], {"op": "DeleteElement", "elementId": "fx1"}).json()
    assert removed["uncheckedDeletions"] == []
    return str(removed["revision"])


def test_deleted_area_never_returns_silently_as_a_wall(env: Env) -> None:
    """Security H-1: anderer Typ, neue Etage ohne Massstab: erst genannt, nach dem Kalibrieren gefragt."""
    t = with_analysis(env, env.tenant())
    second = _apply(env, t, deleted_area(env, t)).json()
    assert [d["elementType"] for d in second["uncheckedDeletions"]] == ["fixed_element"]
    scaled = _calibrate(env, t, second["building"], second["levelId"], "m2")
    assert scaled.status_code == 201, scaled.text
    conflicts = [c["conflict"] for c in env.ok(
        t.users["owner"], "GET", f"/v1/buildings/{t.building}/conflicts?status=open")["items"]]
    assert {c["existingElement"]["type"] for c in conflicts if c["deletionId"]} == {"wall"}


def test_discarded_level_settles_its_conflicts_and_can_be_applied_again(env: Env) -> None:
    t = with_analysis(env, env.tenant())
    first = _apply(env, t, t.revision).json()
    door = first["building"]["model"]["levels"][0]["openings"][0]["id"]
    removed = _ops(env, t, first["building"]["revision"], {"op": "DeleteElement", "elementId": door}).json()
    second = _apply(env, t, removed["revision"]).json()
    assert second["conflictIds"]
    gone = _ops(env, t, second["building"]["revision"], {"op": "DeleteLevel", "levelId": second["levelId"]})
    assert gone.status_code == 201, gone.text
    path = f"/v1/buildings/{t.building}/conflicts?status=open"
    assert env.ok(t.users["owner"], "GET", path)["items"] == []
    third = _apply(env, t, gone.json()["revision"]).json()
    # die Tür wurde einzeln gelöscht: weiter nie still
    assert third["conflictIds"] or third["uncheckedDeletions"]
    kept = _calibrate(env, t, third["building"], third["levelId"], "m1").json()
    refused = _ops(env, t, kept["revision"], {"op": "DeleteLevel", "levelId": third["levelId"]})
    assert refused.status_code == 422 and "Bestätigung erforderlich" in refused.json()["detail"]
    confirmed = _ops(env, t, kept["revision"],
                     {"op": "DeleteLevel", "levelId": third["levelId"], "confirmSupersede": True})
    assert confirmed.status_code == 201, confirmed.text


def test_split_wall_leaves_no_deletion(env: Env) -> None:
    """QA N-1: Teilen beim Zeichnen ist keine Löschung."""
    t = with_analysis(env, env.tenant())
    first = _apply(env, t, t.revision).json()
    level = first["building"]["model"]["levels"][0]
    hosts = {o["hostWall"] for o in level["openings"]}
    wall = next(w for w in level["walls"] if w["id"] not in hosts)
    at = {n["id"]: n["position"]["value"] for n in level["nodes"]}
    a, b = at[wall["startNode"]], at[wall["endNode"]]
    split = _ops(env, t, first["building"]["revision"], {
        "op": "SplitWall", "wallId": wall["id"], "nodeId": "mitte", "newWallIds": ["w_a", "w_b"],
        "position": {"x": (a["x"] + b["x"]) // 2, "y": (a["y"] + b["y"]) // 2}})
    assert split.status_code == 201, split.text
    model = split.json()["model"]
    assert model["deletions"] == [] and len(model["levels"][0]["walls"]) == len(level["walls"]) + 1
    second = _apply(env, t, split.json()["revision"]).json()
    assert second["uncheckedDeletions"] == [] and second["conflictIds"] == []


def test_moved_out_conflicts_reach_the_next_run_and_stay_listed(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """Der Stand des Gebäudes trägt sie nicht mehr; vorgelegt wurden sie trotzdem schon."""
    t = with_analysis(env, env.tenant())
    history = _with_conflicts(t.building)
    _seed(env, t, history)
    path = f"/v1/buildings/{t.building}"
    assert env.ok(t.users["owner"], "GET", path)["model"]["conflicts"] == []
    before = env.ok(t.users["owner"], "GET", f"{path}/conflicts")["items"]
    seen: list[Any] = []

    async def accept(_: Any, __: Any, function: Any, load: Any) -> Any:
        args = await load()
        seen.extend(json.loads(c)["id"] for c in args[2])
        return function(*args)

    monkeypatch.setattr(env.app.state.limiter, "accept", accept)
    assert _apply(env, t, history.head.id).status_code == 201
    assert seen == [c["id"] for c in before] and len(seen) == 3
    assert env.ok(t.users["owner"], "GET", f"{path}/conflicts")["items"] == before


@pytest.mark.parametrize("data,reason", [
    (picture(size=(400, 300)), "Vorlage ist überwiegend dunkel"), (picture(size=(100, 80)), "Bild ist zu klein für eine Auswertung")])
def test_unusable_plan_fails_with_a_reason(env: Env, data: bytes, reason: str) -> None:
    t = env.tenant()
    row = _request(env, t, data)
    assert _run(env) and not _run(env)
    seen = _get(env, t, row)
    assert (seen["status"], seen["reason"], seen["result"]) == ("failed", reason, None)
    assert _apply(env, replace(t, extra=row["id"]), t.revision).status_code == 409


def test_plan_without_walls_cannot_be_applied(env: Env) -> None:
    from io import BytesIO

    from PIL import Image

    out = BytesIO()
    Image.new("RGB", (400, 300), "white").save(out, "PNG")
    t = env.tenant()
    row = _request(env, t, out.getvalue())
    assert _run(env)
    assert _get(env, t, row)["result"]["warnings"] == ["Keine Wände erkannt"]
    response = _apply(env, replace(t, extra=row["id"]), t.revision)
    assert response.status_code == 422 and "Keine Wände" in response.json()["detail"]
    assert env.ok(t.users["owner"], "GET", f"/v1/buildings/{t.building}")["revision"] == t.revision  # auch keine Quelle


def test_timeout_fails_and_can_be_requested_again(env: Env) -> None:
    t = env.tenant()
    with limited(env, analysis_timeout_s=0.05) as small:
        row = _request(small, t)
        assert _run(small)
        assert _get(small, t, row)["reason"] == "Analyse dauert zu lange"
    again = env.ok(t.users["owner"], "POST", f"/v1/assets/{row['assetId']}/analyses")
    assert again["id"] == row["id"] and again["status"] == "queued" and again["reason"] is None
    assert _run(env) and _get(env, t, row)["status"] == "done"


BOXES = {
    "absturz": "import os, sys\nsys.stdin.buffer.read()\nos.kill(os.getpid(), 11)\n",
    "endlos": "import sys\nsys.stdin.buffer.read()\nwhile True: sys.stdout.buffer.write(b'x' * 65536)\n",
    "unsinn": "import sys\nsys.stdin.buffer.read()\nprint('{\"unit\": \"px\"}')\n",
    "haengt": "import sys, time\nsys.stdin.buffer.read()\ntime.sleep(60)\n",
    "liste": "import sys\nsys.stdin.buffer.read()\nprint('{\"rejected\": []}')\n",
    "tief": "import sys\nsys.stdin.buffer.read()\nprint('{\"rejected\"' + ':[' * 100000)\n",
    "leer": "import sys\nsys.stdin.buffer.read()\n",
    "sperre": "import os, sys\nsys.stdin.buffer.read()\nos._exit(3)\n",
}


def _box(name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / f"box_{name}.py").write_text(BOXES[name])
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(worker, "PLANBOX", f"box_{name}")


@pytest.mark.parametrize("name", ["absturz", "endlos", "unsinn", "liste", "tief", "leer"])
def test_crashed_child_is_tried_twice(env: Env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    t = env.tenant()
    row = _request(env, t)
    _box(name, tmp_path, monkeypatch)
    started = time.monotonic()
    assert _run(env) and _get(env, t, row)["status"] == "queued"
    assert _run(env) and not _run(env)
    seen = _get(env, t, row)
    assert (seen["status"], seen["reason"]) == ("failed", "Analyse abgebrochen") and time.monotonic() - started < 15


def test_missing_sandbox_is_not_analyzed(env: Env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    t = env.tenant()
    row = _request(env, t)
    _box("sperre", tmp_path, monkeypatch)
    assert _run(env) and _get(env, t, row)["reason"] == "Analyse nicht verfügbar"


def _claim(env: Env) -> Any:
    rows = env.db.fetch("SELECT * FROM immo.claim_analysis(interval '3 minutes', 2)", user="immo_app")
    return rows[0] if rows else None


def test_job_survives_a_crashed_runner_once(env: Env) -> None:
    """Wer den Auftrag übernahm, kam nie zurück: nach Ablauf der Lease übernimmt ein anderer, höchstens einmal."""
    t = env.tenant()
    row = _request(env, t)
    lost = _claim(env)
    assert str(lost["id"]) == row["id"] and not _run(env)  # Lease gilt noch
    expire = "UPDATE immo.analyses SET lease_until = now() - interval '1 second' WHERE id = $1"
    env.db.fetch(expire, row["id"])
    assert _run(env) and _get(env, t, row)["status"] == "done"
    # der verlorene Runner meldet sich spät: seine Lease schreibt nichts mehr
    env.db.fetch("UPDATE immo.analyses SET status = 'queued', result = NULL, attempts = 0 WHERE id = $1", row["id"])

    async def late() -> None:
        async with jobs._scope(env.app.state, lost) as scope:
            await jobs._finish(scope.connection, lost, "done", result="{}")

    assert env.client.portal is not None
    env.client.portal.call(late)
    assert _get(env, t, row)["status"] == "queued"
    for _ in range(2):
        assert _claim(env)
        env.db.fetch(expire, row["id"])
    assert _claim(env) is None
    seen = _get(env, t, row)
    assert (seen["status"], seen["reason"]) == ("failed", "Analyse abgebrochen") and seen["finishedAt"]


@pytest.mark.parametrize("what", ["asset", "project", "organization"])
def test_deletion_stops_and_removes_a_running_job(
        env: Env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, what: str) -> None:
    t = env.tenant()
    row = _request(env, t)
    _box("haengt", tmp_path, monkeypatch)
    running = threading.Thread(target=_run, args=(env,))
    running.start()
    while _get(env, t, row)["status"] != "running":
        time.sleep(0.02)
    time.sleep(0.5)
    path = {"asset": f"/v1/assets/{row['assetId']}", "project": f"/v1/projects/{t.project}",
            "organization": f"/v1/organizations/{t.org}"}[what]
    env.ok(t.users["owner"], "DELETE", path)
    running.join(5)
    assert not running.is_alive()  # statt 60 s
    left = subprocess.run(["pgrep", "-f", "box_haengt"], capture_output=True, text=True).stdout.split()
    assert not left
    assert not env.db.fetch("SELECT 1 FROM immo.analyses WHERE id = $1", row["id"])
    assert env.call(t.users["owner"], "GET", f"/v1/analyses/{row['id']}").status_code == 404


@pytest.mark.parametrize("moment", ["vorher", "nachher"])
def test_right_is_checked_before_and_after_the_calculation(
        env: Env, monkeypatch: pytest.MonkeyPatch, moment: str) -> None:
    t = env.tenant()
    row = _request(env, t)
    original = jobs.analyze_plan
    ran = []

    async def analyze(*args: Any) -> bytes:
        ran.append(1)
        out = await original(*args)
        if moment == "nachher":
            await asyncio.to_thread(env.ok, t.users["owner"], "DELETE",
                                    f"/v1/organizations/{t.org}/members/{t.ids['editor']}")
        return out

    monkeypatch.setattr(jobs, "analyze_plan", analyze)
    if moment == "vorher":
        env.ok(t.users["owner"], "PUT", f"/v1/organizations/{t.org}/members/{t.ids['editor']}", json={"role": "viewer"})
    assert _run(env) and ran == [1] * (moment == "nachher")
    seen = _get(env, t, row)
    assert seen["status"] == "failed" and "kein Recht mehr" in seen["reason"] and seen["result"] is None


def test_file_is_loaded_only_with_a_job_and_quota_counts_the_result(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    t = env.tenant()
    row = _request(env, t)
    used = env.db.fetch("SELECT (SELECT sum(bytes) FROM immo.buildings WHERE tenant_id = $1)::bigint + "
                        "(SELECT sum(size + preview_size) FROM immo.assets WHERE tenant_id = $1)::bigint", t.org)[0][0]
    with limited(env, max_bytes_per_organization=used + 100) as small:
        assert _run(small)
        assert _get(small, t, row)["reason"] == "Speicherkontingent erreicht"


def test_quotas_per_person_and_organization(env: Env) -> None:
    t, other = env.tenant(), env.tenant()
    # dieselbe Person als Editor in einer zweiten Organisation: ihre Grenze gilt für alle zusammen
    join(env, other, t.users["editor"])
    foreign = ready_asset(env, other, plan_png())["id"]
    second = join(env, t, f"zweite-{t.org}")
    assets = [ready_asset(env, t, plan_png())["id"] for _ in range(4)]

    def ask(env: Env, subject: str, asset: str) -> int:
        return int(env.call(subject, "POST", f"/v1/assets/{asset}/analyses").status_code)

    editor = t.users["editor"]
    with limited(env, active_analyses_per_user=2, active_analyses_per_organization=3) as small:
        assert [ask(small, editor, a) for a in assets[:3]] == [202, 202, 429]
        assert ask(small, editor, assets[0]) == 202  # schon vorhanden: kein neuer Auftrag
        assert ask(small, editor, foreign) == 429
        assert ask(small, second, assets[2]) == 202 and ask(small, second, assets[3]) == 429
        assert ask(small, other.users["owner"], foreign) == 202
    # Tageskontingent zählt auch Gelöschtes
    for asset in assets[:3]:
        env.ok(t.users["owner"], "DELETE", f"/v1/assets/{asset}")
    with limited(env, daily_analyses_per_user=2) as small:
        response = small.call(editor, "POST", f"/v1/assets/{assets[3]}/analyses")
        assert response.status_code == 429 and response.headers["retry-after"] == "3600"
    with limited(env, daily_analyses_per_organization=3) as small:
        assert ask(small, t.users["owner"], assets[3]) == 429
    assert ask(env, t.users["owner"], assets[3]) == 202


def test_queue_is_fair_and_runs_one_job_per_person(env: Env) -> None:
    a, b = env.tenant(), env.tenant()
    many, one = [_request(env, a)["id"] for _ in range(3)], _request(env, b)["id"]
    first, second = _claim(env), _claim(env)
    assert [str(first["id"]), str(second["id"])] == [many[0], one]
    assert _claim(env) is None  # beide haben schon einen laufenden
    env.db.fetch("UPDATE immo.analyses SET status = 'failed' WHERE id = ANY ($1::uuid[])", [many[0], one])
    late = _request(env, env.tenant())["id"]
    assert str(_claim(env)["id"]) == late  # noch nie dran, trotz späterer Anforderung


def test_only_checked_floorplans(env: Env) -> None:
    from apisupport import announce

    t = env.tenant()
    owner = t.users["owner"]
    pending = announce(env, owner, t.project, plan_png()).json()["asset"]["id"]
    assert env.call(owner, "POST", f"/v1/assets/{pending}/analyses").status_code == 409
    photo = announce(env, owner, t.project, plan_png(), kind="photo").json()["asset"]["id"]
    assert env.call(owner, "POST", f"/v1/assets/{photo}/analyses").status_code == 422


def test_apply_stays_within_project_revision_and_contract(env: Env) -> None:
    t, other = with_analysis(env, env.tenant()), env.tenant()
    owner = t.users["owner"]
    project = env.ok(owner, "POST", f"/v1/organizations/{t.org}/projects", json={"name": "zweites"})["id"]
    second = env.ok(owner, "POST", f"/v1/projects/{project}/buildings", json={"name": "x"})
    assert _apply(env, t, second["revision"], buildingId=second["id"]).status_code == 404
    assert _apply(env, t, other.revision, buildingId=other.building).status_code == 404
    for extra in ({"author": "user"}, {"levelName": "EG"}, {"sourceId": "x"}, {"at": "2020-01-01T00:00:00Z"}):
        assert _apply(env, t, t.revision, **extra).status_code == 422
    done = _apply(env, t, t.revision).json()["building"]
    stale = _apply(env, t, t.revision)
    assert stale.status_code == 409 and stale.json()["currentRevision"] == done["revision"]
    with limited(env, max_revisions_per_building=3) as small:  # zwei bräuchten Platz
        assert _apply(small, t, done["revision"]).status_code == 403


def test_deleted_source_does_not_come_back_to_life(env: Env) -> None:
    t = with_analysis(env, env.tenant())
    done = _apply(env, t, t.revision).json()["building"]
    source = done["model"]["sources"][0]["id"]
    delete = {"op": "DeleteSource", "sourceId": source}
    assert _ops(env, t, done["revision"], delete).status_code == 403  # nur Owner
    gone = _ops(env, t, done["revision"], delete, role="owner")
    assert gone.status_code == 201 and gone.headers["x-ended-shares"] == "0"
    again = _apply(env, t, gone.json()["revision"]).json()["building"]["model"]["sources"]
    assert [(s["id"], s["status"]) for s in again] == [(source, "deleted"), (f"{source}.2", "active")]


def test_clients_cannot_claim_a_file_as_source(env: Env) -> None:
    t = env.tenant()
    for source_id, status in (("asset:00000000-0000-0000-0000-000000000000", 422), ("src1", 201)):
        assert _ops(env, t, t.revision, {"op": "AddSource", "source": {"id": source_id, "kind": "floorplan"}}
                    ).status_code == status


def test_apply_has_a_time_limit_and_its_own_slots(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    t = with_analysis(env, env.tenant())
    monkeypatch.setattr(proposing, "accept", hang)
    with limited(env, apply_timeout_s=3.0) as small:
        out: list[Any] = []
        thread = threading.Thread(target=lambda: out.append(_apply(small, t, t.revision)))
        thread.start()
        while not small.app.state.limiter._busy:
            time.sleep(0.02)
        assert _apply(small, t, t.revision, role="owner").status_code == 429  # eine je Organisation
        pool = small.app.state.pool
        assert _ops(small, t, t.revision, {"op": "AddSource", "source": {"id": "s", "kind": "photo"}},
                    role="owner").status_code == 201  # Bearbeiten geht weiter
        assert pool.get_size() == pool.get_idle_size()
        thread.join(15)
        assert out[0].status_code == 503 and "nichts wurde geändert" in out[0].json()["detail"]
        assert not small.app.state.limiter._busy
    assert len(env.ok(t.users["owner"], "GET", f"/v1/buildings/{t.building}")["model"]["sources"]) == 1


def test_calibrating_is_a_request_of_its_own(env: Env) -> None:
    t = with_analysis(env, env.tenant())
    building = _apply(env, t, t.revision).json()["building"]
    wall = building["model"]["levels"][0]["walls"][0]
    calibrate = {"op": "CalibrateScale", "levelId": building["model"]["levels"][0]["id"], "measurementId": "m1",
                 "value": 4000, "first": {"ref": "node", "nodeId": wall["startNode"]},
                 "second": {"ref": "node", "nodeId": wall["endNode"]}}
    source = {"op": "AddSource", "source": {"id": "s", "kind": "photo"}}
    for operations in ((calibrate, source), (source, calibrate), (calibrate, calibrate | {"measurementId": "m2"})):
        mixed = _ops(env, t, building["revision"], *operations)
        assert mixed.status_code == 422 and "einzige Operation" in mixed.json()["detail"]
    assert _ops(env, t, building["revision"], calibrate).status_code == 201


def test_calibrating_has_its_own_slots(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """Weder Übernahme noch Kollegen noch andere Organisationen werden abgewiesen; je Organisation rechnet eines."""
    t, other = with_analysis(env, env.tenant()), with_analysis(env, env.tenant())
    calibrate = {"op": "CalibrateScale", "levelId": "x", "measurementId": "m", "value": 1,
                 "first": {"ref": "node", "nodeId": "a"}, "second": {"ref": "node", "nodeId": "b"}}
    out: dict[str, Any] = {}

    def wait(done: Any) -> None:
        deadline = time.monotonic() + 20
        while not done():
            assert time.monotonic() < deadline
            time.sleep(0.02)

    with limited(env, apply_timeout_s=6.0) as small:
        limiter = small.app.state.limiter

        def start(name: str, tenant: Tenant, role: str) -> threading.Thread:
            thread = threading.Thread(target=lambda: out.update(
                {name: (_ops(small, tenant, tenant.revision, calibrate, role=role), time.monotonic())}))
            thread.start()
            return thread

        monkeypatch.setattr(modeling, "apply", hang)
        threads = [start("editor", t, "editor")]
        wait(lambda: limiter._calibrate_slots._free._value == 1)
        threads.append(start("owner", t, "owner"))
        wait(lambda: len(limiter._busy) == 2)
        assert _ops(small, t, t.revision, calibrate).status_code == 429  # eines je Person
        assert limiter._calibrate_slots._free._value == 1  # der Kollege wartet, ohne einen Platz zu belegen
        threads.append(start("other", other, "editor"))
        wait(lambda: limiter._calibrate_slots._free._value == 0)
        assert _apply(small, other, other.revision, role="owner").status_code == 201
        assert small.app.state.pool.get_size() == small.app.state.pool.get_idle_size()
        for thread in threads:
            thread.join(30)
        assert not limiter._busy and not limiter._calibrating
    assert {r.status_code for r, _ in out.values()} == {503}
    assert all("Kalibrieren dauert zu lange" in r.json()["detail"] for r, _ in out.values())
    assert out["owner"][1] - out["editor"][1] > 5  # nacheinander


@pytest.mark.parametrize("event,status", [("viewer", 403), ("removed", 404), ("asset", 404), ("change", 409)])
def test_event_while_applying(env: Env, monkeypatch: pytest.MonkeyPatch, event: str, status: int) -> None:
    t = with_analysis(env, env.tenant())
    asset = env.ok(t.users["owner"], "GET", f"/v1/analyses/{t.extra}")["assetId"]
    member = f"/v1/organizations/{t.org}/members/{t.ids['editor']}"
    calls: dict[str, tuple[Any, ...]] = {
        "viewer": ("PUT", member, {"role": "viewer"}), "removed": ("DELETE", member, None),
        "asset": ("DELETE", f"/v1/assets/{asset}", None),
        "change": ("POST", f"/v1/buildings/{t.building}/operations", {"baseRevision": t.revision, "operations": [
            {"op": "AddSource", "source": {"id": "s", "kind": "photo"}}]})}
    limiter = env.app.state.limiter
    original = limiter.accept

    async def accept(*args: Any) -> Any:
        result = await original(*args)
        method, path, body = calls[event]
        await asyncio.to_thread(env.ok, t.users["owner"], method, path, json=body)
        return result

    monkeypatch.setattr(limiter, "accept", accept)
    assert _apply(env, t, t.revision).status_code == status
    levels = env.ok(t.users["owner"], "GET", f"/v1/buildings/{t.building}")["model"]["levels"]
    assert levels == []


def test_too_many_conflicts_are_refused_before_loading(env: Env) -> None:
    t = with_analysis(env, env.tenant())
    env.db.fetch("INSERT INTO immo.conflict_states SELECT $1, $2, 'c' || n, 0, 'open', NULL, repeat('x', 1000000) "
                 "FROM generate_series(1, 11) n", t.org, t.building)
    response = _apply(env, t, t.revision)
    assert response.status_code == 422 and response.json()["detail"] == "Zu viele Konflikte in diesem Gebäude"


def test_switched_off(env: Env) -> None:
    t = with_analysis(env, env.tenant())
    owner = t.users["owner"]
    asset = env.ok(owner, "GET", f"/v1/analyses/{t.extra}")["assetId"]
    assert env.ok(owner, "GET", "/v1/features") == {"floorplanProposals": True}
    with limited(env, floorplan_proposals=False, analysis_workers=1) as off:
        assert off.ok(owner, "GET", "/v1/features") == {"floorplanProposals": False}
        for method, path in (("GET", f"/v1/analyses/{t.extra}"), ("POST", f"/v1/analyses/{t.extra}/apply"),
                             ("GET", f"/v1/assets/{asset}/analyses"), ("POST", f"/v1/assets/{asset}/analyses")):
            assert off.call(owner, method, path).status_code == 404
        env.ok(owner, "DELETE", f"/v1/assets/{asset}")


def test_switch_is_off_by_default_and_strict(env: Env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "key").write_bytes(b"x" * 32)
    for name, value in {"DATABASE_URL": "x", "OIDC_ISSUER": "x", "OIDC_AUDIENCE": "x", "STORAGE_ROOT": str(tmp_path),
                        "STORAGE_KEY_FILE": str(tmp_path / "key")}.items():
        monkeypatch.setenv(f"IMMO_{name}", value)
    monkeypatch.setenv("IMMO_JOURNAL_FILE", str(tmp_path.parent / "journal.jsonl"))
    monkeypatch.setenv("IMMO_JOURNAL_KEY_FILE", str(tmp_path / "key"))
    with pytest.raises(ValueError, match="chmod 600"):
        from_env()
    (tmp_path / "key").chmod(0o600)
    monkeypatch.delenv("IMMO_FLOORPLAN_PROPOSALS", raising=False)
    assert from_env().floorplan_proposals is False
    monkeypatch.setenv("IMMO_FLOORPLAN_PROPOSALS", "1")
    assert from_env().floorplan_proposals is True
    monkeypatch.setenv("IMMO_FLOORPLAN_PROPOSALS", "ja")
    with pytest.raises(ValueError):
        from_env()


def test_answers_are_never_cached(env: Env) -> None:
    t = with_analysis(env, env.tenant())
    owner = t.users["owner"]
    for path in (f"/v1/analyses/{t.extra}", f"/v1/buildings/{t.building}", "/v1/me", "/v1/analyses/x", "/v1/unbekannt"):
        assert env.call(owner, "GET", path).headers["cache-control"] == "no-store", path
    assert _apply(env, t, "veraltet").headers["cache-control"] == "no-store"
    assert env.client.get("/v1/me").headers["cache-control"] == "no-store"


def test_child_output_cannot_carry_text_of_the_plan() -> None:
    evil = json.loads(plan_analysis())
    evil["warnings"] = ["Familie Geheim, Musterweg 1", "Keine Wände erkannt"]
    assert Analysis.model_validate_json(jobs.checked(json.dumps(evil).encode())).warnings == ("Keine Wände erkannt",)
    with pytest.raises(Problem) as caught:
        jobs.checked(json.dumps({"rejected": "Familie Geheim"}).encode())
    assert caught.value.detail == "Plan lässt sich nicht auswerten"
    for odd in ({"rejected": []}, {"rejected": {}}, {"rejected": 1}, {"rejected": None}, {"rejected": "x", "y": 1}):
        with pytest.raises(ValueError):
            jobs.checked(json.dumps(odd).encode())
    for bad in (evil | {"version": "fp-9"}, evil | {"width": -1}, evil | {"extra": "Geheim"}, evil | {"vertices": []}):
        with pytest.raises(ValueError):
            jobs.checked(json.dumps(bad).encode())


def test_known_texts_match_the_pipeline() -> None:
    """Neue Meldungen der Pipeline fallen hier auf, statt für Nutzer still zu verschwinden."""
    found = set()
    for path in Path(immo_floorplan.__file__).parent.glob("*.py"):
        if path.name == "proposal.py":  # läuft nicht im Kindprozess
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and node.args and (
                    getattr(node.func, "id", "") == "PlanRejected"
                    or (isinstance(node.func, ast.Attribute) and node.func.attr == "append"
                        and getattr(node.func.value, "id", "") in ("warnings", "out"))):
                if isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    found.add(node.args[0].value)
    assert found | {"Keine Wände erkannt"} == jobs.KNOWN_TEXTS


def test_child_gets_no_secrets_and_no_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "box_blick.py").write_text(
        "import json, os, socket, sys\nimport immo_floorplan\nfrom immo_api.sandbox import lock_down\nlock_down()\n"
        "def blocked(f):\n    try:\n        f()\n    except OSError:\n        return True\n    return False\n"
        "os.write(1, json.dumps([sorted(os.environ), blocked(lambda: open('/etc/passwd')), "
        "blocked(socket.socket), blocked(os.fork)]).encode())\nos._exit(0)\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(worker, "PLANBOX", "box_blick")
    monkeypatch.setenv("IMMO_GEHEIM", "x")
    names, *blocked = json.loads(asyncio.run(worker.analyze_plan(b"", 20)))
    assert set(names) <= {"PYTHONPATH", "OPENBLAS_NUM_THREADS", "LC_CTYPE"} and blocked == [True] * 3


def test_runner_as_its_own_process(env: Env, tmp_path: Path) -> None:
    t = env.tenant()
    row = _request(env, t)
    (tmp_path / "key").write_bytes(env.settings.storage_key)
    (tmp_path / "journal").write_bytes(env.settings.journal_key)
    (tmp_path / "journal").chmod(0o600)
    child = subprocess.Popen([sys.executable, "-B", "-m", "immo_api.jobs"], env={
        "PATH": os.environ["PATH"], "PYTHONPATH": os.pathsep.join(p for p in sys.path if p),
        "IMMO_DATABASE_URL": env.settings.database_url, "IMMO_OIDC_ISSUER": "x", "IMMO_OIDC_AUDIENCE": "x",
        "IMMO_STORAGE_ROOT": str(env.settings.storage_root), "IMMO_STORAGE_KEY_FILE": str(tmp_path / "key"),
        "IMMO_JOURNAL_FILE": str(env.settings.journal_file), "IMMO_JOURNAL_KEY_FILE": str(tmp_path / "journal"),
        "IMMO_FLOORPLAN_PROPOSALS": "1", "IMMO_ANALYSIS_WORKERS": "0"})
    try:
        deadline = time.monotonic() + 30
        while _get(env, t, row)["status"] != "done":
            assert child.poll() is None and time.monotonic() < deadline
            time.sleep(0.1)
    finally:
        child.terminate()
        child.wait(10)


def test_any_error_after_the_calculation_counts_as_a_crash(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    t = env.tenant()
    row = _request(env, t)

    def broken(_: bytes) -> str:
        raise ZeroDivisionError

    monkeypatch.setattr(jobs, "checked", broken)
    assert _run(env) and _get(env, t, row)["status"] == "queued"
    assert _run(env) and _get(env, t, row)["status"] == "failed"


def test_cancel_waiting_running_and_finished(env: Env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    t = env.tenant()
    editor = t.users["editor"]
    row = _request(env, t)
    path = f"/v1/analyses/{row['id']}"
    assert env.call(editor, "DELETE", path).status_code == 204
    assert env.call(editor, "DELETE", path).status_code == 404 and not _run(env)
    # laufend: die Rechnung endet, und es bleibt kein Ergebnis
    row = env.ok(editor, "POST", f"/v1/assets/{row['assetId']}/analyses")
    _box("haengt", tmp_path, monkeypatch)
    running = threading.Thread(target=_run, args=(env,))
    running.start()
    while _get(env, t, row)["status"] != "running":
        time.sleep(0.02)
    time.sleep(0.5)
    env.ok(editor, "DELETE", f"/v1/analyses/{row['id']}")
    running.join(5)
    assert not running.is_alive()
    assert not subprocess.run(["pgrep", "-f", "box_haengt"], capture_output=True, text=True).stdout.split()
    assert env.ok(editor, "GET", f"/v1/assets/{row['assetId']}/analyses")["items"] == []
    # fertig und übernommen: die Etage bleibt
    t = with_analysis(env, t)
    level = _apply(env, t, t.revision).json()["levelId"]
    env.ok(editor, "DELETE", f"/v1/analyses/{t.extra}")
    assert [x["id"] for x in env.ok(editor, "GET", f"/v1/buildings/{t.building}")["model"]["levels"]] == [level]
    assert len(env.db.fetch("SELECT 1 FROM immo.deletion_journal WHERE tenant_id = $1 AND kind = 'analysis'", t.org)) == 3
    assert len(env.db.fetch("SELECT 1 FROM immo.audit_log WHERE tenant_id = $1 AND action = 'analysis.deleted'", t.org)) == 3


@pytest.mark.parametrize("what", ["analysis", "asset", "organization"])
def test_deleting_does_not_reset_the_place_in_the_queue(env: Env, what: str) -> None:
    """N-1: Wer schon dran war, kommt durch Löschen nicht wieder vor die anderen."""
    greedy, patient = env.tenant(), env.tenant()
    first = _request(env, greedy)
    assert str(_claim(env)["id"]) == first["id"]
    path = {"analysis": f"/v1/analyses/{first['id']}", "asset": f"/v1/assets/{first['assetId']}",
            "organization": f"/v1/organizations/{greedy.org}"}[what]
    env.ok(greedy.users["editor" if what == "analysis" else "owner"], "DELETE", path)
    if what == "organization":
        fresh = env.tenant()
        greedy = replace(fresh, users=fresh.users | {"editor": join(env, fresh, greedy.users["editor"])})
    again, waiting = _request(env, greedy), _request(env, patient)
    assert [str(_claim(env)["id"]) for _ in range(2)] == [waiting["id"], again["id"]]


def test_apply_without_openings_or_rooms(env: Env) -> None:
    t = with_analysis(env, env.tenant())
    base, made = t.revision, []
    for include, openings, rooms in (({"openings": False}, 0, 2), ({"rooms": False}, 2, 0),
                                     ({"openings": False, "rooms": False}, 0, 0), ({}, 2, 2)):
        done = _apply(env, t, base, include=include).json()
        level = next(x for x in done["building"]["model"]["levels"] if x["id"] == done["levelId"])
        assert (len(level["walls"]), len(level["openings"]), len(level["spaces"])) == (7, openings, rooms), include
        assert done["rejected"] == []
        base = done["building"]["revision"]
        made.insert(0, done["levelId"])
        assert done["appliedLevelIds"] == made
    assert env.ok(t.users["owner"], "GET", f"/v1/analyses/{t.extra}")["appliedLevelIds"] == made
    for include in ({"walls": False}, {"openings": None}, []):
        assert _apply(env, t, base, include=include).status_code == 422


def test_applied_levels_are_bounded_and_need_success(env: Env) -> None:
    t = with_analysis(env, env.tenant())
    assert _apply(env, t, "veraltet").status_code == 409
    env.db.fetch("UPDATE immo.analyses SET applied_level_ids = (SELECT array_agg('l' || n) FROM generate_series(1, 100) n) "
                 "WHERE id = $1", t.extra)
    levels = _apply(env, t, t.revision).json()["appliedLevelIds"]
    assert len(levels) == 100 and levels[1] == "l1" and levels[-1] == "l99"
