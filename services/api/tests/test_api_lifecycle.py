"""Undo, Wiederherstellen, ausgelagerte Konflikte, Löschung, Export, Aufräumen, Migration 0002."""

from __future__ import annotations

import asyncio
import io
import json
from datetime import timedelta
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import asyncpg  # type: ignore[import-untyped]
from apisupport import Env, Tenant, add_level, announce, objects, picture, ready_asset, send, share_body
from apisupport import with_analysis, with_hint, with_variant
from immo_api import modeling
from immo_api.deletion import sweep
from immo_api.migrate import MIGRATIONS, migrate
from immo_api.storage import FileStore
from immo_model.history import History, Proposal, Revision, accept_proposal, all_conflicts, commit, new_history, restore
from immo_model.model import Building
from immo_model.operations import AddElement, ResolveConflict, SetAttribute

AT = "2027-01-01T00:00:00Z"


def _change(env: Env, t: Tenant, base: str, *ops: Any) -> Any:
    return env.ok(t.users["editor"], "POST", f"/v1/buildings/{t.building}/operations",
                  json={"baseRevision": base, "operations": list(ops)})


def _call(env: Env, t: Tenant, action: str, **body: Any) -> Any:
    return env.call(t.users["editor"], "POST", f"/v1/buildings/{t.building}/{action}", json=body)


def test_undo_redo_and_restore(env: Env) -> None:
    t = env.tenant()
    assert _call(env, t, "undo", baseRevision=t.revision).status_code == 422
    one = _change(env, t, t.revision, add_level("eins"))
    two = _change(env, t, one["revision"], {"op": "SetAttribute", "elementId": "eins", "field": "index", "value": 3})
    undone = _call(env, t, "undo", baseRevision=two["revision"])
    assert undone.status_code == 201 and undone.json()["model"]["levels"] == one["model"]["levels"]
    redone = _call(env, t, "undo", baseRevision=undone.json()["revision"]).json()
    assert redone["model"]["levels"] == two["model"]["levels"]
    stale = _call(env, t, "restore", baseRevision=one["revision"], revisionId=t.revision)
    assert stale.status_code == 409 and stale.json()["currentRevision"] == redone["revision"]
    empty = _call(env, t, "restore", baseRevision=redone["revision"], revisionId=t.revision).json()
    assert empty["model"]["levels"] == []
    assert _call(env, t, "restore", baseRevision=empty["revision"], revisionId="rev_fehlt").status_code == 404
    listed = env.ok(t.users["owner"], "GET", f"/v1/buildings/{t.building}/revisions")["items"]
    assert len(listed) == 6 and listed[-1]["createdBy"] == t.ids["editor"]


def _evict(history: History) -> History:
    """Lagert die Konflikte des Kopfs aus, wie es immo_model an seinen Obergrenzen tut."""
    head = history.head
    snapshot = Building.model_validate(dict(head.snapshot) | {"conflicts": ()})
    revision = Revision.model_validate(dict(head) | {"snapshot": snapshot, "conflicts": head.snapshot.conflicts})
    return History(revisions=(*history.revisions[:-1], revision))


def _with_conflicts(building_id: str) -> History:
    """Verlauf, in dem die Automatik drei Nutzerwerten widerspricht und der Nutzer einen Konflikt annimmt."""
    user: dict[str, Any] = {"author": "user", "user_id": "u1", "at": AT}
    history = new_history(building_id, "Haus")
    element = modeling._operation.validate_python(add_level() | {
        "author": "user", "userId": "u1", "at": AT, "baseRevision": history.head.id})
    assert isinstance(element, AddElement)
    history = commit(history, element)
    meta = {"provenance": {"method": "floorplan_extraction", "createdAt": AT}, "confidence": 0.5}
    base = history.head.id
    proposal = Proposal(id="p1", base_revision=base, author="pipeline", scale="calibrated", operations=tuple(
        SetAttribute.model_validate({"author": "pipeline", "baseRevision": base, "at": AT, "elementId": "lvl1",
                                     "field": field, "value": value, "meta": meta})
        for field, value in (("index", 4), ("elevation", 1200), ("default_height", 2600))))
    history, _ = accept_proposal(history, proposal, user_id="u1", base_revision=base)
    assert len(history.head.snapshot.conflicts) == 3
    first = history.head.snapshot.conflicts[0].id
    history = commit(history, ResolveConflict(conflict_id=first, choice="take_proposed",
                                              base_revision=history.head.id, **user))
    return _evict(history)


