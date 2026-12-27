#!/usr/bin/env python3
"""NUR ENTWICKLUNG: startet PostgreSQL, Migrationen, Token-Aussteller und API auf 127.0.0.1.

    python infra/dev/dev.py            Start; Strg-C beendet alles, die Daten bleiben erhalten
    python infra/dev/dev.py --reset    vorher alle Entwicklungsdaten löschen; Backups und Löschjournal bleiben
    python infra/dev/dev.py backup ... Backup und Wiederherstellung, siehe infra/README.md
    python infra/dev/dev.py keys ...   Schlüsselbund: status, passphrase, recovery-code, rotate, rotate-backup-key
    python infra/dev/dev.py encrypt    unverschlüsselten Bestand von früher umstellen; zeigt zuerst nur, was geschähe

Beim ersten Start entsteht der Schlüsselbund mit einer Passphrase; ohne sie startet nichts. Ohne Terminal kommt sie aus
IMMO_KEYRING_PASSPHRASE_FILE. Daten und Schlüssel liegen ausserhalb des Repositorys (IMMO_DEV_HOME). PostgreSQL ist nur
über einen Unix-Socket in einem privaten Verzeichnis erreichbar und fragt dort kein Passwort ab: nichts davon ist für
einen Betrieb geeignet.
"""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import asyncpg  # type: ignore[import-untyped]
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

ROOT = Path(__file__).resolve().parents[2]
PYTHONPATH = os.pathsep.join(str(ROOT / p) for p in (
    "packages/building-model/src", "packages/geometry/src", "packages/interior-engine/src", "services/api/src",
    "services/workers/floorplan/src"))
AS_ROOT = os.geteuid() == 0
HOME = Path(os.environ.get("IMMO_DEV_HOME") or (
    "/var/tmp/immo-dev" if AS_ROOT else Path.home() / ".local/share/immo-dev"))
PG_BIN = Path(os.environ.get("IMMO_PG_BIN", "/usr/lib/postgresql/16/bin"))
PG_PORT = 54330
MARKER = "nur-entwicklung"
RING = HOME / "keys/keyring.json"
#: Schlüsseldateien im Klartext von vor der Verschlüsselung
OLD_KEYS = ("storage.key", "journal.key", "backup.key")
#: Fortschritt der Umstellung
CHANGE = HOME / "encryption.json"


def private_home() -> None:
    """Eigenes Verzeichnis; ein fremdes oder unbekanntes wird weder benutzt noch gelöscht."""
    if HOME.is_symlink() or (HOME.exists() and (HOME.stat().st_uid != os.geteuid() or not (HOME / MARKER).exists())):
        sys.exit(f"{HOME} ist kein Entwicklungsverzeichnis dieses Skripts")
    if not HOME.exists():
        HOME.mkdir(mode=0o711, parents=True)
        (HOME / MARKER).touch()


def only_instance() -> int:
    """Sperre bis Programmende; ein übriggebliebener Server eines abgestürzten Laufs wird beendet."""
    lock = os.open(HOME / MARKER, os.O_RDWR)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("Umgebung läuft bereits")
    for part in ("pg", "pg.new"):
        if (HOME / part / "data/postmaster.pid").exists():
            try:
                stop_database(HOME / part)
            except subprocess.CalledProcessError:
                pass  # nur eine veraltete PID-Datei
    return lock


def postgres(*command: str) -> None:
    """Als root läuft der Server als `nobody`; PostgreSQL verweigert root."""
    drop = ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups", "--"] if AS_ROOT else []
    subprocess.run([*drop, str(PG_BIN / command[0]), *command[1:]], cwd=HOME, check=True,
                   stdout=subprocess.DEVNULL)


def stop_database(pg: Path = HOME / "pg") -> None:
    postgres("pg_ctl", "-D", str(pg / "data"), "-m", "fast", "-w", "stop")


def start_database(pg: Path = HOME / "pg") -> None:
    if not pg.exists():
        pg.mkdir(mode=0o700)
        if AS_ROOT:
            os.chown(pg, 65534, 65534)
        postgres("initdb", "-D", str(pg / "data"), "-U", "postgres", "-A", "trust", "-E", "UTF8")
    postgres("pg_ctl", "-D", str(pg / "data"), "-l", str(pg / "log"), "-w", "start",
             "-o", f"-k {pg} -p {PG_PORT} -c listen_addresses=''")


def database_url(user: str, pg: Path = HOME / "pg") -> str:
    return f"postgresql://{user}@/immo?host={quote(str(pg), safe='')}&port={PG_PORT}"


