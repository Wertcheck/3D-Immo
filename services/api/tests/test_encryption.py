"""Verschlüsselung im Ruhezustand (P-02): echte Datenbankdateien, Dateien, Prozesse und Unterbrechungen."""

# ruff: noqa: F401, F811 - `world` ist die Fixture aus test_backup_restore
from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import asyncpg  # type: ignore[import-untyped]
import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from apisupport import (
    PASSPHRASE, PLAIN, VAULT, Database, Env, Tenant, announce, passphrase_file, picture, ready_asset, send, share_body,
    stored, with_analysis, with_hint,
)
from immo_api.archive import BackupError, verify
from immo_api.backups import tables
from immo_api.db import create_pool
from immo_api.encryption import MARKERS, scan
from immo_api.keyring import Keyring, KeyringError
from immo_api.migrate import migrate
from immo_api.restoring import _seal
from immo_api.sealing import BLOCK, HEAD, SealError, attach, sealed_columns
from test_backup_restore import World, content, furnished, operate, status, world

ROOT = Path(__file__).resolve().parents[3]
#: Eigennamen, die in keiner Datei stehen dürfen
SECRET = "Zirbenholzweg"


def _run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


def cli(world: World, *arguments: str, code: int = 0, before: str = "", **environment: str) -> str:
    """`python -m immo_api.encryption`; `before` läuft im Prozess vorher, etwa um ihn an einer Stelle zu beenden."""
    script = "import os, signal, immo_api.encryption as e, immo_api.sealing as s, immo_api.keyring as k, " \
             f"immo_api.restoring as r\n{before}\ne.main()"
    done = subprocess.run([sys.executable, "-B", "-c", script, *arguments], env=world.environment() | environment,
                          text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=100)
    assert done.returncode == code, done.stdout
    return done.stdout


KILL = "os.kill(os.getpid(), signal.SIGKILL)"


def filled(env: Env) -> tuple[Tenant, str]:
    """Von allem etwas, mit erkennbarem Namen."""
    t = furnished(env)
    t = replace(with_hint(env, with_analysis(env, t)), extra=t.extra)
    t = operate(env, t, {"op": "SetAttribute", "elementId": "s1", "field": "name", "value": SECRET})
    env.ok(t.users["owner"], "PATCH", f"/v1/projects/{t.project}", json={"name": f"{SECRET} 7"})
    asset = str(ready_asset(env, t)["id"])
    env.ok(t.users["owner"], "POST", f"/v1/projects/{t.project}/shares", json=share_body(t, name=f"Für {SECRET}"))
    return t, asset


def datafiles(db: Database) -> Path:
    db.fetch("CHECKPOINT")
    return Path(db.host) / "data"


# --- Punkte 1 bis 3, 15: nichts Lesbares in den Dateien von PostgreSQL, der Ablage und in Protokollen


def test_nothing_readable_on_disk(world: World, capfd: Any) -> None:
    with world.api() as env:
        t, asset = filled(env)
        raw = picture(size=(320, 210))
        ready_asset(env, t, raw)
        keys = env.db.fetch("SELECT original_key, preview_key FROM immo.assets WHERE status = 'ready'")
        original, preview = (stored(env, keys[-1][k]) for k in (0, 1))
        shared = [stored(env, r[0]) for r in env.db.fetch("SELECT object_key FROM immo.share_items")]
        # eine nur angekündigte und hochgeladene Datei: Quarantäne
        waiting = announce(env, t.users["owner"], t.project, raw).json()
        assert send(env, waiting["uploadUrl"], raw).status_code in (200, 204)
        people = [*t.users.values()]
    assert preview != original and shared
    needles = [SECRET.encode(), b"Geheim", *(p.encode() for p in people), *MARKERS]
    # auch ein gescheiterter Befehl hinterlässt nichts im Protokoll von PostgreSQL
    for sql in ("INSERT INTO immo.projects (id, tenant_id, name) SELECT id, tenant_id, $1 FROM immo.projects",
                "INSERT INTO immo.projects (id, tenant_id, name) VALUES (gen_random_uuid(), gen_random_uuid(), $1)"):
        with pytest.raises(asyncpg.PostgresError):
            world.db.fetch(sql, SECRET)
    log = Path(world.db.host) / "log"
    assert b"ERROR" in log.read_bytes() and scan(log.parent, needles) == []
    assert scan(datafiles(world.db), needles) == []
    pieces = [original[8:72], original[-60:], preview[8:72], raw[-60:], *(s[:40] for s in shared), SECRET.encode()]
    root = world.settings.storage_root
    assert len([p for p in root.rglob("*") if p.is_file()]) >= 5 and scan(root, pieces) == []
    assert scan(world.keys, [world.backup_key, world.settings.journal_key, world.settings.storage_key,
                             world.backup_key.hex().encode(), world.settings.journal_key.hex().encode()]) == []
    file = world.backup()
    assert scan(world.folder, [*needles, *pieces]) == []
    assert scan(world.settings.journal_file.parent, needles) == []
    out, err = capfd.readouterr()
    assert SECRET not in out + err
    # Gegenprobe: Das Suchverfahren findet einen Klartext, wenn es ihn gibt
    world.db.fetch("CREATE TABLE immo.probe AS SELECT convert_from('\\x5a697262656e686f6c7a776567', 'UTF8') AS x")
    assert scan(datafiles(world.db), [SECRET.encode()])
    world.db.fetch("DROP TABLE immo.probe")
    assert file.exists()


def test_every_content_column_is_sealed(world: World) -> None:
    """Jede Textspalte ist verschlüsselt oder steht hier, weil sie nur Kennungen, Zustände oder feste Texte enthält."""
    clear = {
        "analyses": "applied_level_ids method reason status", "assets": "content_type kind original_key preview_key "
        "quarantine_key status", "audit_log": "action role", "buildings": "head_revision",
        "conflict_states": "id resolution status", "deletion_journal": "event kind part",
        "hints": "candidates deleted_level_id deletion_id element_type level_id scale_stamp",
        "idempotency_keys": "key request", "memberships": "role", "object_deletions": "key", "revisions": "id parent_id",
        "share_items": "building_revision_id kind object_key", "shares": "token_hash", "users": "issuer subject",
        "variant_revisions": "author building_revision_id", "variants": "building_revision_id",
    }
    rows = world.db.fetch("SELECT c.relname || '.' || a.attname AS name FROM pg_class c JOIN pg_attribute a ON a.attrelid = "
                          "c.oid WHERE relnamespace = 'immo'::regnamespace AND relkind = 'r' AND attnum > 0 "
                          "AND atttypid::regtype::text ~ '^(text|json|character|name|xml)'")
    assert {r["name"] for r in rows} == {f"{t}.{c}" for t, names in clear.items() for c in names.split()}


# --- 4, 5, 16: ohne passenden Schlüssel startet nichts, und nichts läuft unverschlüsselt