def _seed(env: Env, t: Tenant, history: History) -> None:
    """Schreibt einen fertigen Verlauf anstelle des leeren; es gibt noch keine Vorschlags-API."""
    env.db.fetch("DELETE FROM immo.revisions WHERE building_id = $1", t.building)
    previous = None
    for seq, revision in enumerate(history.revisions):
        result = modeling.revision_result(revision, previous)
        env.db.fetch("INSERT INTO immo.revisions VALUES ($1,$2,$3,$4,$5,$6,$7)", t.org, t.building, seq,
                     revision.id, revision.parent_id, result["document"], t.ids["owner"])
        for c in result["conflicts"]:
            env.db.fetch("INSERT INTO immo.conflict_states VALUES ($1,$2,$3,$4,$5,$6,$7)", t.org, t.building,
                         c["id"], seq, c["status"], c["resolution"], c["document"])
        previous = revision
    env.db.fetch("UPDATE immo.buildings SET head_seq = $2, head_revision = $3 WHERE id = $1",
                 t.building, len(history.revisions) - 1, history.head.id)


def test_evicted_conflicts_survive_and_can_be_resolved(env: Env) -> None:
    t = env.tenant()
    history = _with_conflicts(t.building)
    _seed(env, t, history)
    path = f"/v1/buildings/{t.building}"
    owner = t.users["owner"]
    assert env.ok(owner, "GET", path)["model"]["conflicts"] == []
    expected = {c.id: c.status for c in all_conflicts(history).values()}
    first = env.ok(owner, "GET", f"{path}/conflicts?limit=2")
    rest = env.ok(owner, "GET", f"{path}/conflicts?limit=2&cursor={first['nextCursor']}")
    assert {c["id"]: c["status"] for c in first["items"] + rest["items"]} == expected and len(expected) == 3
    open_ids = [c["id"] for c in env.ok(owner, "GET", f"{path}/conflicts?status=open")["items"]]
    assert len(open_ids) == 2
    changed = _change(env, t, history.head.id,
                      {"op": "ResolveConflict", "conflictId": open_ids[0], "choice": "take_proposed"})
    assert [c["status"] for c in changed["model"]["conflicts"]] == ["resolved"]
    assert [c["id"] for c in env.ok(owner, "GET", f"{path}/conflicts?status=open")["items"]] == open_ids[1:]
    again = _call(env, t, "operations", baseRevision=changed["revision"], operations=[
        {"op": "ResolveConflict", "conflictId": open_ids[0], "choice": "keep_existing"}])
    assert again.status_code == 422
    # Undo öffnet den Konflikt wieder, obwohl er im Zielstand nur ausgelagert vorkommt
    undone = _call(env, t, "undo", baseRevision=changed["revision"])
    assert undone.status_code == 201, undone.text
    assert [c["id"] for c in env.ok(owner, "GET", f"{path}/conflicts?status=open")["items"]] == open_ids


def test_restore_equals_restore_with_full_history(env: Env) -> None:
    """Der verkürzte Verlauf der API liefert für jedes Ziel dasselbe wie immo_model mit dem ganzen Verlauf."""
    t = env.tenant()
    history = _with_conflicts(t.building)
    _seed(env, t, history)
    reached = [r.id for r in history.revisions]
    for target in (*reached, *reversed(reached)):
        base = history.head.id
        response = _call(env, t, "restore", baseRevision=base, revisionId=target)
        assert response.status_code == 201, response.text
        document = env.db.fetch("SELECT document FROM immo.revisions WHERE building_id = $1 AND id = $2",
                                t.building, response.json()["revision"])[0]["document"]
        stored = Revision.model_validate_json(document)
        (operation,) = stored.operations
        full = restore(history, target, base_revision=base, user_id=t.ids["editor"], at=operation.at).head
        assert stored.snapshot == full.snapshot
        assert {c.id: c for c in stored.conflicts} == {c.id: c for c in full.conflicts}
        history = History(revisions=(*history.revisions, stored))
        assert {c["id"]: c["status"] for c in env.ok(
            t.users["owner"], "GET", f"/v1/buildings/{t.building}/conflicts")["items"]
                } == {c.id: c.status for c in all_conflicts(history).values()}