async def prepare_roles(pg: Path) -> None:
    admin = await asyncpg.connect(host=str(pg), port=PG_PORT, user="postgres", database="postgres")
    try:
        if not await admin.fetchval("SELECT 1 FROM pg_roles WHERE rolname = 'immo_owner'"):
            roles = ROOT / "services/api/migrations/bootstrap_roles.sql"
            await admin.execute(roles.read_text(encoding="utf-8"))
    finally:
        await admin.close()


async def prepare_database(journal_key: bytes) -> None:
    from immo_api.journal import Journal, JournalError, adopt
    from immo_api.migrate import migrate

    await prepare_roles(HOME / "pg")
    admin = await asyncpg.connect(host=str(HOME / "pg"), port=PG_PORT, user="postgres", database="postgres")
    try:
        if not await admin.fetchval("SELECT 1 FROM pg_database WHERE datname = 'immo'"):
            await admin.execute("CREATE DATABASE immo OWNER immo_owner")
    finally:
        await admin.close()
    owner = await asyncpg.connect(database_url("immo_owner"))
    try:
        print("Migrationen:", await migrate(owner) or "aktuell")
    except (asyncpg.ObjectNotInPrerequisiteStateError, asyncpg.CheckViolationError):
        sys.exit("Der Bestand ist noch unverschlüsselt; so startet nichts. Umstellen: python infra/dev/dev.py encrypt")
    finally:
        await owner.close()
    # Nach --reset oder auf einem neuen Rechner: Die leere Datenbank kennt das vorhandene Löschjournal noch nicht.
    root = await asyncpg.connect(database_url("postgres"))
    try:
        async with root.transaction():
            await adopt(root, Journal(HOME / "journal/deletions.jsonl", journal_key))
    except JournalError as error:  # die API lehnt den Start damit ab; Wiederherstellen muss möglich bleiben
        print(f"{error}. Siehe docs/architecture/BACKUP_RESTORE.md", file=sys.stderr)
    finally:
        await root.close()


def write_secret(path: Path, content: bytes) -> None:
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
        file.write(content)


def create_keys(folder: Path) -> None:
    folder.mkdir(mode=0o700, exist_ok=True)
    if (folder / "token-private.pem").exists():
        return
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    write_secret(folder / "token-private.pem", key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    write_secret(folder / "token-public.pem", key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))


def unlock(*, may_create: bool) -> tuple[Any, str]:
    """Schlüsselbund und Passphrase; `may_create`: beim ersten Start ohne vorhandene Datenbank."""
    from immo_api import encryption, keyring

    try:
        if not RING.exists():
            used = any(HOME.glob("journal/*")) or any(Path(backup_environment()["IMMO_BACKUP_DIR"]).glob("immo-*"))
            if not may_create or (HOME / "pg").exists() or (used and not (RING.parent / "journal.key").exists()):
                sys.exit(f"Schlüsselbund {RING} fehlt. Ein verschlüsselter Bestand braucht seine Kopie; einen "
                         "unverschlüsselten von früher stellt `python infra/dev/dev.py encrypt` um")
            return new_ring()
        secret = keyring.read_secret("IMMO_KEYRING_PASSPHRASE_FILE", "Passphrase des Schlüsselbunds", RING)
        return keyring.Keyring.unlock(RING, secret), secret
    except (keyring.KeyringError, encryption.SealError) as error:
        sys.exit(f"Fehler: {error}")


def new_ring() -> tuple[Any, str]:
    """Übernimmt bisherige Schlüssel, damit Löschjournal und ältere Backups lesbar bleiben."""
    from immo_api import encryption

    secret = encryption.new_passphrase(RING)
    old = {name: path if (path := RING.parent / name).exists() else None for name in OLD_KEYS}
    return encryption.set_up(RING, secret, journal=old["journal.key"], backup=old["backup.key"]), secret


def remove_old_keys(ring: Any) -> None:
    """Schlüsseldateien im Klartext, sobald der Bestand verschlüsselt und ihr Inhalt im Schlüsselbund ist."""
    known = {"storage.key": None, "journal.key": [ring.journal], "backup.key": ring.backup}
    for name in OLD_KEYS:
        path = RING.parent / name
        if not path.exists():
            continue
        if (keys := known[name]) is not None and path.read_bytes() not in keys:  # storage.key signierte nur Uploads
            print(f"ACHTUNG: {path} liegt im Klartext und steht nicht im Schlüsselbund; Herkunft klären und entfernen")
        else:
            path.unlink()