def _start(world: World, **changes: str) -> tuple[int, str]:
    """Baut die Anwendung wie uvicorn und fährt sie hoch."""
    environment = world.environment() | {
        "IMMO_DATABASE_URL": world.db.url("immo_app"), "IMMO_OIDC_ISSUER": "https://idp.invalid",
        "IMMO_OIDC_AUDIENCE": "x", "IMMO_OIDC_JWKS_URL": "https://idp.invalid/jwks"} | changes
    environment = {k: v for k, v in environment.items() if v}
    script = "from fastapi.testclient import TestClient\nfrom immo_api.main import create\n" \
             "with TestClient(create()) as c: print('START', c.get('/v1/me').status_code)"
    done = subprocess.run([sys.executable, "-B", "-c", script], env=environment, text=True, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
    return done.returncode, done.stdout


def test_missing_or_wrong_key_stops_every_program(world: World, tmp_path: Path) -> None:
    with world.api() as env:
        filled(env)
    before = world.fingerprint()
    code, out = _start(world)
    assert code == 0 and "START 401" in out, out

    other = tmp_path / "other/ring"
    other.parent.mkdir()
    ring = Keyring.create(other, PASSPHRASE)
    wrong = Path("/dev/shm") / f"immo-falsch-{os.getpid()}"
    wrong.write_text("eine andere passphrase")
    wrong.chmod(0o600)
    beside = tmp_path / "daneben"
    beside.write_text(PASSPHRASE)
    beside.chmod(0o600)
    try:
        cases = [({"IMMO_KEYRING_FILE": ""}, "IMMO_KEYRING_FILE fehlt"),
                 ({"IMMO_KEYRING_FILE": str(tmp_path / "weg")}, "fehlt. Kopie zurücklegen"),
                 ({"IMMO_KEYRING_PASSPHRASE_FILE": ""}, "Passphrase fehlt"),
                 ({"IMMO_KEYRING_PASSPHRASE_FILE": str(wrong)}, "Passphrase falsch"),
                 ({"IMMO_KEYRING_PASSPHRASE_FILE": str(beside)}, "nicht auf demselben Dateisystem"),
                 ({"IMMO_KEYRING_FILE": str(other)}, "gehört zu einem anderen Schlüssel")]
        for changes, message in cases:
            code, out = _start(world, **changes)
            assert code != 0 and message in out and "\nSTART" not in out, (changes, out)
            assert PASSPHRASE not in out and ring.data[0].hex() not in out
        for changes, message in cases[:5]:
            if "" in changes.values():
                continue
            broken = {**world.environment(), **changes}
            broken |= {"IMMO_DATABASE_URL": world.db.url("immo_app"), "IMMO_OIDC_ISSUER": "https://idp.invalid",
                       "IMMO_OIDC_AUDIENCE": "x", "IMMO_OIDC_JWKS_URL": "https://idp.invalid/jwks"}
            for module, command in (("backup", "create"), ("encryption", "status"), ("encryption", "rotate"), ("jobs", "")):
                done = subprocess.run([sys.executable, "-B", "-m", f"immo_api.{module}", *command.split()], env=broken, text=True,
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
                assert done.returncode != 0 and message in done.stdout, done.stdout
                assert module == "jobs" or "Traceback" not in done.stdout
    finally:
        wrong.unlink()
    assert world.fingerprint() == before and world.files() == []


def test_unencrypted_file_or_field_is_never_accepted(world: World) -> None:
    with world.api() as env:
        t, asset = filled(env)
        (row,) = env.db.fetch("SELECT original_key, preview_key FROM immo.assets WHERE id = $1", asset)
        path = world.settings.storage_root / row["original_key"]
        sealed = path.read_bytes()
        path.write_bytes(stored(env, row["original_key"]))
        assert status(env, t, f"/v1/assets/{asset}/original") == 500
    code, out = _start(world)
    assert code != 0 and "1 Dateien der Ablage sind nicht" in out
    assert "davon 1 NICHT verschlüsselt" in cli(world, "status", code=3)
    path.write_bytes(sealed)
    with world.api() as env:
        env.db.fetch("UPDATE immo.projects SET name = decode(md5('x'), 'hex') WHERE id = $1", t.project)
        answer = env.call(t.users["owner"], "GET", f"/v1/projects/{t.project}/buildings")
        listed = env.call(t.users["owner"], "GET", f"/v1/organizations/{t.org}/projects")
        assert listed.status_code == 500 and listed.json()["code"] == "storage_damaged", (answer, listed.text)
        assert env.ok(t.users["owner"], "GET", "/v1/me")  # die Verbindung bleibt brauchbar
    assert "Nicht lesbar: Tabelle projects" in cli(world, "status", "--full", code=3)
    assert "Tabelle projects, Zeile" in cli(world, "rotate", code=1)
    assert "unverschlüsselt, beschädigt" in world.cli("create", code=1) and world.files() == []


# --- 6, 7: Veränderung und Beschädigung


def test_damage_is_detected_not_served(world: World) -> None:
    with world.api() as env:
        t, asset = filled(env)
        big = ready_asset(env, t, picture(size=(900, 900)))["id"]
        rows = {str(r["id"]): r for r in env.db.fetch("SELECT id, original_key, preview_key FROM immo.assets")}
        root = world.settings.storage_root
        one, two = root / rows[asset]["original_key"], root / rows[str(big)]["original_key"]
        good, other = one.read_bytes(), two.read_bytes()
        middle = len(good) // 2
        cases = {"Bit": good[:middle] + bytes([good[middle] ^ 1]) + good[middle + 1:], "gekürzt": good[:-1],
                 "nur Kopf": good[:44], "leer": b"", "verlängert": good + b"x", "vertauscht": other,
                 "Salz": good[:20] + bytes([good[20] ^ 1]) + good[21:]}
        for name, data in cases.items():
            one.write_bytes(data)
            assert status(env, t, f"/v1/assets/{asset}/original") == 500, name
        one.write_bytes(good)
        assert status(env, t, f"/v1/assets/{asset}/original") == 200
        preview = root / rows[asset]["preview_key"]
        kept = preview.read_bytes()
        preview.write_bytes(kept[:-3] + b"abc")
        assert status(env, t, f"/v1/assets/{asset}/preview") == 500
        assert "1 Werte oder Dateien nicht lesbar" in cli(world, "status", "--full", code=3)
        preview.write_bytes(kept)
        # ein gekipptes Bit im gespeicherten Dokument, an den Triggern vorbei
        env.db.fetch("ALTER TABLE immo.revisions DISABLE TRIGGER USER")
        env.db.fetch("UPDATE immo.revisions SET document = set_byte(document, 200, get_byte(document, 200) # 1) "
                     "WHERE id = $1", t.revision)
        answer = env.call(t.users["owner"], "GET", f"/v1/buildings/{t.building}")
        assert answer.status_code == 500 and SECRET not in answer.text


def test_nothing_is_sealed_twice_the_same_way(tmp_path: Path) -> None:
    """Gleiche Nonce oder gleiches Salz höben AES-GCM auf."""
    values = [VAULT.seal("x") for _ in range(500)]
    assert len({v[5:17] for v in values}) == 500 and {VAULT.unseal(v) for v in values} == {"x"}
    files = []
    for _ in range(50):
        with (tmp_path / "x").open("wb") as file:
            writer = VAULT.file_writer("a", file)
            writer.write(b"y" * 100)
            writer.close()
        files.append((tmp_path / "x").read_bytes())
    assert len({raw[12:44] for raw in files}) == len({raw[44:] for raw in files}) == 50


ODD = ["\\N", "\\.", "a\\", "\\\\n", "Tab\tZeile\nRück\r\b\f\v", "Ümläut 🏠", "", "\x01\x7f", "x" * 300_000]


def test_odd_texts_survive_backup_restore_and_rotation(world: World) -> None:
    with world.api() as env:
        t = env.tenant()
        ids = [env.ok(t.users["owner"], "POST", f"/v1/organizations/{t.org}/projects", json={"name": "n"})["id"] for _ in ODD]
    for name, project in zip(ODD, ids, strict=True):
        world.db.fetch("UPDATE immo.projects SET name = $2 WHERE id = $1", project, name)
    file = world.backup()
    cli(world, "rotate")
    world.restore(file)
    now = _with_ring(world).settings.vault

    async def read() -> dict[str, str]:
        connection = await asyncpg.connect(**world.db.params("postgres"))
        await attach(connection, now)
        try:
            return {str(r["id"]): r["name"] for r in await connection.fetch("SELECT id, name FROM immo.projects")}
        finally:
            await connection.close()

    found = _run(read())
    assert [found[project] for project in ids] == ODD


def test_file_format_edges(tmp_path: Path) -> None:
    """Grenzen der Blöcke, auch vertauschte und fehlende Blöcke einer grossen Datei."""
    path = tmp_path / "x"
    for size in (0, 1, BLOCK, BLOCK + 1, 3 * BLOCK):
        data = os.urandom(size)
        with path.open("wb") as file:
            writer = VAULT.file_writer("a", file)
            writer.write(data)
            writer.close()
        with path.open("rb") as file:
            assert b"".join(VAULT.read_file("a", file)) == data
    raw, step = path.read_bytes(), BLOCK + 16
    for damaged in (raw[:44] + raw[44 + step:44 + 2 * step] + raw[44:44 + step] + raw[44 + 2 * step:],
                    raw[:44 + step], raw[:44 + 2 * step], raw[:44] + raw[44 + step:]):
        path.write_bytes(damaged)
        with path.open("rb") as file, pytest.raises(SealError):
            list(VAULT.read_file("a", file))
    path.write_bytes(raw)
    with path.open("rb") as file, pytest.raises(SealError):
        list(VAULT.read_file("b", file))  # unter anderem Namen


# --- Schlüsselbund


def test_keyring(tmp_path: Path) -> None:
    path = tmp_path / "ring"
    with pytest.raises(KeyringError, match="zu schwach"):
        Keyring.create(path, "kurz")
    ring = Keyring.create(path, PASSPHRASE)
    assert path.stat().st_mode & 0o777 == 0o600
    with pytest.raises(KeyringError, match="besteht schon"):
        Keyring.create(path, PASSPHRASE)
    first = ring._master
    code = ring.protect(code=True)
    assert code and Keyring.unlock(path, code.lower().replace("-", " ")).data == ring.data
    old = path.read_bytes()
    assert ring.protect("eine ganz andere passphrase") is None
    for ended in (PASSPHRASE, code):  # wer eine frühere Kopie kannte, öffnet die neue nicht
        with pytest.raises(KeyringError, match="Passphrase falsch"):
            Keyring.unlock(path, ended)
    second = ring.protect(code=True)
    assert second and ring._master != first
    by_code = Keyring.unlock(path, second)
    assert by_code.journal == ring.journal
    with pytest.raises(KeyringError, match="zuerst eine neue Passphrase"):
        by_code.protect(code=True)
    late = json.loads(path.read_text())
    with pytest.raises(InvalidTag):
        AESGCM(first).decrypt(bytes.fromhex(late["nonce"]), bytes.fromhex(late["content"]), b"immo-keyring")
    raw = path.read_text()
    for key in (*ring.data, *ring.backup, ring.journal, ring.upload, ring.person, ring._master):
        assert key.hex() not in raw
    content = json.loads(raw)
    content["content"] = "00" + content["content"][2:]
    for damaged in (raw[:100], "{}", "[]", json.dumps(content), ""):
        path.write_text(damaged)
        with pytest.raises(KeyringError):
            Keyring.unlock(path, second)
    path.write_bytes(old)  # eine ältere Kopie öffnet weiterhin die ältere Passphrase
    assert Keyring.unlock(path, PASSPHRASE).data == ring.data
    path.chmod(0o640)
    with pytest.raises(KeyringError, match="chmod 600"):
        Keyring.unlock(path, PASSPHRASE)


def test_passphrase_change_and_recovery_code_on_the_command_line(world: World) -> None:
    ring = world.keys / "ring"
    new = Path("/dev/shm") / f"immo-neu-{os.getpid()}"
    new.write_text("frisch gewählte worte\n")
    new.chmod(0o600)
    try:
        assert "nur an einem Terminal" in cli(world, "recovery-code", code=1)
        assert "Passphrase geändert" in cli(world, "passphrase", IMMO_KEYRING_NEW_PASSPHRASE_FILE=str(new))
        assert "Passphrase falsch" in cli(world, "status", code=1)
        assert "Inhalte verschlüsselt" in cli(world, "status", IMMO_KEYRING_PASSPHRASE_FILE=str(new))
        assert Keyring.unlock(ring, "frisch gewählte worte").vault().active == VAULT.active
        assert "besteht schon" in cli(world, "init", code=1)
    finally:
        new.unlink()


# --- 8: Schlüsselwechsel


def _keys_in_use(world: World) -> set[bytes]:
    """Kennungen aller Schlüssel in Datenbank und Ablage."""
    async def fields() -> set[bytes]:
        connection = await asyncpg.connect(**world.db.params("postgres"))
        try:
            found: set[bytes] = set()
            for table, columns in (await sealed_columns(connection)).items():
                for column in columns:
                    found |= {bytes(r[0]) for r in await connection.fetch(
                        f"SELECT DISTINCT substring({column} FROM 2 FOR 4) FROM immo.{table} WHERE {column} IS NOT NULL")}
            return found
        finally:
            await connection.close()

    root = world.settings.storage_root
    return _run(fields()) | {p.read_bytes()[8:12] for p in root.rglob("*")
                            if p.is_file() and p.stat().st_size >= HEAD}


def _with_ring(world: World) -> World:
    """Dieselbe Umgebung mit dem heutigen Datenschlüssel aus dem Schlüsselbund."""
    return replace(world, settings=replace(world.settings, vault=Keyring.unlock(world.keys / "ring", PASSPHRASE).vault()))


@pytest.mark.parametrize("moment", ["", "Feld", "Datei", "Ende"])
def test_rotation_even_when_interrupted(world: World, moment: str) -> None:
    with world.api() as env:
        t, asset = filled(env)
        before = content(env, t)
        original = env.call(t.users["owner"], "GET", f"/v1/assets/{asset}/original").content
    old = world.backup()
    copy = (world.keys / "ring").read_bytes()
    part = world.settings.storage_root / "parts/abgebrochen"
    part.write_bytes(next((world.settings.storage_root / t.org / "original").iterdir()).read_bytes()[:60])
    if moment:
        name, after = {"Feld": ("s.Vault.seal", 9), "Datei": ("s.Vault.file_writer", 3),
                       "Ende": ("k.Keyring.drop_old_data_keys", 1)}[moment]
        cli(world, "rotate", code=-9, before=f"left, real = [{after}], {name}\n"
            f"def stop(*a):\n    left[0] -= 1\n    if not left[0]: {KILL}\n    return real(*a)\n{name} = stop")
        assert VAULT.active not in _keys_in_use(world) if moment == "Ende" else len(_keys_in_use(world)) == 2
        assert "unterbrochen" in cli(world, "status")
        with _with_ring(world).api() as env:  # alles bleibt lesbar und verschlüsselt
            assert content(env, t) == before
    assert "Neu verschlüsselt" in cli(world, "rotate")
    now = _with_ring(world)
    assert _keys_in_use(world) == {now.settings.vault.active} != {VAULT.active} and not part.exists()
    # auch keine alten Zeilen mehr in den Tabellen; das Transaktionsprotokoll ist dokumentiert ausgenommen
    folder = world.db.fetch("SELECT 'base/' || oid FROM pg_database WHERE datname = current_database()")[0][0]
    assert scan(datafiles(world.db) / folder, [b"\x01" + VAULT.active]) == []
    assert scan(datafiles(world.db) / folder, [b"\x01" + now.settings.vault.active])
    with now.api() as env:
        assert content(env, t) == before
        assert env.call(t.users["owner"], "GET", f"/v1/assets/{asset}/original").content == original
    with pytest.raises(SealError):
        with world.api():  # der frühere Schlüssel
            pass
    if not moment:
        # Backups hängen nicht am Datenschlüssel: auch das ältere lässt sich einspielen
        world.restore(old)
        with now.api() as env:
            assert status(env, t, f"/v1/assets/{asset}/original") == 200
        (world.keys / "ring").write_bytes(copy)
        assert "anderen Schlüssel" in cli(world, "status", code=1)


def test_rotation_refuses_a_running_api(world: World) -> None:
    with world.api() as env:
        filled(env)
        assert "Fehler: " in cli(world, "rotate", code=1)
        assert len(Keyring.unlock(world.keys / "ring", PASSPHRASE).data) == 1
        assert _keys_in_use(world) == {VAULT.active}


def test_backup_key_rotation_keeps_old_backups(world: World) -> None:
    with world.api() as env:
        t, _ = filled(env)
    old = world.backup()
    cli(world, "rotate-backup-key")
    new = world.backup()
    with pytest.raises(BackupError):
        verify(new, world.backup_key)
    for file in (old, new):
        world.cli("verify", str(file))
    ring = Keyring.unlock(world.keys / "ring", PASSPHRASE)
    world.cli("restore", str(old), "--confirm", world.identity(old))
    assert len(ring.backup) == 2 and world.backup_key == ring.backup[1]
    with world.api() as env:
        assert status(env, t, f"/v1/variants/{t.extra}") == 200


class Prompt(threading.Thread):
    """Ein zweiter Schlüsselbefehl, der bei der Eingabe wartet: Die Passphrase kommt erst mit `answer`."""

    def __init__(self, world: World, tmp_path: Path) -> None:
        super().__init__()
        self.pipe, self.out, self.world = tmp_path / "eingabe", "", world
        os.mkfifo(self.pipe)
        self.child = subprocess.Popen(
            [sys.executable, "-B", "-m", "immo_api.encryption", "passphrase"], text=True, stdout=subprocess.PIPE,
            env=world.environment() | {"IMMO_KEYRING_NEW_PASSPHRASE_FILE": str(self.pipe)}, stderr=subprocess.STDOUT)
        self.start()
        self.writer = os.open(self.pipe, os.O_WRONLY)  # kehrt zurück, sobald der Befehl liest: Der Bund ist dann geladen

    def answer(self) -> str:
        os.write(self.writer, b"frisch gewaehlte worte")
        os.close(self.writer)
        self.join(30)
        return self.out

    def run(self) -> None:
        self.out = self.child.communicate(timeout=60)[0]


@pytest.mark.parametrize("command", ["rotate", "rotate-backup-key"])
def test_parallel_key_commands_never_lose_a_key(world: World, tmp_path: Path, command: str) -> None:
    with world.api() as env:
        t, _ = filled(env)
        before = content(env, t)
    waiting = Prompt(world, tmp_path)
    cli(world, command)
    newer = (world.keys / "ring").read_bytes()
    file = world.backup()
    out = waiting.answer()
    assert waiting.child.returncode == 1 and "von einem anderen Befehl geändert" in out
    assert (world.keys / "ring").read_bytes() == newer
    with _with_ring(world).api() as env:
        assert content(env, t) == before
    world.cli("verify", str(file))


def test_passphrase_changed_during_rotation(world: World) -> None:
    """Umgekehrt: Der Wechsel überschreibt keine inzwischen geänderte Passphrase und lässt sich fortsetzen."""
    with world.api() as env:
        filled(env)
    new = Path("/dev/shm") / f"immo-waehrend-{os.getpid()}"
    new.write_text("frisch gewählte worte")
    new.chmod(0o600)
    try:
        out = cli(world, "rotate", code=1, before="real = e._unchanged\nasync def f(*a):\n    await real(*a)\n"
                  f"    k.Keyring.unlock(k.ring_path(), {PASSPHRASE!r}).protect('frisch gewählte worte')\ne._unchanged = f")
        assert "von einem anderen Befehl geändert" in out
        changed = {"IMMO_KEYRING_PASSPHRASE_FILE": str(new)}
        assert "Schlüsselwechsel unterbrochen" in _start(world, **changed)[1]
        cli(world, "rotate", **changed)
        assert _keys_in_use(world) == {Keyring.unlock(world.keys / "ring", "frisch gewählte worte").vault().active}
    finally:
        new.unlink()


def test_automatic_backup_follows_a_new_key(world: World) -> None:
    with world.api() as env:
        filled(env)
    watch = world.start("watch", "--every-hours", "0", before="real = time.sleep\ntime.sleep = lambda s: real(0.2)")
    try:
        def newest(count: int) -> Path:
            for _ in range(200):
                if len(files := world.files()) >= count:
                    return max(files, key=lambda p: p.stat().st_mtime_ns)
                time.sleep(0.1)
            raise AssertionError("kein Backup")

        verify(newest(1), world.backup_key)
        # läuft gerade ein Backup, lehnt der Befehl ab
        cli(world, "rotate-backup-key", before="import contextlib, time, immo_api.backups as b\n"
            "real = b.Place.exclusive\n@contextlib.contextmanager\ndef f(place):\n    for _ in range(300):\n        held = real(place)\n"
            "        try: held.__enter__()\n        except b.BackupError: time.sleep(0.02); continue\n        break\n"
            "    try: yield\n    finally: held.__exit__(None, None, None)\nb.Place.exclusive = f")
        key = Keyring.unlock(world.keys / "ring", PASSPHRASE).backup[0]
        verify(newest(len(world.files()) + 2), key)
    finally:
        watch.kill()
        watch.communicate()


def test_rotation_refuses_kept_databases(world: World) -> None:
    with world.api() as env:
        filled(env)
    file = world.backup()
    world.restore(file, "--no-safety-backup")
    assert "hängt noch am bisherigen Schlüssel" in cli(world, "rotate", code=1)
    assert len(Keyring.unlock(world.keys / "ring", PASSPHRASE).data) == 1


def scan_files(world: World) -> dict[str, bytes]:
    return {str(p): p.read_bytes() for p in sorted(world.settings.storage_root.rglob("*")) if p.is_file()}


def test_every_connection_checks_the_key(world: World) -> None:
    """Eine API, die einen Schlüsselwechsel verschlafen hat, schreibt nichts mehr mit dem früheren Schlüssel."""
    async def run() -> None:
        pool = await create_pool(world.settings.database_url, world.settings.vault)
        try:
            for sql in ("UPDATE immo.key_check SET sealed = set_byte(sealed, 30, get_byte(sealed, 30) # 1)",
                        "SELECT pg_terminate_backend(pid, 5000) FROM pg_stat_activity "
                        "WHERE usename = 'immo_app' AND datname = current_database()"):
                await asyncio.to_thread(world.db.fetch, sql)
            with pytest.raises(SealError):
                async with pool.acquire(), pool.acquire():
                    pass
        finally:
            pool.terminate()

    _run(run())


@pytest.mark.parametrize("damage", ["ein Dokument", "alles"])
def test_backup_helps_when_the_stock_is_unreadable(world: World, damage: str) -> None:
    with world.api() as env:
        t, asset = filled(env)
        before = content(env, t)
    file, other = world.backup(), ["--other-key"] if damage == "alles" else []
    if damage == "alles":  # nur noch eine ältere Kopie des Schlüsselbunds
        old = (world.keys / "ring").read_bytes()
        cli(world, "rotate")
        (world.keys / "ring").write_bytes(old)
    else:
        world.db.fetch("ALTER TABLE immo.revisions DISABLE TRIGGER USER")
        world.db.fetch("UPDATE immo.revisions SET document = set_byte(document, 99, get_byte(document, 99) # 1)")
    assert "heutiger Stand ist nicht lesbar" in world.cli("restore", str(file))
    files = scan_files(world)
    if damage == "alles":
        identity = world.identity(file)
        assert "anderen Schlüsselbund" in world.cli("restore", str(file))
        out = world.cli("restore", str(file), "--confirm", identity, "--no-safety-backup", code=1)
        assert "--other-key" in out and scan_files(world) == files
    assert "--no-safety-backup" in world.restore(file, *other, code=1)
    if damage == "alles":
        out = world.restore(file, "--project", t.project, "--replace", "--no-safety-backup", code=1)
        assert "anderen Schlüssel" in out
    assert scan_files(world) == files
    world.restore(file, "--no-safety-backup", *other)
    if damage != "alles":  # was noch stimmt, bleibt unberührt und passt weiter zur aufgehobenen Datenbank
        assert scan_files(world) == files
    if damage == "alles":  # Dateien von Freigaben, die niemand mehr lesen kann; `status` nennt sie
        named = cli(world, "status", code=3)
        for line in named.splitlines():
            if line.startswith("Nicht verschlüsselt oder unbekannter Schlüssel: "):
                (world.settings.storage_root / line.split(": ")[1]).unlink()
    with world.api() as env:
        assert content(env, t) == before and status(env, t, f"/v1/assets/{asset}/original") == 200


# --- 11, 12, 13: neuer Rechner, Löschschutz


def test_interrupted_restore_with_an_outdated_keyring(world: World) -> None:
    """Danach räumt die aktuelle Kopie auf, auch nach einem Wechsel des Backup-Schlüssels."""
    with world.api() as env:
        t, asset = filled(env)
        before = content(env, t)
    file, ring = world.backup(), world.keys / "ring"
    old = ring.read_bytes()
    cli(world, "rotate")
    cli(world, "rotate-backup-key")
    current = ring.read_bytes()
    ring.write_bytes(old)
    world.cli("restore", str(file), "--confirm", world.identity(file), "--no-safety-backup", "--other-key", code=-9,
              before="import immo_api.storage as s\nreal = s.FileStore.write\nleft = [3]\nasync def f(self, key, chunks):\n"
              "    left[0] -= 1\n    async def half():\n        yield b'x' * 600_000\n        os.kill(os.getpid(), 9)\n"
              "    await real(self, key, chunks if left[0] else half())\ns.FileStore.write = f")
    parts = world.settings.storage_root / "parts"
    assert [p.stat().st_size > 2 * BLOCK for p in parts.iterdir()] == [True]
    ring.write_bytes(current)
    assert "nichts zu tun" not in world.cli("recover") and not list(parts.iterdir())
    world.restore(file, "--no-safety-backup")
    with _with_ring(world).api() as env:
        assert content(env, t) == before and status(env, t, f"/v1/assets/{asset}/original") == 200


def sealed_state(key: bytes, state: dict[str, Any]) -> str:
    text = json.dumps(state)
    return f"{_seal(key, text)}\n{text}"


def test_a_former_backup_key_cannot_have_databases_dropped(world: World) -> None:
    """Er öffnet noch frühere Backups; wer ihn kennt und ins Backup-Ziel schreibt, darf damit nichts löschen lassen."""
    with world.api() as env:
        filled(env)
    cli(world, "rotate-backup-key")
    name, before, file = world.db.name, world.fingerprint(), world.folder / ".restore.json"
    good = {"live": name, "staging": f"{name}_restore_0123abcd", "old": f"{name}_before_0123abcd", "exists": True,
            "files": [], "limit": None, "safety": True, "journalLost": False, "writing": False}
    for change in ({"staging": name}, {"staging": "postgres"}, {"old": name}, {"old": f"{name}_before_ffffffff"},
                   {"exists": False}):
        file.write_text(sealed_state(world.backup_key, good | change))
        for command in ("recover", "create"):
            assert "fremde Datenbanken" in world.cli(command, code=1)
        assert world.fingerprint() == before
    file.write_text(sealed_state(world.backup_key, good))
    assert "aufgeräumt" in world.cli("recover") and world.fingerprint() == before


def test_restore_on_a_new_machine(world: World, tmp_path: Path) -> None:
    """Mitgenommen werden Backups, Löschjournal, Schlüsselbund und Passphrase; Datenbank und Ablage sind neu."""
    with world.api() as env:
        t, asset = filled(env)
        gone = env.ok(t.users["owner"], "POST", f"/v1/organizations/{t.org}/projects", json={"name": "Weg"})["id"]
    file = world.backup()
    with world.api() as env:
        assert env.call(t.users["owner"], "DELETE", f"/v1/projects/{gone}").status_code < 300
        before = content(env, t)
    cli(world, "rotate")  # auch wenn der Datenschlüssel inzwischen gewechselt hat
    world.lose_database()
    shutil.rmtree(world.settings.storage_root)
    world.restore(file)
    now = _with_ring(world)
    assert _keys_in_use(world) == {now.settings.vault.active}
    assert scan(datafiles(world.db), [SECRET.encode(), *MARKERS]) == []
    with now.api() as env:
        assert content(env, t) == before
        assert status(env, t, f"/v1/projects/{gone}/buildings") == 404
        assert status(env, t, f"/v1/assets/{asset}/original") == status(env, t, f"/v1/assets/{asset}/preview") == 200


# --- 9, 10, 16: Umstellung eines unverschlüsselten Bestands


def plain_copy(world: World, plain: Database, root: Path, t: Tenant, store: Any) -> None:
    """Derselbe Bestand unverschlüsselt im Schema 0007, wie ihn die vorige Programmversion hinterliess."""
    for name, _ in list(store.stored()):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        with (world.settings.storage_root / name).open("rb") as file:
            (root / name).write_bytes(b"".join(VAULT.read_file(name, file)))
    known = {VAULT.person(world.settings.issuer, s): s for s in t.users.values()}

    async def copy() -> None:
        admin = await asyncpg.connect(**plain.params("postgres", "postgres"))
        await admin.execute(f"CREATE DATABASE {plain.name} OWNER immo_owner")
        await admin.close()
        owner = await asyncpg.connect(**plain.params("immo_owner"))
        await migrate(owner, only=PLAIN)
        await owner.close()
        source, target = [await asyncpg.connect(**d.params("postgres")) for d in (world.db, plain)]
        await attach(source, VAULT)
        await target.execute("SET session_replication_role = replica")
        for table, names in (await tables(source)).items():
            for row in await source.fetch(f"SELECT {', '.join(names)} FROM immo.{table}"):
                values = dict(row)
                if table == "users":
                    values["subject"] = known.get(values["subject"], values["subject"])
                await target.execute(f"INSERT INTO immo.{table} ({', '.join(names)}) OVERRIDING SYSTEM VALUE VALUES "
                                     f"({', '.join(f'${n + 1}' for n in range(len(names)))})", *values.values())
        for table in ("audit_log", "deletion_journal"):
            await target.execute(f"SELECT setval(pg_get_serial_sequence('immo.{table}', 'id'), "
                                 f"(SELECT max(id) FROM immo.{table}))")
        await source.close()
        await target.close()

    _run(copy())


@pytest.fixture
def legacy(world: World, tmp_path: Path) -> Iterator[tuple[World, dict[str, str], Tenant, str, Any]]:
    """Unverschlüsselter Bestand mit echten Inhalten und einer Löschung; `world` bekommt ein leeres Ziel."""
    root, plain = tmp_path / "klartext", Database(world.db.host, world.db.name + "_alt")
    with world.api() as env:
        t, asset = filled(env)
        gone = env.ok(t.users["owner"], "POST", f"/v1/organizations/{t.org}/projects", json={"name": "Weg"})["id"]
        assert env.call(t.users["owner"], "DELETE", f"/v1/projects/{gone}").status_code < 300
        before = content(env, t)
        plain_copy(world, plain, root, t, env.app.state.store)
    world.lose_database()
    shutil.rmtree(world.settings.storage_root)
    yield world, {"IMMO_PLAIN_ADMIN_DATABASE_URL": plain.url("postgres"), "IMMO_PLAIN_STORAGE_ROOT": str(root)}, t, asset, before
    world.settings.storage_root.mkdir(exist_ok=True)  # beides räumt `world` auf


def _snapshot(source: dict[str, str], db: Database) -> Any:
    root = Path(source["IMMO_PLAIN_STORAGE_ROOT"])
    names = [r[0] for r in db.fetch("SELECT relname::text FROM pg_class WHERE relnamespace = 'immo'::regnamespace "
                                    "AND relkind = 'r' ORDER BY 1")]
    return ({n: db.fetch(f"SELECT md5(coalesce(string_agg(t::text, '|' ORDER BY t::text), '')) FROM immo.{n} t")[0][0]
             for n in names}, {p: p.read_bytes() for p in root.rglob("*") if p.is_file()})


def test_conversion_needs_consent_and_keeps_everything(legacy: Any) -> None:
    world, source, t, asset, before = legacy
    plain = Database(world.db.host, world.db.name + "_alt")
    untouched = _snapshot(source, plain)
    # der alte Bestand startet nicht mehr, und keine Migration wandelt ihn nebenbei um
    code, out = _start(world, IMMO_DATABASE_URL=plain.url("immo_app"))
    assert code != 0 and "Die Datenbank ist nicht verschlüsselt" in out

    async def migration() -> None:
        owner = await asyncpg.connect(**plain.params("immo_owner"))
        try:
            await migrate(owner)
        finally:
            await owner.close()

    with pytest.raises((asyncpg.ObjectNotInPrerequisiteStateError, asyncpg.CheckViolationError)):
        _run(migration())

    plan = cli(world, "convert", **source)
    identity = plan.split("--confirm ")[1].split()[0]
    assert "Nichts geändert" in plan and world.files() == [] and world.databases() == {plain.name}
    assert "Zustimmung passt nicht" in cli(world, "convert", "--confirm", "abc", code=1, **source)
    assert world.files() == [] and _snapshot(source, plain) == untouched

    out = cli(world, "convert", "--confirm", identity, **source)
    assert "Verschlüsselt übernommen und verglichen" in out and "UNVERSCHLÜSSELTE Bestand besteht noch" in out
    assert _snapshot(source, plain) == untouched and len(world.files()) == 1
    assert _keys_in_use(world) == {VAULT.active}
    with world.api() as env:
        assert content(env, t) == before
        assert status(env, t, f"/v1/assets/{asset}/original") == status(env, t, f"/v1/assets/{asset}/preview") == 200
    assert '"action": "convert"' in world.cli("history") or "convert" in world.cli("history")
    assert "gibt es schon" in cli(world, "convert", "--confirm", identity, code=1, **source)
    # Restprüfung: im alten Bestand gefunden, im neuen nicht
    assert scan(Path(source["IMMO_PLAIN_STORAGE_ROOT"]), [b"\x89PNG"])
    assert scan(world.settings.storage_root, [b"\x89PNG", SECRET.encode()]) == []


@pytest.mark.parametrize("where", ["r._load", "r._write_files", "e.compare"])
def test_interrupted_conversion_leaves_the_old_stock(legacy: Any, where: str) -> None:
    world, source, t, _, before = legacy
    plain = Database(world.db.host, world.db.name + "_alt")
    untouched = _snapshot(source, plain)
    identity = cli(world, "convert", **source).split("--confirm ")[1].split()[0]
    module, name = where.split(".")
    cli(world, "convert", "--confirm", identity, code=-9, **source,
        before=f"real = {where}\nasync def stop(*a, **k):\n    await real(*a, **k)\n    {KILL}\n{module}.{name} = stop")
    assert _snapshot(source, plain) == untouched
    # Rest des Versuchs entfernen, wie dev.py es tut, dann wiederholen
    for name in world.databases() - {plain.name}:
        Database(world.db.host, "postgres").fetch(f'DROP DATABASE "{name}" WITH (FORCE)')
    shutil.rmtree(world.settings.storage_root, ignore_errors=True)
    (world.folder / ".restore.json").unlink(missing_ok=True)
    cli(world, "convert", "--confirm", identity, **source)
    with world.api() as env:
        assert content(env, t) == before


@pytest.mark.parametrize("change", [
    "UPDATE immo.projects SET created_at = created_at + interval '1 second'", "DELETE FROM immo.hints", "Datei"])
def test_conversion_notices_any_difference(legacy: Any, change: str) -> None:
    """Der Vergleich ist die letzte Sperre, bevor der Klartext gelöscht werden darf."""
    world, source, _, _, _ = legacy
    identity = cli(world, "convert", **source).split("--confirm ")[1].split()[0]
    if change == "Datei":
        act = "    p = next((new.storage_root).glob('*/preview/*')); n = p.relative_to(new.storage_root).as_posix()\n" \
              "    f = p.open('wb'); w = new.vault.file_writer(n, f); w.write(b'anders'); w.close(); f.close()\n"
    else:
        act = f"    async with new.connect() as c: await c.execute({change!r})\n"
    out = cli(world, "convert", "--confirm", identity, code=1, **source,
              before=f"real = e.compare\nasync def f(old, new):\n{act}    return await real(old, new)\ne.compare = f")
    assert "Vergleich gescheitert" in out


def test_conversion_refuses_incomplete_stock(legacy: Any) -> None:
    world, source, _, _, _ = legacy
    victim = next(p for p in Path(source["IMMO_PLAIN_STORAGE_ROOT"]).rglob("*") if p.parent.name == "preview")
    data = victim.read_bytes()
    victim.unlink()
    plan = cli(world, "convert", **source)
    assert "1 Dateien fehlen" in plan
    identity = plan.split("--confirm ")[1].split()[0]
    assert "fehlen 1 Dateien" in cli(world, "convert", "--confirm", identity, code=1, **source)
    assert world.files() == [] and data


# --- 10, 14, 16: die ganze Umgebung über dev.py


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class DevDatabase(Database):
    def params(self, user: str, database: str | None = None) -> dict[str, Any]:
        return super().params(user, database) | {"port": 54330}


class Dev:
    """`infra/dev/dev.py` mit eigenem Verzeichnis."""

    def __init__(self, home: Path) -> None:
        self.home, self.ports = home, (_port(), _port())
        self.environment = {**os.environ, "IMMO_DEV_HOME": str(home), "PYTHONDONTWRITEBYTECODE": "1",
                            "IMMO_KEYRING_PASSPHRASE_FILE": passphrase_file()}

    def run(self, *arguments: str, code: int = 0, **environment: str) -> str:
        done = subprocess.run([sys.executable, "-B", str(ROOT / "infra/dev/dev.py"), *arguments], text=True,
                              env=self.environment | environment, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=100)
        assert (done.returncode != 0) == bool(code), done.stdout
        return done.stdout

    def start(self, *arguments: str) -> subprocess.Popen[str]:
        log = (self.home.parent / "dev.log").open("w")
        child = subprocess.Popen([sys.executable, "-B", str(ROOT / "infra/dev/dev.py"), "--api-port", str(self.ports[0]),
                                  "--token-port", str(self.ports[1]), *arguments], env=self.environment, stdin=subprocess.DEVNULL,
                                 text=True, stdout=log, stderr=subprocess.STDOUT)
        for _ in range(300):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.ports[0]}/v1/me")
            except urllib.error.HTTPError:
                return child
            except OSError:
                assert child.poll() is None, (self.home.parent / "dev.log").read_text()
                time.sleep(0.1)
        raise AssertionError("startet nicht")

    def call(self, method: str, path: str, data: Any = None) -> Any:
        def fetch(url: str, body: Any, token: str = "") -> Any:
            request = urllib.request.Request(url, json.dumps(body).encode() if body is not None else None, method=method
                                             if token else "POST", headers={"Content-Type": "application/json"} | (
                                                 {"Authorization": f"Bearer {token}"} if token else {}))
            with urllib.request.urlopen(request) as answer:
                return json.loads(answer.read() or b"null")

        got = fetch(f"http://127.0.0.1:{self.ports[1]}/nur-entwicklung/token", {"subject": "anna"})
        return fetch(f"http://127.0.0.1:{self.ports[0]}{path}", data, got["accessToken"])


def _stop(child: subprocess.Popen[str]) -> None:
    child.send_signal(signal.SIGINT)
    child.wait(40)


@pytest.fixture
def dev() -> Iterator[Dev]:
    base = Path("/tmp") / f"immo-dev-test-{os.getpid()}-{time.monotonic_ns()}"
    base.mkdir(mode=0o711)
    d = Dev(base / "home")
    yield d
    for part in ("pg", "pg.new", "pg.plain"):  # nur nach einem gescheiterten Test läuft hier noch etwas
        pid = d.home / part / "data/postmaster.pid"
        if pid.exists():
            os.kill(int(pid.read_text().split()[0]), signal.SIGINT)
    shutil.rmtree(base)


def test_development_environment_is_encrypted_from_the_start(dev: Dev) -> None:
    assert "Passphrase fehlt" in dev.run(code=1, IMMO_KEYRING_PASSPHRASE_FILE="")
    assert not (dev.home / "pg").exists()
    child = dev.start()
    try:
        org = dev.call("POST", "/v1/organizations", {"name": SECRET})
        assert SECRET in json.dumps(dev.call("GET", "/v1/me"))
        # die Passphrase steht in keinem Prozess, der sie weitergibt
        for proc in Path("/proc").glob("[0-9]*"):
            try:
                seen = (proc / "cmdline").read_bytes() + (proc / "environ").read_bytes()
            except OSError:
                continue
            assert PASSPHRASE.encode() not in seen
    finally:
        _stop(child)
    assert org and {p.name for p in (dev.home / "keys").iterdir()} >= {"keyring.json"}
    assert not list((dev.home / "keys").glob("*.key"))
    assert scan(dev.home, [SECRET.encode(), PASSPHRASE.encode()]) == []
    assert SECRET not in (dev.home.parent / "dev.log").read_text()
    assert "Inhalte verschlüsselt" in dev.run("keys", "status")
    dev.run("backup", "create")
    ring = dev.home / "keys/keyring.json"
    ring.rename(dev.home / "weg")
    assert "fehlt" in dev.run(code=1)
    shutil.rmtree(dev.home / "pg")  # neuer Rechner, Schlüsselbund vergessen: kein neuer entsteht
    assert "fehlt" in dev.run("backup", "list", code=1) and not ring.exists()
    (dev.home / "weg").rename(ring)
    file = next((dev.home / "backups").glob("*.immobak"))
    plan = dev.run("backup", "restore", str(file))
    dev.run("backup", "restore", str(file), "--confirm", plan.split("--confirm ")[1].split()[0])
    child = dev.start()
    try:
        assert SECRET in json.dumps(dev.call("GET", "/v1/me"))
    finally:
        _stop(child)


#: Lädt dev.py, ohne es zu starten
LOAD = f"import importlib.util as u; s = u.spec_from_file_location('dev', '{ROOT}/infra/dev/dev.py'); " \
       "d = u.module_from_spec(s); s.loader.exec_module(d); import sys, os, signal, asyncio, shutil; " \
       "sys.path[:0] = d.PYTHONPATH.split(os.pathsep)\n"


def _code(dev: Dev, code: str, *arguments: str, killed: bool = False) -> str:
    done = subprocess.run([sys.executable, "-B", "-c", LOAD + code, *arguments], env=dev.environment, text=True,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=100)
    assert done.returncode == (-9 if killed else 0), done.stdout
    return done.stdout


def _old_home(dev: Dev, world: World) -> tuple[Tenant, Any]:
    """Entwicklungsumgebung, wie sie die vorige Programmversion hinterliess: Klartext und Schlüsseldateien."""
    _code(dev, "d.private_home(); d.start_database(); asyncio.run(d.prepare_roles(d.HOME / 'pg'))")
    with world.api() as env:
        t, _ = filled(env)
        before = content(env, t)
        plain_copy(world, DevDatabase(str(dev.home / "pg"), "immo"), dev.home / "objects", t, env.app.state.store)
    _code(dev, "d.stop_database()")
    (dev.home / "keys").mkdir(mode=0o700)
    for name, key in (("storage", world.settings.storage_key), ("journal", world.settings.journal_key),
                      ("backup", world.backup_key)):
        (dev.home / f"keys/{name}.key").write_bytes(key)
    if world.settings.journal_file.exists():
        shutil.copytree(world.settings.journal_file.parent, dev.home / "journal")
    return t, before


def _leftovers(dev: Dev) -> list[str]:
    return [p.name for p in (*dev.home.glob("*.new"), *dev.home.glob("*.plain"), *dev.home.glob("keys/*.key"))]


def test_development_environment_is_converted_only_with_consent(dev: Dev, world: World) -> None:
    _old_home(dev, world)
    needles = [SECRET.encode(), b"Geheim", world.settings.journal_key, world.backup_key, *MARKERS]
    assert scan(dev.home / "pg", needles)
    assert "encrypt" in dev.run(code=1) and not (dev.home / "keys/keyring.json").exists()
    assert "encrypt" in dev.run("backup", "create", code=1)
    plan = dev.run("encrypt")
    assert "Nichts geändert" in plan and _leftovers(dev) and not (dev.home / "keys/keyring.json").exists()
    identity = plan.split("--confirm ")[1].split()[0]
    assert "Zustimmung passt nicht" in dev.run("encrypt", "--confirm", "falsch", code=1)
    assert not (dev.home / "keys/keyring.json").exists() and not (dev.home / "pg.new").exists()
    assert scan(dev.home / "pg", needles)
    # Findet die Suche im neuen Bestand Klartext, wird nicht umgeschaltet
    found = subprocess.run([sys.executable, "-B", "-c", LOAD + "import immo_api.encryption as e\n"
                            f"e.scan = lambda *a: ['x']\nd.encrypt(['--confirm', '{identity}'])"], env=dev.environment,
                           text=True, capture_output=True, timeout=100)
    assert "Unverschlüsselte Inhalte im neuen Bestand" in found.stderr and scan(dev.home / "pg", needles)
    # abgebrochen, während der neue Bestand entsteht
    _code(dev, "real = d.tool\ndef tool(*a, **k):\n    real(*a, **k)\n    os.kill(os.getpid(), 9)\nd.tool = tool\n"
               f"d.encrypt(['--confirm', '{identity}'])", killed=True)
    assert "der bisherige Bestand ist unverändert" in dev.run(code=1)
    out = dev.run("encrypt", "--confirm", identity)
    assert "Umstellung abgeschlossen" in out and _leftovers(dev) == []
    assert scan(dev.home, needles) == []
    assert json.loads((dev.home / "encryption.json").read_text())["phase"] == "done"
    child = dev.start()
    _stop(child)
    assert "Alles gelesen und geprüft" in dev.run("keys", "status", "--full")
    assert "schon verschlüsselt" in dev.run("encrypt", code=1)
    dev.run("backup", "create")


@pytest.mark.parametrize("step", range(1, 7))
def test_switch_continues_after_every_interruption(dev: Dev, step: int) -> None:
    """Umschalten ohne Mischzustand: Abbruch vor jedem Umbenennen und Löschen, dann Fortsetzung. Klartext geht erst, wenn
    sich das Neue mit dem Schlüsselbund lesen lässt."""
    _code(dev, "d.private_home()")
    for part in ("pg", "objects"):
        (dev.home / part).mkdir()
        (dev.home / part / "alt").write_text("Klartext")
        (dev.home / f"{part}.new").mkdir()
        (dev.home / f"{part}.new/neu").write_text("")
    (dev.home / "keys").mkdir()
    ring = Keyring.create(dev.home / "keys/keyring.json", PASSPHRASE)
    (dev.home / "keys/storage.key").write_text("Klartext")
    # die Prüfung des Neuen hat ihren eigenen Test; hier zählen Reihenfolge und Fortsetzung
    stub = "d.start_database = d.stop_database = lambda *a: None; d.tool = lambda *a, **k: 0\n"
    _code(dev, stub + f"left = [{step}]\ndef guard(real):\n    def f(*a, **k):\n        left[0] -= 1\n"
               "        if not left[0]: os.kill(os.getpid(), 9)\n        return real(*a, **k)\n    return f\n"
               "d.Path.rename = guard(d.Path.rename); d.shutil.rmtree = guard(d.shutil.rmtree)\n"
               "d.note_change(phase='switching', id='x'); d.finish_change(*d.unlock(may_create=False))", killed=True)
    for command in ([], ["backup", "list"], ["keys", "status"]):
        assert "nicht abgeschlossen" in dev.run(*command, code=1)
    if step < 6:
        kept = dev.home / "weg"
        ring.path.rename(kept)
        assert "fehlt" in dev.run("encrypt", code=1)  # ohne Schlüsselbund wird nichts gelöscht
        kept.rename(ring.path)
        failed = subprocess.run([sys.executable, "-B", "-c", LOAD + stub + "d.tool = lambda *a, **k: 1\nd.encrypt([])"],
                                env=dev.environment, text=True, capture_output=True, timeout=60)
        assert "wurde NICHT gelöscht" in failed.stderr and scan(dev.home, [b"Klartext"])
    assert "Umstellung abgeschlossen" in _code(dev, stub + "d.encrypt([])")
    assert _leftovers(dev) == [] and scan(dev.home, [b"Klartext"]) == []
    assert (dev.home / "pg/neu").exists() and (dev.home / "objects/neu").exists()


def test_reset_after_an_unfinished_conversion(dev: Dev, world: World) -> None:
    """Auch dann bleiben keine Schlüssel im Klartext und kein halber Bestand liegen."""
    _old_home(dev, world)
    identity = dev.run("encrypt").split("--confirm ")[1].split()[0]
    _code(dev, "d.tool = lambda *a, **k: os.kill(os.getpid(), 9)\n" f"d.encrypt(['--confirm', '{identity}'])", killed=True)
    assert set(_leftovers(dev)) >= {"pg.new", "journal.key", "backup.key"}
    _stop(dev.start("--reset"))
    assert _leftovers(dev) == [] and not (dev.home / "encryption.json").exists()
    assert scan(dev.home, [SECRET.encode(), world.backup_key]) == []


def test_plain_key_files_go_once_the_stock_is_encrypted(dev: Dev) -> None:
    _stop(dev.start())
    ring = Keyring.unlock(dev.home / "keys/keyring.json", PASSPHRASE)
    for name, value in (("journal", ring.journal), ("storage", b"egal"), ("backup", b"fremd" * 8)):
        (dev.home / f"keys/{name}.key").write_bytes(value)
    out = dev.run("backup", "list")
    assert "backup.key liegt im Klartext" in out and _leftovers(dev) == ["backup.key"]