def _rows(env: Env, org: str) -> dict[str, int]:
    """Zeilen des Mandanten in jeder Tabelle mit tenant_id; neue Tabellen sind automatisch dabei."""
    tables = [r[0] for r in env.db.fetch(
        "SELECT table_name FROM information_schema.columns WHERE table_schema = 'immo' AND column_name = 'tenant_id'")]
    assert len(tables) == 18
    counts = {name: env.db.fetch(f"SELECT count(*) FROM immo.{name} WHERE tenant_id = $1", org)[0][0]
              for name in tables}
    return {name: n for name, n in counts.items() if n}


def _sweep(env: Env) -> None:
    assert env.client.portal is not None
    state = env.app.state

    async def run() -> None:
        await sweep(state.pool, state.store, state.settings, age_s=0)

    env.client.portal.call(run)


def _filled(env: Env) -> Tenant:
    t = env.tenant()
    v = with_variant(env, t)
    items = ({"kind": "plan_svg", "buildingId": t.building, "levelId": "lvl1"},
             {"kind": "model_glb", "buildingId": t.building, "variantId": v.extra})
    env.ok(t.users["owner"], "POST", f"/v1/projects/{t.project}/shares", json=share_body(t, *items))
    _seed(env, t, _with_conflicts(t.building))
    with_analysis(env, t)
    with_hint(env, t)
    created = announce(env, t.users["owner"], t.project, picture()).json()  # hochgeladen, nicht geprüft
    assert send(env, created["uploadUrl"], picture()).status_code == 204
    announce(env, t.users["owner"], t.project, picture())  # nie hochgeladen
    assert len(objects(env, t.org)) == 5
    return t


def test_project_deletion_removes_rows_and_objects(env: Env) -> None:
    t, other = _filled(env), _filled(env)
    _sweep(env)
    before = _rows(env, other.org), len(objects(env, other.org))
    env.ok(t.users["owner"], "DELETE", f"/v1/projects/{t.project}")
    assert objects(env, t.org) == []
    _sweep(env)
    assert _rows(env, t.org) == {"organizations": 1, "memberships": 3, "deletion_journal": 3,
                                 "audit_log": _rows(env, t.org)["audit_log"]}
    assert (_rows(env, other.org), len(objects(env, other.org))) == before
    journal = env.db.fetch("SELECT kind, object_id::text FROM immo.deletion_journal "
                           "WHERE tenant_id = $1 AND kind <> 'member'", t.org)
    assert [tuple(r) for r in journal] == [("project", t.project)]
    assert env.call(t.users["owner"], "DELETE", f"/v1/projects/{t.project}").status_code == 404


def test_organization_deletion_removes_everything_but_audit_and_journal(env: Env) -> None:
    t, other = _filled(env), _filled(env)
    _sweep(env)
    before = _rows(env, other.org), len(objects(env, other.org))
    env.ok(t.users["owner"], "DELETE", f"/v1/organizations/{t.org}")
    _sweep(env)
    assert set(_rows(env, t.org)) == {"audit_log", "deletion_journal"} and objects(env, t.org) == []
    assert (_rows(env, other.org), len(objects(env, other.org))) == before
    assert env.ok(t.users["owner"], "GET", "/v1/me")["organizations"] == []
    text = json.dumps([str(dict(r)) for table in ("audit_log", "deletion_journal") for r in env.db.fetch(
        f"SELECT * FROM immo.{table} WHERE tenant_id = $1", t.org)])
    assert "Geheim" not in text


def test_building_and_asset_deletion(env: Env) -> None:
    t = _filled(env)
    env.ok(t.users["owner"], "DELETE", f"/v1/buildings/{t.building}")
    assert not {"buildings", "revisions", "conflict_states", "variants", "shares", "share_items"} & set(_rows(env, t.org))
    for asset in env.ok(t.users["owner"], "GET", f"/v1/projects/{t.project}/assets")["items"]:
        env.ok(t.users["owner"], "DELETE", f"/v1/assets/{asset['id']}")
    assert "assets" not in _rows(env, t.org) and objects(env, t.org) == []


def test_failed_object_deletion_is_retried(env: Env, monkeypatch: Any) -> None:
    t = _filled(env)

    async def broken(_: Any, keys: Any) -> list[str]:
        return list(keys)

    monkeypatch.setattr(FileStore, "delete", broken)
    env.ok(t.users["owner"], "DELETE", f"/v1/projects/{t.project}")
    monkeypatch.undo()
    assert len(objects(env, t.org)) == 5
    _sweep(env)
    assert objects(env, t.org) == [] and "object_deletions" not in _rows(env, t.org)