def start(command: list[str], environment: dict[str, str], secret: str) -> subprocess.Popen[bytes]:
    """Kindprozess; die Passphrase erhält er durch eine Pipe, nie als Argument, Umgebungsvariable oder Datei."""
    reading, writing = os.pipe()
    try:
        os.write(writing, secret.encode())
        os.close(writing)
        return subprocess.Popen(command, pass_fds=[reading],
                                env={**environment, "IMMO_KEYRING_PASSPHRASE_FILE": f"/dev/fd/{reading}"})
    finally:
        os.close(reading)


def tool(module: str, *arguments: str, secret: str, **environment: str) -> int:
    return start([sys.executable, "-m", f"immo_api.{module}", *arguments], backup_environment() | environment,
                 secret).wait()


def backup_environment() -> dict[str, str]:
    return {**os.environ, "PYTHONPATH": PYTHONPATH, "IMMO_ADMIN_DATABASE_URL": database_url("postgres"),
            "IMMO_STORAGE_ROOT": str(HOME / "objects"), "IMMO_JOURNAL_FILE": str(HOME / "journal/deletions.jsonl"),
            "IMMO_KEYRING_FILE": str(RING),
            "IMMO_BACKUP_DIR": os.environ.get("IMMO_BACKUP_DIR") or str(HOME / "backups")}


def backup(module: str, arguments: list[str]) -> None:
    """`immo_api.backup` oder `.encryption` mit den Pfaden dieser Umgebung; startet die Datenbank, falls sie nicht läuft."""
    private_home()
    if {"-h", "--help"} & {*arguments} or not arguments:
        sys.exit(subprocess.run([sys.executable, "-m", f"immo_api.{module}", *arguments], env=backup_environment()).returncode)
    refuse_unfinished()
    lock = os.open(HOME / MARKER, os.O_RDWR)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        running = False
    except BlockingIOError:
        running = True  # Umgebung läuft: Backups gehen, eine Wiederherstellung weist das Werkzeug ab
    finally:
        os.close(lock)
    if not running:
        only_instance()
    ring, secret = unlock(may_create=not running)
    if not running:
        start_database()
    try:
        if not running:
            # sonst fehlt die Datenbank vielleicht nur vorübergehend: nichts Leeres anlegen
            if tool("backup", "recover", secret=secret) == 0:
                asyncio.run(prepare_database(ring.journal))
                remove_old_keys(ring)
        code = tool(module, *arguments, secret=secret)
    except KeyboardInterrupt:
        code = 130
    finally:
        if not running:
            stop_database()
    sys.exit(code)


def change() -> dict[str, Any]:
    return dict(json.loads(CHANGE.read_text(encoding="utf-8"))) if CHANGE.exists() else {}


def note_change(**facts: Any) -> None:
    from immo_api.storage import sync_folders

    part = CHANGE.with_suffix(".neu")
    with part.open("w", encoding="utf-8") as file:
        json.dump(facts, file, ensure_ascii=False, indent=1)
        file.flush()
        os.fsync(file.fileno())
    os.replace(part, CHANGE)
    sync_folders(HOME, HOME)


def refuse_unfinished() -> None:
    if (phase := change().get("phase", "done")) != "done":
        sys.exit("Die Umstellung auf Verschlüsselung ist nicht abgeschlossen; zuerst: python infra/dev/dev.py encrypt"
                 + (" (der bisherige Bestand ist unverändert)" if phase == "building" else ""))


