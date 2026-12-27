"""Echte Backup-Dateien und Wiederherstellungen über das Kommandozeilenwerkzeug (P-01).

Jeder Test hat eine eigene Datenbank, Dateiablage, Journaldatei und ein eigenes Backup-Ziel. Daten entstehen,
verschwinden und werden geprüft über die API; Backup und Wiederherstellung laufen als eigener Prozess.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from itertools import count
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import asyncpg  # type: ignore[import-untyped]
import pytest
from apisupport import (
    Database, Env, Tenant, make_settings, objects, picture, ready_asset, room_operations, share_body, with_analysis,
    with_hint, with_variant,
)
from fastapi.testclient import TestClient
from immo_api.app import create_app
from immo_api.archive import Reader, Writer
from immo_api.config import Settings
from immo_api.deletion import sweep
from immo_api.journal import JournalError
from immo_api.migrate import migrate
from test_api_analyses import _apply, _calibrate, deleted_area
from test_api_design import FLOOR, SOFA, WALL, _ops

LAMP = {"type": "AddLight", "id": "l1", "spaceId": "s1", "itemId": "ceiling-lamp-m", "pose": {"x": 2500, "y": 1000}}
_numbers, _names = count(1000), count()


def _run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


@dataclass
class World:
    db: Database
    settings: Settings
    key: Any
    folder: Path
    keys: Path

    @contextmanager
    def api(self) -> Iterator[Env]:
        app = create_app(self.settings)
        with TestClient(app, raise_server_exceptions=False) as client:
            yield Env(client, app, self.db, self.settings, self.key, _numbers)

    def environment(self) -> dict[str, str]:
        return {"PATH": os.environ["PATH"], "PYTHONPATH": os.pathsep.join(p for p in sys.path if p),
                "PYTHONDONTWRITEBYTECODE": "1", "IMMO_ADMIN_DATABASE_URL": self.db.url("postgres"),
                "IMMO_STORAGE_ROOT": str(self.settings.storage_root), "IMMO_JOURNAL_FILE": str(self.settings.journal_file),
                "IMMO_JOURNAL_KEY_FILE": str(self.keys / "journal"), "IMMO_BACKUP_KEY_FILE": str(self.keys / "backup"),
                "IMMO_BACKUP_DIR": str(self.folder)}

    def start(self, *arguments: str, before: str = "") -> subprocess.Popen[str]:
        code = f"import immo_api.restoring as r, immo_api.backups as b, os, signal, time, pathlib\n{before}\n" \
               "from immo_api.backup import main\nmain()"
        return subprocess.Popen([sys.executable, "-B", "-c", code, *arguments], env=self.environment(), text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def cli(self, *arguments: str, code: int = 0, before: str = "") -> str:
        child = self.start(*arguments, before=before)
        out, _ = child.communicate(timeout=60)
        assert child.returncode == code, out
        return out

    def backup(self) -> Path:
        known = set(self.files())
        self.cli("create")
        (new,) = set(self.files()) - known
        return new

    def files(self) -> list[Path]:
        return sorted(self.folder.glob("immo-*.immobak"))

    def identity(self, file: Path) -> str:
        with Reader(file, (self.keys / "backup").read_bytes()) as reader:
            return str(reader.head["id"])

    def restore(self, file: Path, *arguments: str, code: int = 0) -> str:
        return self.cli("restore", str(file), "--confirm", self.identity(file), *arguments, code=code)

    def lose_database(self) -> None:
        Database(self.db.host, "postgres").fetch(f"DROP DATABASE {self.db.name} WITH (FORCE)")

    def databases(self) -> set[str]:
        return {r[0] for r in Database(self.db.host, "postgres").fetch(
            "SELECT datname FROM pg_database WHERE starts_with(datname, $1)", self.db.name)}

    def fingerprint(self) -> Any:
        """Zeilen, Dateien und Journal des Bestands."""
        rows = {t: self.db.fetch(f"SELECT md5(coalesce(string_agg(t::text, '|' ORDER BY t::text), '')) FROM immo.{t} t")[0][0]
                for t in ("organizations", "memberships", "projects", "buildings", "revisions", "conflict_states", "variants",
                          "variant_revisions", "assets", "audit_log", "deletion_journal", "shares", "object_deletions")}
        root = self.settings.storage_root
        return (rows, {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()},
                self.settings.journal_file.read_bytes() if self.settings.journal_file.exists() else b"",
                self.databases(), self.db.fetch("SELECT datconnlimit FROM pg_database WHERE datname = current_database()"))


@pytest.fixture
def world(database: Database, tmp_path: Path) -> Iterator[World]:
    db = Database(database.host, f"welt{next(_names)}")

    async def setup() -> None:
        admin = await asyncpg.connect(**db.params("postgres", "postgres"))
        await admin.execute(f"CREATE DATABASE {db.name} OWNER immo_owner")
        await admin.close()
        owner = await asyncpg.connect(**db.params("immo_owner"))
        await migrate(owner)
        await owner.close()

    _run(setup())
    settings, key = make_settings(db.url("immo_app"))
    keys = tmp_path / "keys"
    keys.mkdir()
    for name, value in (("journal", settings.journal_key), ("backup", secrets.token_bytes(32))):
        (keys / name).write_bytes(value)
        (keys / name).chmod(0o600)
    w = World(db, settings, key, tmp_path / "backups", keys)
    yield w

    names = w.databases()

    async def drop() -> None:
        admin = await asyncpg.connect(**db.params("postgres", "postgres"))
        for name in names:
            await admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        await admin.close()

    _run(drop())
    shutil.rmtree(settings.storage_root)
    shutil.rmtree(settings.journal_file.parent)


def furnished(env: Env) -> Tenant:
    """Raum mit Möbel, Leuchte, zwei Oberflächen; ein Original samt Quelle im Modell."""
    t = with_variant(env, env.tenant())
    done = _ops(env, t, 0, SOFA, LAMP, FLOOR, WALL)
    assert done.status_code == 200, done.text
    return t


def operate(env: Env, t: Tenant, *operations: dict[str, Any], role: str = "owner") -> Tenant:
    changed = env.ok(t.users[role], "POST", f"/v1/buildings/{t.building}/operations",
                     json={"baseRevision": t.revision, "operations": list(operations)})
    return replace(t, revision=changed["revision"])


def model(env: Env, t: Tenant) -> Any:
    return env.ok(t.users["owner"], "GET", f"/v1/buildings/{t.building}")


def element_ids(env: Env, t: Tenant) -> set[str]:
    return {x["id"] for level in model(env, t)["model"]["levels"] for name in
            ("nodes", "walls", "openings", "spaces", "materials") for x in level[name]}


def rooms(env: Env, t: Tenant) -> Any:
    return env.ok(t.users["owner"], "GET", f"/v1/variants/{t.extra}")["variant"]["rooms"]


def content(env: Env, t: Tenant) -> Any:
    """Alles, was die API zu diesem Mandanten zeigt."""
    owner = t.users["owner"]
    return [env.ok(owner, "GET", path) for path in (
        "/v1/me", f"/v1/organizations/{t.org}/members", f"/v1/organizations/{t.org}/projects",
        f"/v1/projects/{t.project}/buildings", f"/v1/buildings/{t.building}", f"/v1/buildings/{t.building}/revisions",
        f"/v1/variants/{t.extra}", f"/v1/variants/{t.extra}/revisions", f"/v1/projects/{t.project}/assets")]


def status(env: Env, t: Tenant, path: str) -> int:
    return int(env.call(t.users["owner"], "GET", path).status_code)


# --- 1, 2, 19: vollständig sichern und wiederherstellen


def test_complete_backup_and_restore(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
        asset = ready_asset(env, t)["id"]
        share = env.ok(t.users["owner"], "POST", f"/v1/projects/{t.project}/shares", json=share_body(t))
        before = content(env, t)
        original = env.call(t.users["owner"], "GET", f"/v1/assets/{asset}/original").content
    file = world.backup()
    assert file.stat().st_mode & 0o777 == 0o600 and world.folder.stat().st_mode & 0o777 == 0o700
    raw = file.read_bytes()
    assert b"Geheim" not in raw and original[:64] not in raw and world.settings.journal_key not in raw
    with world.api() as env:  # später Verändertes
        t2 = operate(env, t, {"op": "SetAttribute", "elementId": "s1", "field": "name", "value": "Später"})
        later = env.ok(t.users["owner"], "POST", f"/v1/organizations/{t.org}/projects", json={"name": "Später"})["id"]
        assert t2.revision != t.revision

    plan = world.cli("restore", file.name)
    assert "Trockenlauf erfolgreich" in plan and "1 Projekte" in plan and world.databases() == {world.db.name}
    out = world.restore(file)
    assert "Wiederhergestellt" in out and "Bisheriger Stand gesichert" in out and len(world.files()) == 2
    assert world.databases() == {world.db.name}
    with world.api() as env:
        assert content(env, t) == before
        assert env.call(t.users["owner"], "GET", f"/v1/assets/{asset}/original").content == original
        assert status(env, t, f"/v1/projects/{later}/buildings") == 404
        # Freigaben enden, Weiterarbeiten geht
        assert env.client.get("/v1/shared", headers={"X-Share-Token": share["token"]}).status_code == 404
        assert env.ok(t.users["owner"], "GET", f"/v1/projects/{t.project}/shares")["items"] == []
        assert _ops(env, t, 1, {"type": "RemoveLight", "id": "l1"}).status_code == 200
        operate(env, t, {"op": "SetAttribute", "elementId": "s1", "field": "name", "value": "Weiter"})
        ready_asset(env, t, picture(size=(310, 210)))
    # Zurück geht es mit dem Sicherungs-Backup
    world.restore(world.files()[1])
    with world.api() as env:
        assert status(env, t, f"/v1/projects/{later}/buildings") == 200
        assert model(env, t)["revision"] == t2.revision
        assert "l1" not in json.dumps(rooms(env, t))  # nach dem Sichern gelöscht


def test_fresh_machine(world: World) -> None:
    """Datenbank und Ablage verloren, Journal und Backup vorhanden."""
    with world.api() as env:
        t = furnished(env)
        asset = ready_asset(env, t)["id"]
    file = world.backup()
    with world.api() as env:
        env.ok(t.users["owner"], "DELETE", f"/v1/assets/{asset}")
    world.lose_database()
    shutil.rmtree(world.settings.storage_root)
    world.settings.storage_root.mkdir()
    out = world.restore(file)
    assert f"asset:{asset}" in out
    with world.api() as env:
        assert rooms(env, t) and status(env, t, f"/v1/assets/{asset}") == 404
        assert objects(env, t.org) == []


# --- 3 bis 9, 20: Gelöschtes bleibt gelöscht


def test_deleted_before_the_backup(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
        gone = env.ok(t.users["owner"], "POST", f"/v1/organizations/{t.org}/projects", json={"name": "Weg"})["id"]
        env.ok(t.users["owner"], "DELETE", f"/v1/projects/{gone}")
    file = world.backup()
    assert gone not in world.restore(file)
    with world.api() as env:
        assert status(env, t, f"/v1/projects/{gone}/buildings") == 404 and rooms(env, t)


def _delete_project(env: Env, t: Tenant, asset: str) -> None:
    env.ok(t.users["owner"], "DELETE", f"/v1/projects/{t.project}")


def _delete_building(env: Env, t: Tenant, asset: str) -> None:
    env.ok(t.users["owner"], "DELETE", f"/v1/buildings/{t.building}")


def _delete_variant(env: Env, t: Tenant, asset: str) -> None:
    env.ok(t.users["owner"], "DELETE", f"/v1/variants/{t.extra}")


def _delete_original(env: Env, t: Tenant, asset: str) -> None:
    env.ok(t.users["owner"], "DELETE", f"/v1/assets/{asset}")


def _delete_organization(env: Env, t: Tenant, asset: str) -> None:
    env.ok(t.users["owner"], "DELETE", f"/v1/organizations/{t.org}")


@pytest.mark.parametrize("remove,name,path", [
    (_delete_project, "project:{t.project}", "/v1/projects/{t.project}/buildings"),
    (_delete_building, "building:{t.building}", "/v1/buildings/{t.building}"),
    (_delete_variant, "variant:{t.extra}", "/v1/variants/{t.extra}"),
    (_delete_original, "asset:{asset}", "/v1/assets/{asset}"),
    (_delete_organization, "organization:{t.org}", "/v1/organizations/{t.org}/projects")],
    ids=["project", "building", "variant", "original", "organization"])
def test_deleted_after_the_backup_stays_deleted(world: World, remove: Any, name: str, path: str) -> None:
    with world.api() as env:
        t, other = furnished(env), furnished(env)
        asset = ready_asset(env, t)["id"]
    file = world.backup()
    name, path = name.format(t=t, asset=asset), path.format(t=t, asset=asset)
    with world.api() as env:
        assert status(env, t, path) == 200
        remove(env, t, asset)
        kept = content(env, other)
    for _ in range(2):  # auch die zweite Wiederherstellung holt nichts zurück
        assert name in world.restore(file)
        with world.api() as env:
            assert status(env, t, path) == 404
            assert content(env, other) == kept
            if name.startswith(("asset", "project", "organization")):
                assert objects(env, t.org) == []
    kind, _, object_id = name.partition(":")
    (entry,) = [e for e in _journal(world) if (e["kind"], e["object"]) == (kind, object_id)]
    assert entry["event"] == "deleted" and entry["actor"] == t.ids["owner"] and entry["at"]


def _journal(world: World) -> list[dict[str, Any]]:
    return [json.loads(line) for line in world.settings.journal_file.read_text().splitlines()]


def test_deleted_model_objects_stay_deleted(world: World) -> None:
    """Element, Etage und Quelle; mit Löschvermerk, Person und Verlauf, auch nach weiteren Wiederherstellungen."""
    with world.api() as env:
        t = furnished(env)
        t = operate(env, t, *_second_level(), {"op": "AddSource", "source": {"id": "q1", "kind": "document"}})
        revisions = env.ok(t.users["owner"], "GET", f"/v1/buildings/{t.building}/revisions")["items"]
    file = world.backup()
    with world.api() as env:
        later = operate(env, t, {"op": "DeleteElement", "elementId": "o1"}, role="editor")
        later = operate(env, later, {"op": "DeleteElement", "elementId": "s1"}, {"op": "DeleteElement", "elementId": "w3"})
        operate(env, later, {"op": "DeleteLevel", "levelId": "lvl2", "confirmSupersede": True}, {"op": "DeleteSource", "sourceId": "q1"})
        expected = element_ids(env, t)
    for _ in range(2):
        out = world.restore(file)
        for name in ("element:{}/o1", "element:{}/s1", "element:{}/w3", "level:{}/lvl2", "source:{}/q1"):
            assert name.format(t.building) in out
        with world.api() as env:
            now = model(env, t)["model"]
            assert element_ids(env, t) == expected and [x["id"] for x in now["levels"]] == ["lvl1"]
            assert [(s["id"], s["status"]) for s in now["sources"]] == [("q1", "deleted")]
            marks = {d["elementId"]: d for d in now["deletions"]}
            assert marks.keys() == {"o1", "s1", "w3"} and all(d["sightings"] for d in marks.values())
            assert (marks["o1"]["userId"], marks["w3"]["userId"]) == (t.ids["editor"], t.ids["owner"])
            seen = env.ok(t.users["owner"], "GET", f"/v1/buildings/{t.building}/revisions")["items"]
            assert seen[:len(revisions)] == revisions and len(seen) == len(revisions) + 1


def _second_level() -> list[dict[str, Any]]:
    level = room_operations()[0]
    text = json.dumps(level).replace("lvl1", "lvl2")
    second = json.loads(text)
    second["element"]["index"]["value"], second["element"]["elevation"]["value"] = 1, 2800
    return [second]


def test_deleted_furniture_stays_deleted(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
    file = world.backup()
    clear = {k: v for k, v in WALL.items() if k != "materialId"} | {"type": "ClearSurface"}
    with world.api() as env:
        assert _ops(env, t, 1, {"type": "RemoveFurniture", "id": "f1"}).status_code == 200
        assert _ops(env, t, 2, {"type": "RemoveLight", "id": "l1"}, clear).status_code == 200
    out = world.restore(file)
    assert f"item:{t.extra}/f1" in out and f"item:{t.extra}/l1" in out and f"surface:{t.extra}/s1:wall:w0:left" in out
    with world.api() as env:
        room = rooms(env, t)["s1"]
        assert room["furniture"] == [] == room["lights"] and [s["target"]["surface"] for s in room["surfaces"]] == ["floor"]
        view = env.ok(t.users["owner"], "GET", f"/v1/variants/{t.extra}")
        assert view["variant"]["revision"] == 2 and view["report"]["valid"] and not view["report"]["stale"]


def test_reused_ids_and_backups_in_between(world: World) -> None:
    """Dieselbe ID für ein neues Möbel holt das gelöschte nicht zurück (QA 2), auch in einer einzigen Anfrage."""
    other = SOFA | {"itemId": "armchair-m"}
    with world.api() as env:
        t = furnished(env)
    old = world.backup()
    remove = {"type": "RemoveFurniture", "id": "f1"}
    with world.api() as env:
        done = _ops(env, t, 1, remove, other, {"type": "RemoveLight", "id": "l1"})
        assert done.status_code == 200, done.text
        assert _ops(env, t, 2, LAMP).status_code == 200
        now = rooms(env, t)
    between = world.backup()
    assert f"item:{t.extra}/f1" in world.restore(old)
    with world.api() as env:
        assert not rooms(env, t)["s1"]["furniture"] and not rooms(env, t)["s1"]["lights"]
    assert "nicht wiederhergestellt" not in world.restore(between)  # die neuen gehören zu diesem Stand
    with world.api() as env:
        assert rooms(env, t) == now
        assert _ops(env, t, 3, remove).status_code == 200
    assert f"item:{t.extra}/f1" in world.restore(between)


def test_settled_hint_stays_settled(world: World) -> None:
    with world.api() as env:
        t = with_hint(env, env.tenant())
    file = world.backup()
    with world.api() as env:
        env.ok(t.users["editor"], "DELETE", f"/v1/buildings/{t.building}/hints/{t.extra}")
    assert f"hint:{t.extra}" in world.restore(file)
    assert world.db.fetch("SELECT * FROM immo.hints") == []


def test_undone_deletions_are_no_deletions(world: World) -> None:
    """Was danach ausdrücklich zurückgeholt wurde, darf eine Wiederherstellung nicht löschen; Redo löscht wieder."""
    with world.api() as env:
        t = furnished(env)
    file = world.backup()

    def undo(env: Env, revision: str) -> str:
        return str(env.ok(t.users["owner"], "POST", f"/v1/buildings/{t.building}/undo",
                          json={"baseRevision": revision})["revision"])

    with world.api() as env:
        assert _ops(env, t, 1, {"type": "RemoveFurniture", "id": "f1"}).status_code == 200
        env.ok(t.users["owner"], "POST", f"/v1/variants/{t.extra}/undo", json={"baseRevision": 2})
        first = undo(env, operate(env, t, {"op": "DeleteElement", "elementId": "o1"}).revision)
    assert "nicht wiederhergestellt" not in world.restore(file)
    with world.api() as env:
        assert "o1" in element_ids(env, t) and rooms(env, t)["s1"]["furniture"]
        assert model(env, t)["revision"] != first
        head = undo(env, undo(env, operate(env, replace(t, revision=model(env, t)["revision"]), {
            "op": "DeleteElement", "elementId": "o1"}).revision))  # zurück und wieder vor
        assert "o1" not in element_ids(env, t) and head
    assert f"element:{t.building}/o1" in world.restore(file)
    with world.api() as env:
        assert "o1" not in element_ids(env, t)


def test_split_wall_is_no_deletion_but_a_deleted_part_is_reported(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
    file = world.backup()
    split = {"op": "SplitWall", "wallId": "w1", "nodeId": "n9", "position": {"x": 5000, "y": 1000},
             "newWallIds": ["w1a", "w1b"]}
    with world.api() as env:
        t2 = operate(env, t, {"op": "DeleteElement", "elementId": "s1"})
        t2 = operate(env, t2, split)
    assert f"element:{t.building}/w1" not in world.restore(file)
    with world.api() as env:
        assert "w1" in element_ids(env, t) and "s1" not in element_ids(env, t)
        t2 = operate(env, replace(t, revision=model(env, t)["revision"]), split | {"newWallIds": ["w1c", "w1d"], "nodeId": "n8"})
        operate(env, t2, {"op": "DeleteElement", "elementId": "w1d"})
    before = world.fingerprint()
    out = world.restore(file, code=1)  # w1 im Backup enthält das gelöschte Teil noch
    assert f"element:{t.building}/w1d" in out and "anders geteilt" in out
    assert world.fingerprint()[:2] == before[:2]
    assert f"element:{t.building}/w1d" in world.restore(file, "--revive", f"element:{t.building}/w1d")


def test_removed_members_and_roles_stay_as_decided(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
    file = world.backup()
    with world.api() as env:
        env.ok(t.users["owner"], "DELETE", f"/v1/organizations/{t.org}/members/{t.ids['viewer']}")
        env.ok(t.users["owner"], "PUT", f"/v1/organizations/{t.org}/members/{t.ids['editor']}", json={"role": "viewer"})
    assert f"member:{t.ids['viewer']}" in world.restore(file)
    with world.api() as env:
        members = env.ok(t.users["owner"], "GET", f"/v1/organizations/{t.org}/members")["items"]
        assert {m["userId"]: m["role"] for m in members} == {t.ids["owner"]: "owner", t.ids["editor"]: "viewer"}


def test_a_person_in_two_organizations(world: World) -> None:
    """Ein späteres Ereignis in der einen Organisation hebt den Entzug in der anderen nicht auf (Security H1)."""
    with world.api() as env:
        a, b = env.tenant(), env.tenant()
        for role in ("editor", "viewer"):
            env.ok(b.users["owner"], "PUT", f"/v1/organizations/{b.org}/members/{a.ids[role]}", json={"role": "viewer"})
    file = world.backup()
    with world.api() as env:
        env.ok(a.users["owner"], "DELETE", f"/v1/organizations/{a.org}/members/{a.ids['editor']}")
        env.ok(a.users["owner"], "PUT", f"/v1/organizations/{a.org}/members/{a.ids['owner']}", json={"role": "owner"})
        env.ok(a.users["owner"], "DELETE", f"/v1/organizations/{a.org}/members/{a.ids['viewer']}")
        for role in ("editor", "viewer"):
            env.ok(b.users["owner"], "PUT", f"/v1/organizations/{b.org}/members/{a.ids[role]}", json={"role": "editor"})
    assert f"member:{a.ids['editor']}/{a.org}" in world.restore(file)
    with world.api() as env:
        members = env.ok(a.users["owner"], "GET", f"/v1/organizations/{a.org}/members")["items"]
        assert {m["userId"]: m["role"] for m in members} == {a.ids["owner"]: "owner"}
        assert {m["userId"]: m["role"] for m in env.ok(
            b.users["owner"], "GET", f"/v1/organizations/{b.org}/members")["items"]}[a.ids["editor"]] == "editor"


def _split(env: Env, t: Tenant, *then: dict[str, Any]) -> Tenant:
    """w1 in w1a und w1b; ohne Raum, dessen Fläche sonst daran hinge."""
    return operate(env, t, {"op": "SplitWall", "wallId": "w1", "nodeId": "n9", "position": {"x": 5000, "y": 1000},
                            "newWallIds": ["w1a", "w1b"]}, *then)


def test_split_and_delete_in_one_request(world: World) -> None:
    with world.api() as env:
        t = operate(env, furnished(env), {"op": "DeleteElement", "elementId": "s1"})
    file = world.backup()
    with world.api() as env:
        _split(env, t, {"op": "DeleteElement", "elementId": "w1b"})
    assert f"element:{t.building}/w1b" in world.restore(file, code=1)


def test_redone_deletions_count_again(world: World) -> None:
    """Löschen, zurücknehmen, wiederholen; auch für die Hälfte einer geteilten Wand."""
    with world.api() as env:
        t = operate(env, furnished(env), {"op": "DeleteElement", "elementId": "s1"})
        whole, path = t.revision, f"/v1/buildings/{t.building}"
        parted = operate(env, _split(env, t), {"op": "DeleteElement", "elementId": "w1b"}).revision
        back = env.ok(t.users["owner"], "POST", f"{path}/restore", json={
            "baseRevision": parted, "revisionId": whole})["revision"]
        assert "w1" in element_ids(env, t)
    file = world.backup()
    # die ganze Wand war zuletzt gewollt: kein Konflikt mit der älteren Löschung ihrer Hälfte
    assert "anders geteilt" not in world.restore(file)
    with world.api() as env:
        env.ok(t.users["owner"], "POST", f"{path}/undo", json={"baseRevision": back})
        assert "w1a" in element_ids(env, t) and "w1b" not in element_ids(env, t)
    assert f"element:{t.building}/w1b" in world.restore(file, code=1)


def test_redone_deletion_of_both_halves(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
        parted = operate(env, _split(env, t), {"op": "DeleteElement", "elementId": "s1"},
                         {"op": "DeleteElement", "elementId": "w1a"},
                         {"op": "DeleteElement", "elementId": "w1b"})
        path, owner = f"/v1/buildings/{t.building}", t.users["owner"]
        back = env.ok(owner, "POST", f"{path}/restore", json={"baseRevision": parted.revision, "revisionId": t.revision})
        assert "w1" in element_ids(env, t)
    file = world.backup()
    assert "anders geteilt" not in world.restore(file)
    with world.api() as env:
        env.ok(owner, "POST", f"{path}/undo", json={"baseRevision": back["revision"]})
        assert not {"w1", "w1a", "w1b"} & element_ids(env, t)
    assert f"element:{t.building}/w1\n" in world.restore(file)
    with world.api() as env:
        assert not {"w1", "w1a", "w1b"} & element_ids(env, t)


STAMP = {"provenance": {"method": "manual", "createdAt": "2026-01-01T00:00:00Z"}, "confidence": 1.0}
MATERIAL = {"op": "AddElement", "levelId": "lvl1", "element": {
    "type": "material", "id": "m1", "existence": STAMP, "wallId": "w1", "side": "left",
    "materialRef": STAMP | {"value": "navy"}}}


@pytest.mark.parametrize("backup_after_return", [False, True])
def test_wall_deleted_whole_does_not_return_in_halves(world: World, backup_after_return: bool) -> None:
    """Teilen, zurücknehmen, ganze Wand löschen: Ein Backup mit den Hälften bringt sie nicht zurück (und umgekehrt)."""
    with world.api() as env:
        t = operate(env, furnished(env), {"op": "DeleteElement", "elementId": "s1"}, MATERIAL)
        path, owner = f"/v1/buildings/{t.building}", t.users["owner"]
    files = [world.backup()]
    with world.api() as env:
        parted = _split(env, t).revision
        assert {"w1a", "w1b", "m1", "w1b:m1"} <= element_ids(env, t)
        halves = element_ids(env, t)
    files.append(world.backup())

    def back(env: Env, base: str, to: str) -> str:
        return str(env.ok(owner, "POST", f"{path}/restore", json={"baseRevision": base, "revisionId": to})["revision"])

    drop = ({"op": "DeleteElement", "elementId": "m1"}, {"op": "DeleteElement", "elementId": "w1"})
    with world.api() as env:
        whole = back(env, parted, t.revision)
        gone = operate(env, replace(t, revision=whole), *drop).revision
        if backup_after_return:
            again = back(env, gone, parted)
            assert element_ids(env, t) == halves
    if backup_after_return:
        files.append(world.backup())
        assert "nicht wiederhergestellt" not in world.restore(files[-1])  # die Hälften sind wieder gewollt
        assert "nicht wiederhergestellt" not in world.restore(files[1])
        with world.api() as env:
            assert element_ids(env, t) == halves
            head = env.ok(owner, "GET", path)["revision"]
            back(env, head, gone) if head == again else operate(
                env, replace(t, revision=back(env, head, t.revision)), *drop)
    for file in files:
        world.restore(file)
        with world.api() as env:
            assert not {"w1", "w1a", "w1b", "m1", "w1b:m1"} & element_ids(env, t)
    out = world.restore(files[0], "--revive", f"element:{t.building}/w1")  # samt früheren Hälften
    assert "Ausdrücklich zurückgeholt" in out
    assert f"element:{t.building}/w1\n" not in world.restore(files[0]).split("nicht wiederhergestellt")[-1]
    with world.api() as env:
        assert "w1" in element_ids(env, t) and "m1" not in element_ids(env, t)


def test_wall_split_twice_in_different_places(world: World) -> None:
    """Teilen, zurücknehmen, anders teilen, ein Stück löschen: Das erste Paar deckt es vielleicht, also nachfragen."""
    with world.api() as env:
        t = operate(env, furnished(env), {"op": "DeleteElement", "elementId": "s1"})
        path, owner = f"/v1/buildings/{t.building}", t.users["owner"]
        first = _split(env, t).revision
    file = world.backup()
    with world.api() as env:
        back = env.ok(owner, "POST", f"{path}/undo", json={"baseRevision": first})["revision"]
        t = operate(env, replace(t, revision=back), {
            "op": "SplitWall", "wallId": "w1", "nodeId": "n8", "position": {"x": 5000, "y": 2500},
            "newWallIds": ["w1c", "w1d"]})
    same = world.backup()
    with world.api() as env:
        operate(env, t, {"op": "DeleteElement", "elementId": "w1d"})
    assert f"element:{t.building}/w1d: gelöscht, aber im Backup noch in w1a" in world.restore(file, code=1)
    assert f"element:{t.building}/w1d" in world.restore(same)
    with world.api() as env:
        assert "w1c" in element_ids(env, t) and "w1d" not in element_ids(env, t)
        operate(env, replace(t, revision=env.ok(owner, "GET", path)["revision"]),
                {"op": "DeleteElement", "elementId": "w1c"})
    out = world.restore(file)  # die ganze Wand ist weg, also auch jedes frühere Stück
    assert f"element:{t.building}/w1a" in out and f"element:{t.building}/w1b" in out
    with world.api() as env:
        assert not {"w1", "w1a", "w1b", "w1c", "w1d"} & element_ids(env, t)
    world.restore(file, "--revive", f"element:{t.building}/*")
    with world.api() as env:
        assert {"w1a", "w1b"} <= element_ids(env, t)


def test_undone_split_does_not_stop_a_restore(world: World) -> None:
    """Der Knoten der Teilung verschwindet mit ihr; für sich ist er kein Inhalt und hält nichts auf."""
    with world.api() as env:
        parted = _split(env, operate(env, furnished(env), {"op": "DeleteElement", "elementId": "s1"}))
    file = world.backup()
    with world.api() as env:
        env.ok(parted.users["owner"], "POST", f"/v1/buildings/{parted.building}/undo", json={"baseRevision": parted.revision})
        assert "n9" not in element_ids(env, parted)
    out = world.restore(file)
    assert "nicht wiederhergestellt:" not in out and f"element:{parted.building}/n9" in out
    with world.api() as env:
        assert {"n9", "w1a", "w1b"} <= element_ids(env, parted)


def test_whatever_returns_is_named(world: World) -> None:
    """Unabhängig vom Journal: Was ohne Löschung heute fehlt, wird genannt, wenn es wieder da wäre."""
    with world.api() as env:
        t = operate(env, furnished(env), {"op": "DeleteElement", "elementId": "s1"})
    older = world.backup()
    with world.api() as env:
        operate(env, t, MATERIAL)
    file = world.backup()
    assert "wieder da" not in world.restore(file)
    world.restore(older)
    assert f"building:{t.building}: heute nicht vorhanden, danach wieder da: m1\n" in world.cli("restore", str(file))
    world.restore(file)
    with world.api() as env:
        assert "m1" in element_ids(env, t)


@pytest.mark.parametrize("lost", [False, True])
def test_retrieved_and_then_lost_by_a_restore_is_named(world: World, lost: bool) -> None:
    """Gelöscht, zurückgeholt und durch ein Backup von dazwischen wieder weg: Ein älteres Backup nennt die Rückkehr."""
    with world.api() as env:
        t = furnished(env)
        path, owner = f"/v1/buildings/{t.building}", t.users["owner"]
    older = world.backup()
    with world.api() as env:
        assert _ops(env, t, 1, {"type": "RemoveFurniture", "id": "f1"}).status_code == 200
        gone = operate(env, t, {"op": "DeleteElement", "elementId": "o1"}).revision
    between = world.backup()
    with world.api() as env:
        env.ok(owner, "POST", f"/v1/variants/{t.extra}/undo", json={"baseRevision": 2})
        env.ok(owner, "POST", f"{path}/undo", json={"baseRevision": gone})
        assert "o1" in element_ids(env, t) and rooms(env, t)["s1"]["furniture"]
    world.restore(between)
    with world.api() as env:
        assert "o1" not in element_ids(env, t) and not rooms(env, t)["s1"]["furniture"]
    if lost:
        world.lose_database()
    out = world.restore(older)
    how = "nach diesem Backup gelöscht und wieder zurückgeholt, danach da" if lost else "heute nicht vorhanden, danach wieder da"
    assert f"building:{t.building}: {how}: o1\n" in out and f"variant:{t.extra}: {how}: f1 (sofa-m)\n" in out


def test_retrieved_piece_lost_by_a_restore_is_named_with_its_wall(world: World) -> None:
    with world.api() as env:
        t = operate(env, furnished(env), {"op": "DeleteElement", "elementId": "s1"})
    older = world.backup()
    with world.api() as env:
        gone = operate(env, _split(env, t), {"op": "DeleteElement", "elementId": "w1b"}).revision
    between = world.backup()
    with world.api() as env:
        env.ok(t.users["owner"], "POST", f"/v1/buildings/{t.building}/undo", json={"baseRevision": gone})
        assert "w1b" in element_ids(env, t)
    world.restore(between)
    world.lose_database()
    out = world.restore(older)
    assert f"building:{t.building}: nach diesem Backup gelöscht und wieder zurückgeholt, danach da: w1\n" in out


def test_idempotency_keys_end_with_a_restore(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
        answer = env.client.post(f"/v1/projects/{t.project}/buildings", json={"name": "Neu"},
                                 headers=env.auth(t.users["owner"]) | {"Idempotency-Key": str(uuid4())})
        assert answer.status_code == 201, answer.text
    count = "SELECT count(*) FROM immo.idempotency_keys"
    assert world.db.fetch(count)[0][0]
    world.restore(world.backup())
    assert world.db.fetch(count)[0][0] == 0


def test_a_part_that_became_something_else_is_not_deleted(world: World) -> None:
    """Zurückgeholte Wand geteilt, danach Undo von etwas anderem: Sie gilt nicht als gelöscht."""
    with world.api() as env:
        t = operate(env, furnished(env), {"op": "DeleteElement", "elementId": "s1"})
        path, owner = f"/v1/buildings/{t.building}", t.users["owner"]
    file = world.backup()
    with world.api() as env:
        gone = operate(env, t, {"op": "DeleteElement", "elementId": "w1"}).revision
        back = env.ok(owner, "POST", f"{path}/undo", json={"baseRevision": gone})["revision"]
        other = operate(env, _split(env, replace(t, revision=back)), {"op": "DeleteElement", "elementId": "w2"}).revision
        env.ok(owner, "POST", f"{path}/undo", json={"baseRevision": other})
        assert {"w1a", "w1b", "w2"} <= element_ids(env, t)
    assert "nicht wiederhergestellt" not in world.restore(file)
    with world.api() as env:
        assert {"w1", "w2"} <= element_ids(env, t)


def test_redone_deletion_after_its_level_was_gone(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
        path, owner = f"/v1/buildings/{t.building}", t.users["owner"]
        level = env.ok(owner, "GET", path)["model"]["levels"][0]["id"]
    file = world.backup()
    with world.api() as env:
        without = operate(env, t, {"op": "DeleteElement", "elementId": "s1"}).revision
        back = env.ok(owner, "POST", f"{path}/undo", json={"baseRevision": without})["revision"]
        assert "s1" in element_ids(env, t)
        none = operate(env, replace(t, revision=back), {"op": "DeleteLevel", "levelId": level, "confirmSupersede": True}).revision
        env.ok(owner, "POST", f"{path}/restore", json={"baseRevision": none, "revisionId": without})
        now = element_ids(env, t)
        assert now and "s1" not in now
    assert f"element:{t.building}/s1" in world.restore(file)
    with world.api() as env:
        assert element_ids(env, t) == now


def test_undo_with_a_reused_id(world: World) -> None:
    """Sofa durch Sessel mit derselben ID ersetzt, zurück, Backup, wieder vor: Das Sofa bleibt weg."""
    with world.api() as env:
        t = furnished(env)
        path, editor = f"/v1/variants/{t.extra}", t.users["editor"]
        assert _ops(env, t, 1, {"type": "RemoveFurniture", "id": "f1"}, SOFA | {"itemId": "armchair-m"}).status_code == 200
        env.ok(editor, "POST", f"{path}/restore", json={"baseRevision": 2, "revision": 1})
        assert rooms(env, t)["s1"]["furniture"][0]["itemId"] == "sofa-m"
    file = world.backup()
    assert f"item:{t.extra}/f1" not in world.restore(file)
    with world.api() as env:
        env.ok(editor, "POST", f"{path}/restore", json={"baseRevision": 3, "revision": 2})
    assert f"item:{t.extra}/f1" in world.restore(file)
    with world.api() as env:
        assert not rooms(env, t)["s1"]["furniture"]


@pytest.mark.parametrize("way", ["once", "redone", "level"])
def test_conflict_decided_as_stays_deleted(world: World, way: str) -> None:
    """Nach dem Kalibrieren gefragt und "bleibt gelöscht" gewählt: Wand und alles daran bleiben weg."""
    with world.api() as env:
        t = with_analysis(env, env.tenant())
        second = _apply(env, t, deleted_area(env, t)).json()
        scaled = _calibrate(env, t, second["building"], second["levelId"], "m2").json()
        conflict = next(c["conflict"] for c in env.ok(
            t.users["owner"], "GET", f"/v1/buildings/{t.building}/conflicts?status=open")["items"]
            if c["conflict"]["deletionId"])
        before = element_ids(env, t)
    file = world.backup()
    path, owner = f"/v1/buildings/{t.building}", t.users["owner"]
    with world.api() as env:
        decided = operate(env, replace(t, revision=scaled["revision"]), {
            "op": "ResolveConflict", "conflictId": conflict["id"], "choice": "take_proposed", "confirmSupersede": True})
        gone = before - element_ids(env, t)
        assert conflict["elementId"] in gone
        if way == "redone":
            back = env.ok(owner, "POST", f"{path}/undo", json={"baseRevision": decided.revision})["revision"]
            assert element_ids(env, t) == before
            env.ok(owner, "POST", f"{path}/undo", json={"baseRevision": back})
        elif way == "level":
            back = env.ok(owner, "POST", f"{path}/undo", json={"baseRevision": decided.revision})["revision"]
            none = operate(env, replace(t, revision=back), {
                "op": "DeleteLevel", "levelId": second["levelId"], "confirmSupersede": True}).revision
            env.ok(owner, "POST", f"{path}/restore", json={"baseRevision": none, "revisionId": decided.revision})
        assert element_ids(env, t) == before - gone
    out = world.restore(file)
    assert all(f"element:{t.building}/{i}" in out for i in gone)
    with world.api() as env:
        assert element_ids(env, t) == before - gone


@pytest.mark.parametrize("lost", [False, True])
def test_redone_deletion_of_a_level_from_before_its_creation(world: World, lost: bool) -> None:
    """Etage gelöscht, zurückgeholt, auf den Stand vor ihr, dann wieder auf die Löschung: Sie bleibt gelöscht."""
    with world.api() as env:
        t = furnished(env)
        added = operate(env, t, *_second_level())
        path, owner = f"/v1/buildings/{t.building}", t.users["owner"]
    file = world.backup()
    with world.api() as env:
        gone = operate(env, added, {"op": "DeleteLevel", "levelId": "lvl2", "confirmSupersede": True}).revision
        head = gone
        for target in (added.revision, t.revision, gone):
            head = env.ok(owner, "POST", f"{path}/restore", json={"baseRevision": head, "revisionId": target})["revision"]
    if lost:
        world.lose_database()
    assert f"level:{t.building}/lvl2" in world.restore(file)
    with world.api() as env:
        assert [level["id"] for level in model(env, t)["model"]["levels"]] == ["lvl1"]


def test_undone_creation_counts_as_deletion(world: World) -> None:
    """Undo eines Hinzufügens nimmt es weg wie eine Löschung; alles auf einmal holt `/*` zurück."""
    with world.api() as env:
        t = furnished(env)
        added = operate(env, t, *_second_level(), MATERIAL)
    file = world.backup()
    with world.api() as env:
        env.ok(t.users["owner"], "POST", f"/v1/buildings/{t.building}/undo", json={"baseRevision": added.revision})
    world.lose_database()
    out = world.restore(file)
    assert f"level:{t.building}/lvl2" in out and f"element:{t.building}/m1" in out
    with world.api() as env:
        assert [level["id"] for level in model(env, t)["model"]["levels"]] == ["lvl1"] and "m1" not in element_ids(env, t)
    world.restore(file, "--revive", f"element:{t.building}/*")
    with world.api() as env:
        assert len(model(env, t)["model"]["levels"]) == 2 and "m1" in element_ids(env, t)
    assert "nicht wiederhergestellt" not in world.restore(file)
    assert "Nicht als gelöscht vermerkt" in world.restore(file, "--revive", f"item:{t.extra}/*", code=1)


@pytest.mark.parametrize("again", [False, True])
def test_level_returns_without_what_was_added_later(world: World, again: bool) -> None:
    """Etage samt Inhalt gelöscht, dann ein Stand der Etage von vor diesem Inhalt: Er bleibt gelöscht."""
    with world.api() as env:
        t = operate(env, furnished(env), {"op": "DeleteElement", "elementId": "s1"})
        path, owner = f"/v1/buildings/{t.building}", t.users["owner"]
        full = operate(env, t, MATERIAL)
    file = world.backup()

    def back(env: Env, *targets: str) -> str:
        head = env.ok(owner, "GET", path)["revision"]
        for target in targets:
            head = env.ok(owner, "POST", f"{path}/restore", json={"baseRevision": head, "revisionId": target})["revision"]
        return str(head)

    with world.api() as env:
        operate(env, full, {"op": "DeleteLevel", "levelId": "lvl1", "confirmSupersede": True})
        without = back(env, t.revision)
        if again:
            back(env, full.revision)
            assert "m1" in element_ids(env, t)
    if again:
        file = world.backup()
        with world.api() as env:
            back(env, without)
    world.lose_database()
    assert f"element:{t.building}/m1" in world.restore(file)
    with world.api() as env:
        assert "w1" in element_ids(env, t) and "m1" not in element_ids(env, t)


def test_revived_level_brings_its_content(world: World) -> None:
    """`--revive level:` holt, was mit der Etage verschwand, aber nicht, was vorher einzeln gelöscht war."""
    with world.api() as env:
        t = operate(env, furnished(env), {"op": "DeleteElement", "elementId": "s1"})
    file = world.backup()
    with world.api() as env:
        now = operate(env, t, {"op": "DeleteElement", "elementId": "o1"})
        operate(env, now, {"op": "DeleteLevel", "levelId": "lvl1", "confirmSupersede": True})
    out = world.restore(file)
    assert f"level:{t.building}/lvl1" in out and "/w1" not in out  # Inhalt steht bei der Etage
    out = world.restore(file, "--revive", f"element:{t.building}/w1", code=1)
    assert "mit dem übergeordneten" in out
    world.restore(file, "--revive", f"level:{t.building}/lvl1")
    with world.api() as env:
        assert {"w1", "w2"} <= element_ids(env, t) and "o1" not in element_ids(env, t)


def test_revived_level_keeps_an_earlier_deleted_piece(world: World) -> None:
    """Das Stück war vor der Etage einzeln gelöscht. Im Backup steckt es in der ganzen Wand: Abbruch statt stiller Rückkehr."""
    with world.api() as env:
        t = operate(env, furnished(env), {"op": "DeleteElement", "elementId": "s1"})
        level = model(env, t)["model"]["levels"][0]
        at = {n["id"]: n["position"]["value"] for n in level["nodes"]}
        wall = next(w for w in level["walls"] if w["id"] == "w1")
        a, b = at[wall["startNode"]], at[wall["endNode"]]
        half = {k: (a[k] + b[k]) // 2 for k in ("x", "y")}
    file = world.backup()
    with world.api() as env:
        now = operate(env, t, {"op": "SplitWall", "wallId": "w1", "nodeId": "n9", "position": half, "newWallIds": ["wa", "wb"]})
        now = operate(env, now, {"op": "DeleteElement", "elementId": "wb"})
        operate(env, now, {"op": "DeleteLevel", "levelId": "lvl1", "confirmSupersede": True})
    world.lose_database()
    level_key, piece = f"level:{t.building}/lvl1", f"element:{t.building}/wb"
    assert f"{piece}: gelöscht, aber im Backup noch in w1" in world.restore(file, "--revive", level_key, code=1)
    out = world.restore(file, "--revive", level_key, "--revive", piece)
    assert piece in out.split("Ausdrücklich zurückgeholt")[1]
    with world.api() as env:
        assert "w1" in element_ids(env, t)


@pytest.mark.parametrize("both", [False, True])
def test_revived_level_brings_nothing_from_another_level(world: World, both: bool) -> None:
    """Etage und ein Bauteil einer anderen Etage in derselben Anfrage gelöscht: Die Etage zurückholen heisst nur sie."""
    text = json.dumps([o for o in room_operations() if o["element"]["type"] not in ("space", "opening")])
    for old in ("lvl1", *(f"{kind}{n}" for kind in "nw" for n in range(4))):
        text = text.replace(f'"{old}"', f'"{old}x"')
    upper = json.loads(text)
    upper[0]["element"]["index"]["value"], upper[0]["element"]["elevation"]["value"] = 1, 2800
    with world.api() as env:
        t = operate(env, furnished(env), *upper)
    file = world.backup()
    with world.api() as env:
        now = operate(env, t, {"op": "DeleteElement", "elementId": "o1"},
                      {"op": "DeleteLevel", "levelId": "lvl1x", "confirmSupersede": True})
        if both:  # später auch die Etage des Bauteils
            operate(env, now, {"op": "DeleteLevel", "levelId": "lvl1", "confirmSupersede": True})
    more = ("--revive", f"level:{t.building}/lvl1") if both else ()
    out = world.restore(file, "--revive", f"level:{t.building}/lvl1x", *more)
    assert f"element:{t.building}/o1" in out.split("Ausdrücklich zurückgeholt")[0]
    with world.api() as env:
        assert {"w1", "w1x"} <= element_ids(env, t) and "o1" not in element_ids(env, t)


def test_source_and_part_with_the_same_id(world: World) -> None:
    with world.api() as env:
        t = operate(env, furnished(env), {"op": "DeleteElement", "elementId": "s1"},
                    {"op": "AddSource", "source": {"id": "o1", "kind": "document"}},
                    {"op": "AddSource", "source": {"id": "w2", "kind": "document"}})
    file = world.backup()
    with world.api() as env:
        operate(env, t, {"op": "DeleteElement", "elementId": "o1"}, {"op": "DeleteSource", "sourceId": "w2"})
    out = world.restore(file)
    assert f"element:{t.building}/o1" in out and f"source:{t.building}/w2" in out
    with world.api() as env:
        assert "o1" not in element_ids(env, t) and "w2" in element_ids(env, t)
        active = {s["id"] for s in model(env, t)["model"]["sources"] if s["status"] == "active"}
        assert "o1" in active and "w2" not in active


def test_material_of_a_wall_split_twice_in_one_request(world: World) -> None:
    """Das Material liegt nur vor dem zweiten Stück, wandert dorthin und wird dort noch einmal geteilt."""
    with world.api() as env:
        t = furnished(env)
        level = model(env, t)["model"]["levels"][0]
        at = {n["id"]: n["position"]["value"] for n in level["nodes"]}
        wall = next(w for w in level["walls"] if w["id"] == "w1")
        a, b = at[wall["startNode"]], at[wall["endNode"]]

        def split(name: str, node: str, tenth: int, *new: str) -> dict[str, Any]:
            place = {k: a[k] + (b[k] - a[k]) * tenth // 10 for k in ("x", "y")}
            return {"op": "SplitWall", "wallId": name, "nodeId": node, "position": place, "newWallIds": list(new)}

        t = operate(env, t, {"op": "DeleteElement", "elementId": "s1"}, MATERIAL)
    file = world.backup()
    with world.api() as env:
        t2 = operate(env, t, split("w1", "n8", 3, "wa", "wb"), split("wb", "n9", 7, "wc", "wd"))
        assert {"m1", "wb:m1", "wd:wb:m1"} <= element_ids(env, t)
    assert "nicht wiederhergestellt" not in world.restore(file)  # nur geteilt, nichts gelöscht
    with world.api() as env:
        operate(env, replace(t2, revision=model(env, t)["revision"]), MATERIAL | {"element": MATERIAL["element"] | {"id": "m2"}},
                split("w1", "n6", 3, "we", "wf"), split("wf", "n7", 7, "wg", "wh"), {"op": "DeleteElement", "elementId": "wh:wf:m1"})
    world.lose_database()
    assert f"element:{t.building}/wh:wf:m1: gelöscht, aber im Backup noch in m1" in world.restore(file, code=1)


def test_many_splits_in_one_request_are_limited(world: World) -> None:
    with world.api() as env:
        t = operate(env, furnished(env), {"op": "DeleteElement", "elementId": "s1"}, MATERIAL)
        level = model(env, t)["model"]["levels"][0]
        at = {n["id"]: n["position"]["value"] for n in level["nodes"]}
        wall = next(w for w in level["walls"] if w["id"] == "w1")
        a, b = at[wall["startNode"]], at[wall["endNode"]]
        operations = [{"op": "SplitWall", "wallId": f"x{i}" if i else "w1", "nodeId": f"k{i}", "newWallIds": [f"y{i}", f"x{i + 1}"],
                       "position": {k: a[k] + (b[k] - a[k]) * (i + 1) // 20 for k in ("x", "y")}} for i in range(16)]
        operations.append({"op": "DeleteLevel", "levelId": "lvl1", "confirmSupersede": True})
        answer = env.call(t.users["owner"], "POST", f"/v1/buildings/{t.building}/operations",
                          json={"baseRevision": t.revision, "operations": operations})
        assert answer.status_code == 422 and "Zu viele Teilungen" in answer.text, answer.text[:500]
        assert "w1" in element_ids(env, t)


def test_id_that_looks_like_a_copy(world: World) -> None:
    """`w1b:m1` ist hier ein eigenes Material von w2 und keine Kopie, die beim Teilen von w1 entstand."""
    def on_w2(name: str) -> dict[str, Any]:
        return MATERIAL | {"element": MATERIAL["element"] | {"id": name, "wallId": "w2"}}

    with world.api() as env:
        t = operate(env, furnished(env), {"op": "DeleteElement", "elementId": "s1"}, on_w2("m1"))
        both = operate(env, t, on_w2("w1b:m1"))
    file = world.backup()
    with world.api() as env:
        gone = operate(env, _split(env, both), {"op": "DeleteElement", "elementId": "w1b:m1"})
        env.ok(t.users["owner"], "POST", f"/v1/buildings/{t.building}/restore", json={
            "baseRevision": gone.revision, "revisionId": t.revision})
        assert {"w1", "m1"} <= element_ids(env, t) and "w1b:m1" not in element_ids(env, t)
    world.lose_database()
    assert f"element:{t.building}/w1b:m1" in world.restore(file)
    with world.api() as env:
        assert "w1b:m1" not in element_ids(env, t)


def test_source_named_like_a_copy(world: World) -> None:
    """Die Quelle heisst wie die Kopie, die beim Teilen entsteht; deren Herkunft steht trotzdem im Journal."""
    with world.api() as env:
        t = operate(env, furnished(env), {"op": "DeleteElement", "elementId": "s1"}, MATERIAL,
                    {"op": "AddSource", "source": {"id": "w1b:m1", "kind": "document"}})
    file = world.backup()
    with world.api() as env:
        operate(env, _split(env, t), {"op": "DeleteElement", "elementId": "w1b:m1"})
        assert "m1" in element_ids(env, t)
    assert f"element:{t.building}/w1b:m1: gelöscht, aber im Backup noch in m1" in world.restore(file, code=1)


@pytest.mark.parametrize("what", ["element", "level", "source", "scale"])
def test_deleted_id_is_not_reused_after_a_restore(world: World, what: str) -> None:
    """Ein Backup von vor dem Teil kennt dessen gesperrte ID nicht; neu vergeben höbe sie die Löschung auf."""
    add, remove = {
        "element": (MATERIAL, {"op": "DeleteElement", "elementId": "m1"}),
        "level": (_second_level()[0], {"op": "DeleteLevel", "levelId": "lvl2", "confirmSupersede": True}),
        "source": ({"op": "AddSource", "source": {"id": "q9", "kind": "document"}}, {"op": "DeleteSource", "sourceId": "q9"}),
        "scale": ({"op": "CalibrateScale", "levelId": "lvl1", "measurementId": "m9", "value": 8000,
                   "first": {"ref": "node", "nodeId": "n0"}, "second": {"ref": "node", "nodeId": "n1"}},
                  {"op": "DeleteElement", "elementId": "m9"}),
    }[what]
    with world.api() as env:
        t = furnished(env)
    older = world.backup()
    with world.api() as env:
        added = operate(env, t, add)
    newer = world.backup()
    with world.api() as env:
        operate(env, added, remove)
    world.restore(older)
    with world.api() as env:
        again = env.call(t.users["owner"], "POST", f"/v1/buildings/{t.building}/operations",
                         json={"baseRevision": t.revision, "operations": [add]})
        assert again.status_code == 422 and "Entfernte ID" in again.text, again.text
    world.lose_database()
    assert f"{'element' if what == 'scale' else what}:{t.building}/" in world.restore(newer)


def test_revived_replacement_does_not_free_the_original(world: World) -> None:
    """Ausdrücklich zurückgeholt ist nur, was im Backup unter der ID stand."""
    with world.api() as env:
        t = furnished(env)
    oak = world.backup()
    with world.api() as env:
        assert _ops(env, t, 1, CLEAR).status_code == _ops(env, t, 2, FLOOR | {"materialId": "walnut"}).status_code == 200
    walnut = world.backup()
    with world.api() as env:
        assert _ops(env, t, 3, CLEAR).status_code == 200
    key = f"surface:{t.extra}/s1:floor"
    world.restore(walnut, "--revive", key)
    world.lose_database()
    assert key in world.restore(oak).split("nicht wiederhergestellt")[1]
    assert key not in world.restore(walnut)
    with world.api() as env:
        assert "walnut" in json.dumps(rooms(env, t))


def test_replacement_in_either_spelling(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
    file = world.backup()
    clear = {"type": "ClearSurface", "space_id": "s1", "target": {"surface": "wall", "wall_id": "w0", "side": "left"}}
    with world.api() as env:
        assert _ops(env, t, 1, clear, WALL | {"materialId": "sage"}).status_code == 200
    world.lose_database()
    assert f"surface:{t.extra}/s1:wall:w0:left" in world.restore(file)


def test_building_revived_from_an_older_backup(world: World) -> None:
    """Aus dem früheren Backup zurückgeholt; ein späteres brächte mehr mit und sagt es."""
    with world.api() as env:
        t = operate(env, furnished(env), {"op": "DeleteElement", "elementId": "s1"})
    older = world.backup()
    with world.api() as env:
        operate(env, t, MATERIAL)
    newer = world.backup()
    with world.api() as env:
        env.ok(t.users["owner"], "DELETE", f"/v1/buildings/{t.building}")
    world.restore(older, "--revive", f"building:{t.building}")
    world.lose_database()
    assert f"building:{t.building}: nach diesem Backup gelöscht und aus einem Backup zurückgeholt" in world.restore(newer)


CLEAR = {"type": "ClearSurface", "spaceId": "s1", "target": {"surface": "floor"}}


@pytest.mark.parametrize("lost", [False, True])
@pytest.mark.parametrize("remove,other,old", [
    ({"type": "RemoveFurniture", "id": "f1"}, SOFA | {"itemId": "armchair-m"}, "sofa-m"),
    (CLEAR, FLOOR | {"materialId": "walnut"}, "oak")], ids=["item", "surface"])
def test_redo_of_a_replacement_does_not_return_the_old(world: World, remove: Any, other: Any, old: str, lost: bool) -> None:
    """Entfernt, unter derselben ID ersetzt, Undo, Redo: Zurückgeholt ist nur der Ersatz."""
    with world.api() as env:
        t = furnished(env)
        path, editor = f"/v1/variants/{t.extra}", t.users["editor"]
    files = [world.backup()]
    with world.api() as env:
        assert _ops(env, t, 1, remove).status_code == _ops(env, t, 2, other).status_code == 200
        for base in (3, 4):
            env.ok(editor, "POST", f"{path}/undo", json={"baseRevision": base})
        now = rooms(env, t)
        assert old not in json.dumps(now)
    files.append(world.backup())
    with world.api() as env:  # bis zum Ursprünglichen und wieder zum Ersatz
        env.ok(editor, "POST", f"{path}/restore", json={"baseRevision": 5, "revision": 1})
    files.append(world.backup())
    with world.api() as env:
        env.ok(editor, "POST", f"{path}/restore", json={"baseRevision": 6, "revision": 3})
    if lost:
        world.lose_database()
    for file in (files[0], files[2]):
        assert f":{t.extra}/" in world.restore(file).split("nicht wiederhergestellt")[1]
        with world.api() as env:
            assert old not in json.dumps(rooms(env, t))
    assert "nicht wiederhergestellt" not in world.restore(files[1])
    with world.api() as env:
        assert rooms(env, t) == now


def test_cleared_surface_does_not_return_in_an_earlier_material(world: World) -> None:
    """Belag gewechselt, dann entfernt: Auch der frühere kommt nicht zurück; ein blosser Wechsel ist keine Löschung."""
    with world.api() as env:
        t = furnished(env)
    file = world.backup()
    with world.api() as env:
        assert _ops(env, t, 1, FLOOR | {"materialId": "walnut"}).status_code == 200
    dry = world.cli("restore", str(file))
    assert "nicht wiederhergestellt" not in dry and "(oak)" in dry
    with world.api() as env:
        assert _ops(env, t, 2, CLEAR).status_code == 200
    assert f"surface:{t.extra}/s1:floor" in world.restore(file)
    with world.api() as env:
        assert not {"oak", "walnut"} & {s["materialId"] for s in rooms(env, t)["s1"]["surfaces"]}


@pytest.mark.parametrize("before_backup", [False, True])
def test_deleted_material_after_another_split(world: World, before_backup: bool) -> None:
    """Material auf einem Stück gelöscht; ein Backup mit anderer Teilung könnte es als Kopie zurückbringen."""
    with world.api() as env:
        t = operate(env, furnished(env), {"op": "DeleteElement", "elementId": "s1"}, MATERIAL)
        path, owner = f"/v1/buildings/{t.building}", t.users["owner"]
        first = _split(env, t)
        if before_backup:
            first = operate(env, first, {"op": "DeleteElement", "elementId": "m1"})
        assert "w1b:m1" in element_ids(env, t)
    file = world.backup()
    with world.api() as env:
        back = env.ok(owner, "POST", f"{path}/restore", json={"baseRevision": first.revision, "revisionId": t.revision})
        operate(env, replace(t, revision=back["revision"]), {
            "op": "SplitWall", "wallId": "w1", "nodeId": "n8", "position": {"x": 5000, "y": 2500},
            "newWallIds": ["w1c", "w1d"]}, {"op": "DeleteElement", "elementId": "m1"})
        assert "w1d:m1" in element_ids(env, t)
    world.lose_database()
    key = f"element:{t.building}/m1"
    assert f"{key}: gelöscht, aber im Backup kann w1b:m1" in world.restore(file, code=1)


def test_split_and_stays_deleted_in_one_request(world: World) -> None:
    """Das erste Stück entsteht und verschwindet in derselben Anfrage: auch das ist eine Löschung."""
    with world.api() as env:
        t = with_analysis(env, env.tenant())
        second = _apply(env, t, deleted_area(env, t)).json()
        scaled = _calibrate(env, t, second["building"], second["levelId"], "m2").json()
        conflict = next(c["conflict"] for c in env.ok(
            t.users["owner"], "GET", f"/v1/buildings/{t.building}/conflicts?status=open")["items"]
            if c["conflict"]["deletionId"])
        level = next(x for x in scaled["model"]["levels"] if x["id"] == second["levelId"])
        wall = next(w for w in level["walls"] if w["id"] == conflict["elementId"])
        a, b = (next(n["position"]["value"] for n in level["nodes"] if n["id"] == wall[end]) for end in ("startNode", "endNode"))
    file = world.backup()
    with world.api() as env:
        operate(env, replace(t, revision=scaled["revision"]),
                {"op": "SplitWall", "wallId": wall["id"], "nodeId": "n9", "newWallIds": ["wa", "wb"],
                 "position": {"x": (a["x"] * 9 + b["x"]) // 10, "y": (a["y"] * 9 + b["y"]) // 10}},
                {"op": "ResolveConflict", "conflictId": conflict["id"], "choice": "take_proposed", "confirmSupersede": True})
        assert "wa" not in element_ids(env, t) and "wb" in element_ids(env, t)
    world.lose_database()
    assert f"element:{t.building}/wa: gelöscht, aber im Backup noch in {wall['id']}" in world.restore(file, code=1)


# --- ausdrückliche Rückholung


def test_deliberate_revival(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
    file = world.backup()
    with world.api() as env:
        env.ok(t.users["owner"], "DELETE", f"/v1/variants/{t.extra}")
        env.ok(t.users["owner"], "DELETE", f"/v1/buildings/{t.building}")
    out = world.restore(file, "--revive", f"variant:{t.extra}", code=1)
    assert "übergeordnete Objekt" in out
    assert "Nicht als gelöscht vermerkt" in world.restore(file, "--revive", f"project:{t.project}", code=1)
    out = world.restore(file, "--revive", f"building:{t.building}")
    assert "Ausdrücklich zurückgeholt" in out
    with world.api() as env:
        assert status(env, t, f"/v1/buildings/{t.building}") == 200 and status(env, t, f"/v1/variants/{t.extra}") == 404
    assert [e["event"] for e in _journal(world) if e["object"] == t.building and e["kind"] == "building"] == [
        "deleted", "restored"]
    assert "nicht wiederhergestellt:\n  variant" in world.restore(file)  # gilt ab jetzt ohne erneute Angabe
    with world.api() as env:
        assert status(env, t, f"/v1/buildings/{t.building}") == 200


# --- 10 bis 13: beschädigte, veränderte, unvollständige, fremde Backups


def _rewrite(world: World, file: Path, change: Any) -> Path:
    """Backup mit gültiger Verschlüsselung, aber verändertem Manifest."""
    key = (world.keys / "backup").read_bytes()
    target = world.folder / "geaendert.immobak"
    with Reader(file, key) as reader, target.open("wb") as out:
        writer = Writer(out, key, {k: reader.head[k] for k in ("id", "createdAt")})
        manifest: dict[str, Any] = {}
        for name, chunks in reader.sections():
            if name == "manifest.json":
                manifest = json.loads(b"".join(chunks))
                continue
            writer.begin(name)
            for chunk in chunks:
                writer.data(chunk)
            writer.end()
        change(manifest, writer)
        writer.close(manifest)
    return target


def _bad_checksum(manifest: dict[str, Any], writer: Writer) -> None:
    writer.sections["tables/projects"]["sha256"] = "0" * 64


def _newer(manifest: dict[str, Any], writer: Writer) -> None:
    manifest["schema"]["9999_future.sql"] = "0" * 64


def _changed_schema(manifest: dict[str, Any], writer: Writer) -> None:
    manifest["schema"]["0001_core.sql"] = "0" * 64


def _lost_rows(manifest: dict[str, Any], writer: Writer) -> None:
    manifest["rows"]["projects"] += 1


@pytest.mark.parametrize("change,message", [
    (_bad_checksum, "Prüfsumme stimmt nicht: tables/projects"), (_newer, "neueren Programmversion"),
    (_changed_schema, "nicht verträglich"), (_lost_rows, "projects ist unvollständig")], ids=["checksum", "newer", "schema", "rows"])
def test_wrong_content_is_refused(world: World, change: Any, message: str) -> None:
    with world.api() as env:
        furnished(env)
    file = world.backup()
    changed = _rewrite(world, file, change)
    before = world.fingerprint()
    assert message in world.cli("restore", str(changed), "--confirm", world.identity(file), code=1)
    assert world.fingerprint() == before
    if change is _bad_checksum:
        assert message in world.cli("verify", str(changed), code=1)


def test_damaged_files_are_refused(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
        for n in range(3):
            ready_asset(env, t, picture(size=(300 + n, 200)))
    file = world.backup()
    raw, identity = file.read_bytes(), world.identity(file)
    before = world.fingerprint()
    bad = world.folder / "schlecht.immobak"
    middle = len(raw) // 2
    cases = {"Bit": raw[:middle] + bytes([raw[middle] ^ 1]) + raw[middle + 1:], "abgeschnitten": raw[:-100],
             "halb": raw[:middle], "leer": b"", "angehängt": raw + b"x", "nur Kopf": raw[:200],
             "Kopf": raw.replace(identity.encode(), str(uuid4()).encode(), 1), "fremd": secrets.token_bytes(5000)}
    for name, data in cases.items():
        bad.write_bytes(data)
        out = world.cli("restore", str(bad), "--confirm", identity, code=1)
        assert out.startswith("Fehler: ") and "Traceback" not in out, name
    (world.keys / "backup").write_bytes(secrets.token_bytes(32))
    assert "anderen Schlüssel" in world.cli("verify", str(file), code=1)
    assert world.fingerprint() == before
    assert '"result": "failed"' in world.cli("history")


def test_large_backup_detects_swapped_blocks(tmp_path: Path) -> None:
    from immo_api.archive import BackupError, verify

    key, file = secrets.token_bytes(32), tmp_path / "gross"
    with file.open("wb") as out:
        writer = Writer(out, key, {"id": "a", "createdAt": "b"})
        writer.begin("daten")
        for _ in range(35):
            writer.data(secrets.token_bytes(100_000))
        writer.end()
        writer.close({"id": "a", "createdAt": "b"})
    assert verify(file, key)["sections"]["daten"]["size"] == 3_500_000
    raw, block = file.read_bytes(), 1024 * 1024 + 16
    start = len(raw) - (len(raw) - raw.index(b"}") - 1)
    swapped = raw[:start] + raw[start + block:start + 2 * block] + raw[start:start + block] + raw[start + 2 * block:]
    whole_blocks = raw[:start + 2 * block]
    for data in (swapped, whole_blocks):
        file.write_bytes(data)
        with pytest.raises(BackupError):
            verify(file, key)


# --- 14, 15: Unterbrechung und Wiederholung

KILL = "\ndef halt(*a, **k): os.kill(os.getpid(), signal.SIGKILL)\n"


@pytest.mark.parametrize("before,switched", [
    (KILL + "r._validate = halt", False),  # geladen, noch nicht geprüft
    (KILL + "real = b.FileStore.write\nn = []\n"
            "async def write(self, *a):\n await real(self, *a)\n n.append(1)\n len(n) == 2 and halt()\n"
            "b.FileStore.write = write", False),  # ein Teil der Dateien ist geschrieben
    (KILL + "r._remove_unused = halt", True)], ids=["geladen", "dateien", "umgeschaltet"])
def test_interrupted_restore(world: World, before: str, switched: bool) -> None:
    with world.api() as env:
        t = furnished(env)
        asset = ready_asset(env, t)["id"]
    file = world.backup()
    with world.api() as env:
        operate(env, t, {"op": "DeleteElement", "elementId": "o1"})
        env.ok(t.users["owner"], "DELETE", f"/v1/assets/{asset}")
        ready_asset(env, t, picture(size=(333, 222)))
        now, files = content(env, t), objects(env)
    arguments = ["restore", str(file), "--confirm", world.identity(file), "--revive", f"asset:{asset}"]
    world.cli(*arguments, before=before, code=-signal.SIGKILL)
    assert len(world.databases()) == 2 and (world.folder / ".restore.json").exists()
    with pytest.raises(asyncpg.TooManyConnectionsError):  # bis dahin bleibt die Anwendung ausgesperrt
        world.db.fetch("SELECT 1", user="immo_app")
    out = world.cli("recover")
    assert ("abgeschlossen" if switched else "aufgeräumt") in out
    assert world.databases() == {world.db.name} and not (world.folder / ".restore.json").exists()
    with world.api() as env:  # auch die Verbindungssperre ist weg
        assert "o1" not in element_ids(env, t)
        if switched:
            assert status(env, t, f"/v1/assets/{asset}") == 200 and len(objects(env)) == 2
        else:
            assert content(env, t) == now and sorted(objects(env)) == sorted(files)
            assert status(env, t, f"/v1/assets/{asset}") == 404
    assert "zurückgeholt" in world.cli(*arguments) if not switched else world.restore(file)
    with world.api() as env:
        assert "o1" not in element_ids(env, t) and status(env, t, f"/v1/assets/{asset}") == 200


def test_repeated_restore_is_stable(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
        ready_asset(env, t)
    file = world.backup()
    with world.api() as env:
        operate(env, t, {"op": "DeleteElement", "elementId": "o1"})
    seen = []
    for _ in range(3):
        world.restore(file)
        with world.api() as env:
            seen.append((content(env, t)[2:], len(objects(env, t.org))))
    # Revisionen tragen Person und Zeit der Löschung, nicht der Wiederherstellung
    assert seen[0] == seen[1] == seen[2]


# --- 16, 17: laufender Betrieb


def test_changes_during_the_backup(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
        ready_asset(env, t)
        stop, failures, rounds = threading.Event(), list[str](), list[int]()

        def work(role: str) -> None:
            while not stop.is_set():
                project = env.call(t.users[role], "POST", f"/v1/organizations/{t.org}/projects", json={"name": "x"})
                house = env.call(t.users[role], "POST", f"/v1/projects/{project.json()['id']}/buildings",
                                 json={"name": "y"})
                changed = env.call(t.users[role], "POST", f"/v1/buildings/{house.json()['id']}/operations", json={
                    "baseRevision": house.json()["revision"], "operations": room_operations()})
                gone = env.call(t.users["owner"], "DELETE", f"/v1/projects/{project.json()['id']}")
                failures.extend(r.text for r in (project, house, changed, gone) if r.status_code >= 300)
                rounds.append(1)

        threads = [threading.Thread(target=work, args=(role,)) for role in ("owner", "editor")]
        for thread in threads:
            thread.start()
        try:
            files = [world.backup() for _ in range(3)]
        finally:
            stop.set()
            for thread in threads:
                thread.join()
        assert not failures and len(rounds) > 5
        assert "Noch nicht gesicherte Löschungen: 0" in world.cli("status")
        before = content(env, t)
        out = world.restore(files[0], code=1)
        assert "Anwendung läuft noch" in out  # nie gegen eine laufende API
        assert content(env, t) == before
    for file in files:
        world.restore(file)
        with world.api() as env:
            assert [p["id"] for p in env.ok(t.users["owner"], "GET", f"/v1/organizations/{t.org}/projects")["items"]] == [t.project]
            assert content(env, t) == before


def test_deletion_during_the_backup(world: World) -> None:
    """Zwischen Datenbankstand und Dateien gelöscht: Datei fehlt im Backup, Journal schliesst sie aus."""
    with world.api() as env:
        t = furnished(env)
        first, second = ready_asset(env, t)["id"], ready_asset(env, t, picture(size=(333, 222)))["id"]
        pause = ("real = b.Place.store\n"
                 f"def store(self):\n pathlib.Path({str(world.folder)!r}, 'bereit').touch()\n"
                 f" while not pathlib.Path({str(world.folder)!r}, 'weiter').exists(): time.sleep(0.02)\n"
                 " return real(self)\nb.Place.store = store")
        child = world.start("create", before=pause)
        deadline = time.monotonic() + 30
        while not (world.folder / "bereit").exists():
            assert child.poll() is None and time.monotonic() < deadline
            time.sleep(0.02)
        env.ok(t.users["owner"], "DELETE", f"/v1/assets/{first}")
        operate(env, t, {"op": "DeleteElement", "elementId": "o1"})
        (world.folder / "weiter").touch()
        out, _ = child.communicate(timeout=60)
        assert child.returncode == 0, out
    (file,) = world.files()
    assert f"asset:{first}" in world.restore(file)
    with world.api() as env:
        assert status(env, t, f"/v1/assets/{first}") == 404 and status(env, t, f"/v1/assets/{second}") == 200
        assert "o1" not in element_ids(env, t)


PAUSE = """
folder = pathlib.Path({folder!r})
def pause():
    (folder / "bereit").touch()
    while not (folder / "weiter").exists(): time.sleep(0.02)