def test_sweep_expires_unfinished_uploads_only(env: Env) -> None:
    t = _filled(env)
    _sweep(env)
    assert _rows(env, t.org)["assets"] == 3  # noch keine Stunde alt
    env.db.fetch("UPDATE immo.assets SET created_at = now() - $2::interval WHERE tenant_id = $1",
                 t.org, timedelta(hours=2))
    _sweep(env)
    assert [a["status"] for a in env.ok(t.users["owner"], "GET", f"/v1/projects/{t.project}/assets")["items"]
            ] == ["ready"]
    assert {p.parent.name for p in objects(env, t.org)} == {"original", "preview", "shared"}


def test_one_undeletable_object_does_not_block_the_others(env: Env, monkeypatch: Any, caplog: Any) -> None:
    t = _filled(env)
    stuck = objects(env, t.org)[0]
    unlink = Path.unlink

    def failing(path: Path, missing_ok: bool = False) -> None:
        if path == stuck:
            raise OSError("Datenträger")
        unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", failing)
    env.ok(t.users["owner"], "DELETE", f"/v1/projects/{t.project}")
    assert objects(env, t.org) == [stuck]
    _sweep(env)
    assert _rows(env, t.org)["object_deletions"] == 1
    assert "1 Objekte lassen sich nicht löschen" in caplog.text and str(stuck.name) not in caplog.text
    monkeypatch.undo()
    _sweep(env)
    assert objects(env, t.org) == [] and "object_deletions" not in _rows(env, t.org)


def test_export_contains_everything_of_the_tenant_and_nothing_else(env: Env) -> None:
    t, other = _filled(env), _filled(env)
    response = env.call(t.users["owner"], "GET", f"/v1/organizations/{t.org}/export")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    with ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.testzip() is None
        files = {name: archive.read(name) for name in archive.namelist()}
    assert len(files) == len(set(files))
    expected = {"about.json", "organization.json", "members.json", "projects.json", "buildings.json", "assets.json", "hints.json",
                "variants.json", "analyses.json", "shares.json", "share_items.json", "missing.json"}
    for r in env.db.fetch("SELECT building_id, seq, id FROM immo.revisions WHERE tenant_id = $1", t.org):
        name = f"buildings/{r['building_id']}/revisions/{r['seq']:06d}.json"
        expected.add(name)
        Revision.model_validate_json(json.dumps(json.loads(files[name])["revision"]))
        assert json.loads(files[name])["revision"]["id"] == r["id"]
    for r in env.db.fetch("SELECT * FROM immo.assets WHERE tenant_id = $1 AND status = 'ready'", t.org):
        for part in ("original", "preview"):
            name = f"assets/{r['id']}/{part}.png"
            expected.add(name)
            assert files[name] == (env.settings.storage_root / r[f"{part}_key"]).read_bytes()
    for r in env.db.fetch("SELECT id, document FROM immo.variants WHERE tenant_id = $1", t.org):
        expected.add(f"variants/{r['id']}.json")
        assert files[f"variants/{r['id']}.json"].decode() == r["document"]
    for r in env.db.fetch("SELECT * FROM immo.variant_revisions WHERE tenant_id = $1", t.org):
        name = f"variants/{r['variant_id']}/revisions/{r['revision']:06d}.json"
        expected.add(name)
        kept = json.loads(files[name])
        assert kept["variant"] == json.loads(r["document"]) and kept["createdBy"] == str(r["created_by"])
    for r in env.db.fetch("SELECT id, result FROM immo.analyses WHERE tenant_id = $1", t.org):
        expected.add(f"analyses/{r['id']}.json")
        assert files[f"analyses/{r['id']}.json"].decode() == r["result"]
    for r in env.db.fetch("SELECT id, kind, object_key FROM immo.share_items WHERE tenant_id = $1", t.org):
        name = f"shares/{r['id']}.{r['kind'][-3:]}"
        expected.add(name)
        assert files[name] == (env.settings.storage_root / r["object_key"]).read_bytes()
    assert set(files) == expected and len(expected) == 23 and json.loads(files["missing.json"]) == []
    assert {m["user_id"] for m in json.loads(files["members.json"])} == set(t.ids.values())
    assert [p["id"] for p in json.loads(files["projects.json"])] == [t.project]
    assert len(json.loads(files["assets.json"])) == 3
    assert [h["candidates"] for h in json.loads(files["hints.json"])] == [["w0"]]
    everything = b"\n".join(files.values()).decode("utf-8", "replace")
    number = other.users["owner"].split("-")[1]
    for foreign in (other.org, other.project, other.building, *other.ids.values(), f"Geheim-Org {number}\""):
        assert foreign not in everything
    assert "_key" not in everything and "token" not in everything and env.settings.issuer not in everything  # weder Speicherpfade noch Konten