def encrypt(arguments: list[str]) -> None:
    """Baut einen zweiten, verschlüsselten Bestand auf, vergleicht ihn und ersetzt erst dann den bisherigen."""
    from immo_api import encryption
    from immo_api.backups import STATE, Place
    from immo_api.journal import Journal

    parser = argparse.ArgumentParser(prog="dev.py encrypt", description=encrypt.__doc__)
    parser.add_argument("--confirm", metavar="KENNUNG", help="ausdrückliche Zustimmung; Kennung aus der Ansicht")
    options = parser.parse_args(arguments)
    private_home()
    only_instance()
    phase = change().get("phase")
    if phase == "switching":
        finish_change(*unlock(may_create=False))
        return
    if not (HOME / "pg").exists():
        sys.exit("Kein Bestand vorhanden; ein neuer ist von Anfang an verschlüsselt")
    folder = Path(backup_environment()["IMMO_BACKUP_DIR"])
    if phase != "building" and (folder / STATE).exists():
        sys.exit("Eine Wiederherstellung wurde unterbrochen; zuerst mit der vorigen Programmversion `backup recover`")
    start_database()
    try:
        old_key = RING.parent / "journal.key"
        journal = Journal(HOME / "journal/deletions.jsonl", old_key.read_bytes() if old_key.exists() else bytes(32))
        facts = asyncio.run(encryption.inventory(Place(database_url("postgres"), HOME / "objects", journal, folder,
                                                       bytes(32), None)))
        if options.confirm is None:
            print(f"Unverschlüsselter Bestand in {HOME}: {sum(facts['rows'].values())} Zeilen, {facts['files']} Dateien "
                  f"({facts['bytes']} Byte), {len(facts['missing'])} Dateien fehlen.\n"
                  "Mit Zustimmung geschieht: Schlüsselbund anlegen; verschlüsseltes Backup; verschlüsselter Aufbau daneben; "
                  "Vergleich jeder Zeile und Datei; erst dann werden der unverschlüsselte Bestand und die bisherigen "
                  "Schlüsseldateien gelöscht. Freigabelinks enden, unfertige Uploads entfallen.\n"
                  f"Nichts geändert. Ausführen: python infra/dev/dev.py encrypt --confirm {facts['id']}")
            return
        if options.confirm != facts["id"]:  # vor allem anderen: ohne gültige Zustimmung ändert sich nichts
            sys.exit(f"Zustimmung passt nicht zum heutigen Bestand ({facts['id']}); erst ansehen, dann bestätigen")
        if RING.exists():
            ring, secret = unlock(may_create=False)
        else:
            ring, secret = new_ring()
        for part in ("pg.new", "objects.new"):  # Rest eines abgebrochenen Versuchs, nie in Gebrauch
            if (HOME / part).exists():
                shutil.rmtree(HOME / part)
        if phase == "building":  # gehört zu diesem Rest
            (folder / STATE).unlink(missing_ok=True)
        note_change(phase="building")
        (HOME / "objects.new").mkdir(mode=0o700)
        start_database(HOME / "pg.new")
        try:
            asyncio.run(prepare_roles(HOME / "pg.new"))
            code = tool("encryption", "convert", "--confirm", options.confirm, secret=secret,
                        IMMO_ADMIN_DATABASE_URL=database_url("postgres", HOME / "pg.new"),
                        IMMO_STORAGE_ROOT=str(HOME / "objects.new"),
                        IMMO_PLAIN_ADMIN_DATABASE_URL=database_url("postgres"),
                        IMMO_PLAIN_STORAGE_ROOT=str(HOME / "objects"))
        finally:
            stop_database(HOME / "pg.new")
        if code:
            sys.exit("Nicht umgestellt; der bisherige Bestand ist unverändert")
    except (encryption.BackupError, encryption.KeyringError) as error:
        sys.exit(f"Fehler: {error}")
    finally:
        stop_database()
    if found := encryption.scan(HOME / "pg.new"):
        sys.exit(f"Unverschlüsselte Inhalte im neuen Bestand ({found[0]}); nicht umgestellt")
    note_change(phase="switching", id=options.confirm)
    finish_change(ring, secret)


def finish_change(ring: Any, secret: str) -> None:
    """Umschalten und Unverschlüsseltes löschen; nach einem Abbruch an jeder Stelle fortsetzbar."""
    from immo_api.storage import sync_folders

    facts = change()
    for part in ("pg", "objects"):
        live, new, plain = HOME / part, HOME / f"{part}.new", HOME / f"{part}.plain"
        if new.exists():
            if live.exists():
                live.rename(plain)
            new.rename(live)
            sync_folders(HOME, HOME)
    # Der Klartext geht erst, wenn dieser Schlüsselbund das Neue nachweislich ganz öffnet
    start_database()
    try:
        code = tool("encryption", "status", "--full", secret=secret)
    finally:
        stop_database()
    if code:
        sys.exit("Der verschlüsselte Bestand lässt sich nicht ganz lesen. Der unverschlüsselte (*.plain) wurde NICHT gelöscht")
    for part in ("pg.plain", "objects.plain"):
        if (HOME / part).exists():
            shutil.rmtree(HOME / part)
    remove_old_keys(ring)
    left = [p.name for p in (*HOME.glob("*.plain"), *HOME.glob("*.new"), *(RING.parent / n for n in OLD_KEYS)) if p.exists()]
    if left:
        sys.exit(f"Noch nicht alles Unverschlüsselte entfernt: {', '.join(left)}")
    note_change(phase="done", id=facts.get("id"), at=datetime.now(UTC).isoformat())
    print(f"Umstellung abgeschlossen, vermerkt in {CHANGE}. Der unverschlüsselte Bestand ist gelöscht; auf dem Datenträger "
          "können Reste stehen, bis sie überschrieben sind. Dagegen hilft nur ein verschlüsselter Datenträger.\n"
          f"Jetzt eine Kopie von {RING} an einen zweiten Ort legen.")