"""


@contextmanager
def paused(world: World, *arguments: str, before: str) -> Iterator[list[str]]:
    """Hält das Werkzeug an der Stelle an, die `before` mit `pause()` markiert; danach steht seine Ausgabe in der Liste."""
    world.folder.mkdir(exist_ok=True)
    child, out = world.start(*arguments, before=PAUSE.format(folder=str(world.folder)) + before), list[str]()
    deadline = time.monotonic() + 30
    while not (world.folder / "bereit").exists():
        assert child.poll() is None and time.monotonic() < deadline
        time.sleep(0.02)
    yield out
    (world.folder / "weiter").touch()
    out += [child.communicate(timeout=60)[0], str(child.returncode)]
    for name in ("bereit", "weiter"):
        (world.folder / name).unlink()


def test_backup_is_one_moment(world: World) -> None:
    """Zwischen zwei Tabellen geändert und gelöscht: Das Backup zeigt den Stand vom Beginn."""
    with world.api() as env:
        t = furnished(env)
        before = content(env, t)
        with paused(world, "create", before="real = b.Writer.begin\ndef begin(self, name):\n real(self, name)\n"
                    " name == 'tables/buildings' and pause()\nb.Writer.begin = begin") as out:
            assert _ops(env, t, 1, {"type": "RemoveLight", "id": "l1"}).status_code == 200
            operate(env, t, {"op": "SetAttribute", "elementId": "s1", "field": "name", "value": "Später"})
        assert out[1] == "0", out[0]
    (file,) = world.files()
    assert f"item:{t.extra}/l1" in world.restore(file)
    with world.api() as env:
        after = content(env, t)
        assert after[2:6] == before[2:6] and after[-1] == before[-1]  # Projekte, Gebäude, Revisionen, Dateien


def test_change_during_a_restore_stops_it(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
    file = world.backup()
    with paused(world, "restore", str(file), "--confirm", world.identity(file),
                before="real = r._write_files\nasync def files(*a):\n await real(*a)\n pause()\nr._write_files = files") as out:
        world.db.fetch("DELETE FROM immo.variants")  # nur der Administrator kommt noch hinein
        world.db.fetch("INSERT INTO immo.audit_log (tenant_id, actor_id, action, target_id) VALUES ($1, $1, 'x', $1)",
                       UUID(t.org))
    assert out[1] == "1" and "während der Wiederherstellung geändert" in out[0]
    with world.api() as env:
        assert status(env, t, f"/v1/variants/{t.extra}") == 404


def test_missing_or_changed_file_in_the_store_fails_the_backup(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
        asset = ready_asset(env, t)["id"]
        (original,) = (world.settings.storage_root / t.org / "original").iterdir()
    data = original.read_bytes()
    for damage in (lambda: original.write_bytes(data[:-1] + b"x"), original.unlink):
        damage()
        assert f"Asset {asset}" in world.cli("create", code=1)
        assert world.files() == [] and not list(world.folder.glob(".partial-*"))


# --- 18: einzelnes Projekt


def test_restore_of_a_single_project(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
        asset = ready_asset(env, t)["id"]
        other = env.ok(t.users["owner"], "POST", f"/v1/organizations/{t.org}/projects", json={"name": "Anderes"})["id"]
        before = content(env, t)
    file = world.backup()
    with world.api() as env:
        house = env.ok(t.users["owner"], "POST", f"/v1/projects/{other}/buildings", json={"name": "Neu"})["id"]
        operate(env, t, {"op": "DeleteElement", "elementId": "o1"})
        env.ok(t.users["owner"], "DELETE", f"/v1/assets/{asset}")
        extra = ready_asset(env, t, picture(size=(333, 222)))["id"]
        share = env.ok(t.users["owner"], "POST", f"/v1/projects/{t.project}/shares", json=share_body(t))["token"]
    single = ("--project", t.project)
    assert "nur mit --replace" in world.restore(file, *single, code=1)
    assert "nicht enthalten" in world.restore(file, "--project", str(uuid4()), code=1)
    out = world.restore(file, *single, "--replace")
    assert f"element:{t.building}/o1" in out and f"asset:{asset}" in out and "Heute vorhanden, danach nicht mehr" in out
    with world.api() as env:
        assert "o1" not in element_ids(env, t) and rooms(env, t) == before[6]["variant"]["rooms"]
        assert status(env, t, f"/v1/assets/{asset}") == status(env, t, f"/v1/assets/{extra}") == 404
        assert status(env, t, f"/v1/buildings/{house}") == 200  # das andere Projekt bleibt wie heute
        assert env.client.get("/v1/shared", headers={"X-Share-Token": share}).status_code == 404
        env.ok(t.users["owner"], "DELETE", f"/v1/projects/{t.project}")
    before_ = world.fingerprint()
    out = world.restore(file, *single, code=1)
    assert f"--revive project:{t.project}" in out
    assert world.fingerprint() == before_
    world.restore(file, *single, "--revive", f"project:{t.project}", "--revive", f"asset:{asset}")
    with world.api() as env:
        assert "o1" not in element_ids(env, t)  # einzeln gelöscht, nicht zurückgeholt
        assert status(env, t, f"/v1/buildings/{house}") == 200
        # auch der Aufräumlauf lässt die zurückgeholte Datei stehen
        world.db.fetch("UPDATE immo.object_deletions SET created_at = now() - interval '1 day'")
        env.client.portal.call(sweep, env.app.state.pool, env.app.state.store, env.settings, env.app.state.journal)
        assert env.call(t.users["owner"], "GET", f"/v1/assets/{asset}/original").status_code == 200


# --- Journal: Verlust, Manipulation, Umgehung


def test_old_database_without_the_tool_is_refused(world: World) -> None:
    """Jemand spielt einen alten Stand an der Wiederherstellung vorbei ein: Die API startet nicht."""
    with world.api() as env:
        t = furnished(env)
    server = Database(world.db.host, "postgres")
    server.fetch(f"CREATE DATABASE {world.db.name}_alt TEMPLATE {world.db.name}")
    with world.api() as env:
        env.ok(t.users["owner"], "DELETE", f"/v1/projects/{t.project}")
    server.fetch(f"DROP DATABASE {world.db.name}")
    server.fetch(f"ALTER DATABASE {world.db.name}_alt RENAME TO {world.db.name}")
    with pytest.raises(JournalError, match="älter als das Löschjournal"):
        with world.api():
            pass
    assert "älter als das Löschjournal" in world.cli("create", code=1)
    assert "ACHTUNG" in world.cli("status")


def test_old_dump_with_open_entries_is_refused(world: World) -> None:
    """Dump von vor Migration 0007: seine Journalzeilen gelten nach dem Migrieren als offen (Architektur H4)."""
    with world.api() as env:
        t = furnished(env)
        env.ok(t.users["owner"], "DELETE", f"/v1/variants/{t.extra}")
    server = Database(world.db.host, "postgres")
    server.fetch(f"CREATE DATABASE {world.db.name}_alt TEMPLATE {world.db.name}")
    with world.api() as env:
        env.ok(t.users["owner"], "DELETE", f"/v1/projects/{t.project}")
    server.fetch(f"DROP DATABASE {world.db.name}")
    server.fetch(f"ALTER DATABASE {world.db.name}_alt RENAME TO {world.db.name}")
    world.db.fetch("UPDATE immo.deletion_journal SET secured_seq = NULL, entry_id = gen_random_uuid()")
    before = world.settings.journal_file.read_bytes()
    with pytest.raises(JournalError, match="älter als das Löschjournal"):
        with world.api():
            pass
    assert "älter als das Löschjournal" in world.cli("create", code=1)
    assert "nichts zu tun" in world.cli("rebuild-journal", "--database-is-current", code=1)
    assert world.settings.journal_file.read_bytes() == before


def test_old_state_under_a_running_api_is_noticed(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
        env.ok(t.users["owner"], "DELETE", f"/v1/variants/{t.extra}")
        known = len(_journal(world))
        world.db.fetch("DELETE FROM immo.deletion_journal")
        answer = env.call(t.users["owner"], "DELETE", f"/v1/projects/{t.project}")
        assert (answer.status_code, answer.json()["code"]) == (503, "journal_mismatch")
    assert len(_journal(world)) == known


def test_changed_journal_is_noticed_early_and_can_be_rebuilt(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
        env.ok(t.users["owner"], "DELETE", f"/v1/organizations/{t.org}/members/{t.ids['viewer']}")
        env.ok(t.users["owner"], "DELETE", f"/v1/variants/{t.extra}")
    file, journal = world.backup(), world.settings.journal_file
    current = ("rebuild-journal", "--database-is-current")
    assert "nichts zu tun" in world.cli(*current, code=1)
    good = journal.read_bytes()
    first = _journal(world)[0]["entry"].encode()
    for bad in (good.replace(first, str(uuid4()).encode()), b""):  # Mitte verändert; Datei leer
        journal.write_bytes(bad)
        with pytest.raises(JournalError):
            with world.api():
                pass
        assert "öschjournal" in world.cli("create", code=1)
        if bad:  # ein unbekannter Eintrag könnte eine echte Löschung sein
            assert "nicht aktuell" in world.cli(*current, code=1)
            journal.write_bytes(good.replace(b"deleted", b"gelogen", 1))
        assert "Bestätigen mit" in world.cli("rebuild-journal", code=1)
        assert "4 Einträgen" in world.cli(*current)
        assert journal.read_bytes() == good
    journal.write_bytes(b"unlesbar\n" * 5)  # mehr Zeilen als die Datenbank Einträge
    assert "nicht aktuell" in world.cli(*current, code=1)
    journal.unlink()
    world.db.fetch("DELETE FROM immo.deletion_journal WHERE kind = 'variant'")  # älter als das neueste Backup
    assert "nicht aktuell" in world.cli(*current, code=1) and not journal.exists()
    journal.write_bytes(good)
    assert "bleiben" not in world.restore(file)
    with world.api() as env:
        assert status(env, t, f"/v1/variants/{t.extra}") == 404


def test_app_role_cannot_mark_entries_as_secured(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
    world.db.fetch("INSERT INTO immo.deletion_journal (tenant_id, kind, object_id) VALUES ($1, 'project', $1)", UUID(t.org))
    ((entry,),) = world.db.fetch("SELECT entry_id FROM immo.unsecured_deletions(5)", user="immo_app")
    for entries, numbers in (([entry], [-1]), ([entry], [0]), ([entry], [7]), ([uuid4()], [1]), ([entry], [1, 2])):
        with pytest.raises(asyncpg.PostgresError):
            world.db.fetch("SELECT immo.secure_deletions($1, $2)", entries, numbers, user="immo_app")
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        world.db.fetch("INSERT INTO immo.deletion_journal (tenant_id, kind, object_id, secured_seq) VALUES "
                       "($1, 'project', $1, 1)", UUID(t.org), user="immo_app")


def test_lost_or_changed_journal(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
        env.ok(t.users["owner"], "DELETE", f"/v1/organizations/{t.org}/members/{t.ids['viewer']}")
    file, journal = world.backup(), world.settings.journal_file
    with world.api() as env:
        env.ok(t.users["owner"], "DELETE", f"/v1/variants/{t.extra}")
    good = journal.read_bytes()
    lines = good.splitlines(keepends=True)
    forged = lines[:-1] + [lines[-1].replace(t.extra.encode(), str(uuid4()).encode())]
    before = world.fingerprint()
    for data in (b"", b"".join(lines[:-1]), b"".join(lines[1:]), b"".join(forged), b"kaputt\n" + good):
        journal.write_bytes(data)
        out = world.restore(file, code=1)
        assert "öschjournal" in out and "Traceback" not in out, data[:80]
        assert world.fingerprint()[:2] == before[:2]
    journal.write_bytes(b"".join(lines[:-1]))
    with pytest.raises(JournalError, match="fehlt oder ist älter"):
        with world.api():
            pass
    # ausdrücklich hingenommen: die heutige Datenbank kennt die Löschung noch
    out = world.restore(file, "--journal-lost")
    assert f"variant:{t.extra}" in out and "Hinweise" in out
    with world.api() as env:
        assert status(env, t, f"/v1/variants/{t.extra}") == 404
    journal.write_bytes(b"kaputt\n")
    world.restore(file, "--journal-lost")
    assert list(journal.parent.glob("*.defekt-*"))
    with world.api() as env:
        assert status(env, t, f"/v1/variants/{t.extra}") == 404
    assert "unversehrt" in world.cli("status") and "ACHTUNG" not in world.cli("status")


def test_crash_while_writing_the_journal(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
        env.ok(t.users["owner"], "DELETE", f"/v1/variants/{t.extra}")
    journal = world.settings.journal_file
    good = journal.read_bytes()
    # nach der Datei, vor der Datenbank abgestürzt: keine doppelte Zeile
    world.db.fetch("UPDATE immo.deletion_journal SET secured_seq = NULL WHERE kind = 'variant'")
    with world.api():
        assert journal.read_bytes() == good and "Datenbank kennt 3" in world.cli("status")
    # mitten in einer Zeile abgestürzt: der Rest wird durch die nächste ersetzt
    journal.write_bytes(good + good.splitlines()[-1][:50])
    with world.api() as env:
        env.ok(t.users["owner"], "DELETE", f"/v1/projects/{t.project}")
    assert journal.read_bytes().startswith(good) and len(_journal(world)) == 4
    assert "ACHTUNG" not in world.cli("status")


def test_unwritable_journal_stops_deletions(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    with world.api() as env:
        t = furnished(env)
        journal = env.app.state.journal
        broken = type(journal)(Path("/dev/null/journal"), world.settings.journal_key)
        env.app.state.journal = broken
        for method, path in (("DELETE", f"/v1/projects/{t.project}"), ("DELETE", f"/v1/variants/{t.extra}"),
                             ("DELETE", f"/v1/organizations/{t.org}/members/{t.ids['viewer']}")):
            answer = env.call(t.users["owner"], method, path)
            assert (answer.status_code, answer.json()["code"]) == (503, "journal_unavailable")
        assert _ops(env, t, 1, {"type": "RemoveFurniture", "id": "f1"}).status_code == 503
        assert rooms(env, t)["s1"]["furniture"]
        # fällt es erst nach dem Commit aus, ist das eine erkennbare, nachgeholte Störung
        monkeypatch.setattr(type(broken), "check_writable", lambda self: None)
        answer = _ops(env, t, 1, {"type": "RemoveFurniture", "id": "f1"})
        assert (answer.status_code, answer.json()["code"]) == (503, "journal_pending")
        assert "Noch nicht gesicherte Löschungen: 1" in world.cli("status")
        env.app.state.journal = journal
        env.client.portal.call(sweep, env.app.state.pool, env.app.state.store, env.settings, journal)  # holt es nach
        assert "Noch nicht gesicherte Löschungen: 0" in world.cli("status")
    assert _journal(world)[-1]["part"] == "f1"


# --- Bedienung und Schutz


def test_dry_run_and_confirmation(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
        file = world.backup()
        env.ok(t.users["owner"], "DELETE", f"/v1/projects/{t.project}")
        before = world.fingerprint()
        out = world.cli("restore", str(file))  # auch neben der laufenden API
        assert f"project:{t.project}" in out and re.search(r"--confirm [0-9a-f-]{36}", out)
        assert "Zur Bestätigung" in world.cli("restore", str(file), "--confirm", str(UUID(int=1)), code=1)
        assert world.fingerprint() == before


def test_retention_listing_and_schedule(world: World) -> None:
    with world.api() as env:
        furnished(env)
    for _ in range(4):  # auch mehrere je Sekunde: das neueste bleibt
        last = world.cli("create", "--keep", "1")
        assert len(world.files()) == 1 and str(world.files()[0]) in last
    assert world.files()[0].name in world.cli("list")
    (world.files()[0]).unlink()
    child = world.start("watch", "--every-hours", "1", "--keep", "2")
    try:
        deadline = time.monotonic() + 30
        while not world.files():
            assert child.poll() is None and time.monotonic() < deadline
            time.sleep(0.05)
        while world.cli("history").count('"create"') < 5:  # der Eintrag folgt kurz nach der Datei
            assert time.monotonic() < deadline
    finally:
        child.kill()
        child.wait()
    history = [json.loads(line) for line in world.cli("history").splitlines()]
    assert [h["result"] for h in history if h["action"] == "create"] == ["ok"] * 5
    text = json.dumps(history)
    assert "Geheim" not in text and str(world.settings.storage_root) not in text


def test_only_writing_to_the_backup_folder_is_harmless(world: World) -> None:
    """Weder ein erfundener Zustand noch ein fremdes "neuestes" Backup richtet Schaden an (Security M1, N1)."""
    with world.api() as env:
        furnished(env)
    file = world.backup()
    before, state = world.fingerprint(), world.folder / ".restore.json"
    for text in (json.dumps({"live": world.db.name, "staging": world.db.name, "old": "x", "limit": 0, "files": []}),
                 "0" * 64 + "\n{}", "", "ä"):
        state.write_text(text)
        for command in (["recover"], ["create"], ["restore", str(file)]):
            assert "verändert" in world.cli(*command, code=1)
    state.unlink()
    assert world.fingerprint() == before
    head = json.dumps({"format": 1, "id": "x", "createdAt": "2999", "salt": "00" * 32}).encode()
    (world.folder / "immo-29990101T000000Z-aaaaaaaa.immobak").write_bytes(
        file.read_bytes()[:4096].replace(b"2026", b"2999", 1) + head)
    assert "NICHT LESBAR" in world.cli("list")
    out = world.cli("create", "--keep", "1")
    assert not file.exists() and len(world.files()) == 2 and any(str(f) in out for f in world.files())


def test_dry_run_keeps_the_connection_limit(world: World) -> None:
    with world.api() as env:
        t = furnished(env)
    file = world.backup()
    Database(world.db.host, "postgres").fetch(f"ALTER DATABASE {world.db.name} CONNECTION LIMIT 17")
    limit = "SELECT datconnlimit FROM pg_database WHERE datname = current_database()"
    world.cli("restore", str(file))
    assert world.db.fetch(limit)[0][0] == 17
    world.restore(file)
    assert world.db.fetch(limit)[0][0] == 17
    assert "rebuild-journal" in world.restore(file, "--project", t.project, "--replace", "--journal-lost", code=1)


def test_unsafe_places_are_refused(world: World, tmp_path: Path) -> None:
    (world.keys / "backup").chmod(0o644)
    assert "chmod 600" in world.cli("list", code=1)
    (world.keys / "backup").chmod(0o600)
    inside = replace(world, folder=world.settings.storage_root / "backups")
    assert "nicht in der Dateiablage" in inside.cli("list", code=1)
    assert "nie zusammen" in replace(world, folder=world.keys).cli("list", code=1)
    near = replace(world.settings, journal_file=world.folder / "journal.jsonl")
    assert "Löschjournal darf nicht im Backup-Ziel" in replace(world, settings=near).cli("list", code=1)
    with pytest.raises(ValueError, match="Löschjournal"):
        replace(world.settings, journal_file=world.settings.storage_root / "x")
    # die Rolle der API kann weder sichern noch wiederherstellen
    world_app = replace(world, db=_AsApp(world.db.host, world.db.name))
    assert "Administratorrolle" in world_app.cli("create", code=1) and world.files() == []


class _AsApp(Database):
    def url(self, user: str) -> str:
        return super().url("immo_app")