def test_export_names_missing_objects(env: Env) -> None:
    t = env.tenant()
    asset = ready_asset(env, t)
    next(p for p in objects(env, t.org) if p.parent.name == "original").unlink()
    response = env.call(t.users["owner"], "GET", f"/v1/organizations/{t.org}/export")
    with ZipFile(io.BytesIO(response.content)) as archive:
        assert json.loads(archive.read("missing.json")) == [f"assets/{asset['id']}/original.png"]


def test_export_stops_when_owner_is_removed(env: Env) -> None:
    from immo_api.export import _zip
    from immo_api.problems import Problem

    t = _filled(env)
    assert env.client.portal is not None

    class Request:
        app = env.app

    async def run() -> str:
        stream = _zip(Request(), t.ids["owner"], t.org)  # type: ignore[arg-type]
        await anext(stream)
        await asyncio.to_thread(env.db.fetch, "UPDATE immo.memberships SET role = 'editor' WHERE user_id = $1",
                                t.ids["owner"])
        try:
            await anext(stream)
        except Problem as problem:
            return str(problem.status)
        return "weiter"

    assert env.client.portal.call(run) == "403"


def test_migration_0002_on_filled_database(env: Env, tmp_path: Any) -> None:
    """Bestand aus 0001 erhält Byte-Zähler und Konfliktstände."""
    history = _with_conflicts("b1")

    async def run() -> None:
        admin = await asyncpg.connect(**env.db.params("postgres"))
        await admin.execute("CREATE DATABASE altbestand OWNER immo_owner")
        old = tmp_path / "0001_core.sql"
        old.write_bytes((MIGRATIONS / "0001_core.sql").read_bytes())
        owner = await asyncpg.connect(**env.db.params("immo_owner", "altbestand"))
        super_ = await asyncpg.connect(**env.db.params("postgres", "altbestand"))
        try:
            assert await migrate(owner, tmp_path) == ["0001_core.sql"]
            user = await super_.fetchval("INSERT INTO immo.users (issuer, subject) VALUES ('i','s') RETURNING id")
            tenant = await super_.fetchval("INSERT INTO immo.organizations (tenant_id, name, created_by) "
                                           "VALUES (gen_random_uuid(), 'o', $1) RETURNING tenant_id", user)
            project = await super_.fetchval(
                "INSERT INTO immo.projects (tenant_id, name) VALUES ($1, 'p') RETURNING id", tenant)
            building = await super_.fetchval(
                "INSERT INTO immo.buildings (id, tenant_id, project_id, name, head_seq, head_revision) "
                "VALUES (gen_random_uuid(), $1, $2, 'b', 0, 'r') RETURNING id", tenant, project)
            for seq, r in enumerate(history.revisions):
                await super_.execute("INSERT INTO immo.revisions VALUES ($1,$2,$3,$4,$5,$6,$7)", tenant, building,
                                     seq, r.id, r.parent_id, r.model_dump_json(by_alias=True), user)
            assert await migrate(owner) == ["0002_platform.sql", "0003_design_shares.sql", "0004_analyses.sql",
                                            "0005_history.sql", "0006_hints.sql", "0007_backup.sql"]
            size = sum(len(r.model_dump_json(by_alias=True).encode()) for r in history.revisions)
            conflicts = await super_.fetch("SELECT DISTINCT ON (id) id, status, document FROM immo.conflict_states "
                                           "ORDER BY id, seq DESC")
            assert {c["id"]: c["status"] for c in conflicts} == {
                c.id: c.status for c in all_conflicts(history).values()}
            assert await super_.fetchval("SELECT bytes FROM immo.buildings") > size
            forced = await super_.fetchval("SELECT bool_and(relforcerowsecurity) FROM pg_class "
                                           "WHERE relnamespace = 'immo'::regnamespace AND relkind = 'r'")
            assert forced is True
        finally:
            await owner.close()
            await super_.close()
            await admin.execute("DROP DATABASE altbestand")
            await admin.close()

    asyncio.run(run())