def main() -> None:
    sys.path[:0] = PYTHONPATH.split(os.pathsep)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    if sys.argv[1:2] == ["backup"]:
        backup("backup", sys.argv[2:])
    if sys.argv[1:2] == ["keys"]:
        backup("encryption", sys.argv[2:])
    if sys.argv[1:2] == ["encrypt"]:
        encrypt(sys.argv[2:])
        return
    parser = argparse.ArgumentParser(description="Lokale Entwicklungsumgebung (nie für einen Betrieb)")
    parser.add_argument("--reset", action="store_true", help="alle Entwicklungsdaten vorher löschen")
    parser.add_argument("--api-port", type=int, default=8000)
    parser.add_argument("--token-port", type=int, default=8090)
    parser.add_argument("--web-origin", default="http://localhost:5173", help="erlaubter Ursprung der Web-App")
    parser.add_argument("--backup-every", type=float, metavar="STUNDEN", help="automatische Backups, solange dies läuft")
    parser.add_argument("--backup-keep", type=int, metavar="N", help="dabei nur die neuesten N Backups behalten")
    options = parser.parse_args()

    private_home()
    only_instance()
    if options.reset and change().get("phase") == "building":
        for part in ("pg.new", "objects.new"):
            shutil.rmtree(HOME / part, ignore_errors=True)
        (Path(backup_environment()["IMMO_BACKUP_DIR"]) / ".restore.json").unlink(missing_ok=True)  # von diesem Versuch
        CHANGE.unlink()
    refuse_unfinished()
    if options.reset:
        for part in ("pg", "objects"):  # Schlüssel und Löschjournal bleiben, sonst wären die Backups unbrauchbar
            shutil.rmtree(HOME / part, ignore_errors=True)
    keys = HOME / "keys"
    create_keys(keys)
    ring, secret = unlock(may_create=True)
    issuer = f"http://127.0.0.1:{options.token_port}/nur-entwicklung"
    api = f"http://127.0.0.1:{options.api_port}"
    children: list[subprocess.Popen[bytes]] = []
    start_database()
    try:
        if (Path(backup_environment()["IMMO_BACKUP_DIR"]) / ".restore.json").exists():
            sys.exit("Eine Wiederherstellung wurde unterbrochen; zuerst: python infra/dev/dev.py backup recover")
        asyncio.run(prepare_database(ring.journal))
        remove_old_keys(ring)
        if options.backup_every:
            keep = ["--keep", str(options.backup_keep)] if options.backup_keep else []
            children.append(start([sys.executable, "-m", "immo_api.backup", "watch", "--every-hours",
                                   str(options.backup_every), *keep], backup_environment(), secret))
        children.append(subprocess.Popen([
            sys.executable, str(ROOT / "infra/dev/token_issuer.py"), "--port", str(options.token_port),
            "--key", str(keys / "token-private.pem"), "--issuer", issuer, "--web-origin", options.web_origin]))
        children.append(start(
            [sys.executable, "-m", "uvicorn", "--factory", "immo_api.main:create", "--host", "127.0.0.1",
             "--port", str(options.api_port)],
            {**os.environ, "PYTHONPATH": PYTHONPATH, "IMMO_DATABASE_URL": database_url("immo_app"),
                 "IMMO_OIDC_ISSUER": issuer, "IMMO_OIDC_AUDIENCE": "immo-api",
                 "IMMO_OIDC_PUBLIC_KEY_FILES": str(keys / "token-public.pem"),
                 "IMMO_STORAGE_ROOT": str(HOME / "objects"), "IMMO_KEYRING_FILE": str(RING),
                 "IMMO_JOURNAL_FILE": str(HOME / "journal/deletions.jsonl"),
                 "IMMO_PUBLIC_URL": api, "IMMO_CORS_ORIGINS": options.web_origin, "IMMO_FLOORPLAN_PROPOSALS": "1"}, secret))
        print(f"NUR ENTWICKLUNG  API {api}  Token: POST {issuer}/token {{\"subject\": \"anna\"}}  Daten {HOME}",
              flush=True)
        while all(child.poll() is None for child in children):
            time.sleep(0.3)
        sys.exit("Ein Dienst wurde beendet")
    except KeyboardInterrupt:
        pass
    finally:
        for child in children:
            child.terminate()
        for child in children:
            child.wait(20)
        stop_database()


if __name__ == "__main__":
    main()
