#!/usr/bin/env python3
"""NUR ENTWICKLUNG: startet PostgreSQL, Migrationen, Token-Aussteller und API auf 127.0.0.1.

    python infra/dev/dev.py            Start; Strg-C beendet alles, die Daten bleiben erhalten
    python infra/dev/dev.py --reset    vorher alle Entwicklungsdaten löschen; Backups und Löschjournal bleiben
    python infra/dev/dev.py backup ... Backup und Wiederherstellung, siehe infra/README.md

Daten und Schlüssel liegen ausserhalb des Repositorys (IMMO_DEV_HOME). PostgreSQL ist nur über einen Unix-Socket
in einem privaten Verzeichnis erreichbar und fragt dort kein Passwort ab: nichts davon ist für einen Betrieb geeignet.
"""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import os
import secrets
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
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
    if (HOME / "pg/data/postmaster.pid").exists():
        try:
            postgres("pg_ctl", "-D", str(HOME / "pg/data"), "-m", "fast", "-w", "stop")
        except subprocess.CalledProcessError:
            pass  # nur eine veraltete PID-Datei
    return lock


def postgres(*command: str) -> None:
    """Als root läuft der Server als `nobody`; PostgreSQL verweigert root."""
    drop = ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups", "--"] if AS_ROOT else []
    subprocess.run([*drop, str(PG_BIN / command[0]), *command[1:]], cwd=HOME / "pg", check=True,
                   stdout=subprocess.DEVNULL)


def start_database() -> None:
    pg = HOME / "pg"
    if not pg.exists():
        pg.mkdir(mode=0o700)
        if AS_ROOT:
            os.chown(pg, 65534, 65534)
        postgres("initdb", "-D", str(pg / "data"), "-U", "postgres", "-A", "trust", "-E", "UTF8")
    postgres("pg_ctl", "-D", str(pg / "data"), "-l", str(pg / "log"), "-w", "start",
             "-o", f"-k {pg} -p {PG_PORT} -c listen_addresses=''")


def database_url(user: str) -> str:
    return f"postgresql://{user}@/immo?host={quote(str(HOME / 'pg'), safe='')}&port={PG_PORT}"


async def prepare_database() -> None:
    from immo_api.journal import Journal, JournalError, adopt
    from immo_api.migrate import migrate

    admin = await asyncpg.connect(host=str(HOME / "pg"), port=PG_PORT, user="postgres", database="postgres")
    try:
        if not await admin.fetchval("SELECT 1 FROM pg_roles WHERE rolname = 'immo_owner'"):
            roles = ROOT / "services/api/migrations/bootstrap_roles.sql"
            await admin.execute(roles.read_text(encoding="utf-8"))
        if not await admin.fetchval("SELECT 1 FROM pg_database WHERE datname = 'immo'"):
            await admin.execute("CREATE DATABASE immo OWNER immo_owner")
    finally:
        await admin.close()
    owner = await asyncpg.connect(database_url("immo_owner"))
    try:
        print("Migrationen:", await migrate(owner) or "aktuell")
    finally:
        await owner.close()
    # Nach --reset oder auf einem neuen Rechner: Die leere Datenbank kennt das vorhandene Löschjournal noch nicht.
    root = await asyncpg.connect(database_url("postgres"))
    try:
        async with root.transaction():
            await adopt(root, Journal(HOME / "journal/deletions.jsonl", (HOME / "keys/journal.key").read_bytes()))
    except JournalError as error:  # die API lehnt den Start damit ab; Wiederherstellen muss möglich bleiben
        print(f"{error}. Siehe docs/architecture/BACKUP_RESTORE.md", file=sys.stderr)
    finally:
        await root.close()


def write_secret(path: Path, content: bytes) -> None:
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
        file.write(content)


def create_keys(folder: Path) -> None:
    folder.mkdir(mode=0o700, exist_ok=True)
    for name in ("storage.key", "journal.key", "backup.key"):
        if not (folder / name).exists():
            write_secret(folder / name, secrets.token_bytes(32))
    if (folder / "token-private.pem").exists():
        return
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    write_secret(folder / "token-private.pem", key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    write_secret(folder / "token-public.pem", key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))


def backup_environment() -> dict[str, str]:
    keys = HOME / "keys"
    return {**os.environ, "PYTHONPATH": PYTHONPATH, "IMMO_ADMIN_DATABASE_URL": database_url("postgres"),
            "IMMO_STORAGE_ROOT": str(HOME / "objects"), "IMMO_JOURNAL_FILE": str(HOME / "journal/deletions.jsonl"),
            "IMMO_JOURNAL_KEY_FILE": str(keys / "journal.key"), "IMMO_BACKUP_KEY_FILE": str(keys / "backup.key"),
            "IMMO_BACKUP_DIR": os.environ.get("IMMO_BACKUP_DIR") or str(HOME / "backups")}


def backup(arguments: list[str]) -> None:
    """`immo_api.backup` mit den Pfaden dieser Umgebung; startet die Datenbank, falls sie nicht läuft."""
    private_home()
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
        create_keys(HOME / "keys")
        start_database()
    try:
        if not running:
            sys.path[:0] = PYTHONPATH.split(os.pathsep)
            tidy = subprocess.run([sys.executable, "-m", "immo_api.backup", "recover"], env=backup_environment(),
                                  stdout=subprocess.DEVNULL)
            if tidy.returncode == 0:  # sonst fehlt die Datenbank vielleicht nur vorübergehend: nichts Leeres anlegen
                asyncio.run(prepare_database())
        code = subprocess.run([sys.executable, "-m", "immo_api.backup", *arguments], env=backup_environment()).returncode
    except KeyboardInterrupt:
        code = 130
    finally:
        if not running:
            postgres("pg_ctl", "-D", str(HOME / "pg/data"), "-m", "fast", "-w", "stop")
    sys.exit(code)


def main() -> None:
    if sys.argv[1:2] == ["backup"]:
        backup(sys.argv[2:])
    parser = argparse.ArgumentParser(description="Lokale Entwicklungsumgebung (nie für einen Betrieb)")
    parser.add_argument("--reset", action="store_true", help="alle Entwicklungsdaten vorher löschen")
    parser.add_argument("--api-port", type=int, default=8000)
    parser.add_argument("--token-port", type=int, default=8090)
    parser.add_argument("--web-origin", default="http://localhost:5173", help="erlaubter Ursprung der Web-App")
    parser.add_argument("--backup-every", type=float, metavar="STUNDEN", help="automatische Backups, solange dies läuft")
    parser.add_argument("--backup-keep", type=int, metavar="N", help="dabei nur die neuesten N Backups behalten")
    options = parser.parse_args()

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    private_home()
    only_instance()
    if options.reset:
        for part in ("pg", "objects"):  # Schlüssel und Löschjournal bleiben, sonst wären die Backups unbrauchbar
            shutil.rmtree(HOME / part, ignore_errors=True)
    keys = HOME / "keys"
    create_keys(keys)
    sys.path[:0] = PYTHONPATH.split(os.pathsep)
    issuer = f"http://127.0.0.1:{options.token_port}/nur-entwicklung"
    api = f"http://127.0.0.1:{options.api_port}"
    children: list[subprocess.Popen[bytes]] = []
    start_database()
    try:
        if (Path(backup_environment()["IMMO_BACKUP_DIR"]) / ".restore.json").exists():
            sys.exit("Eine Wiederherstellung wurde unterbrochen; zuerst: python infra/dev/dev.py backup recover")
        asyncio.run(prepare_database())
        if options.backup_every:
            keep = ["--keep", str(options.backup_keep)] if options.backup_keep else []
            children.append(subprocess.Popen([sys.executable, "-m", "immo_api.backup", "watch", "--every-hours",
                                              str(options.backup_every), *keep], env=backup_environment()))
        children.append(subprocess.Popen([
            sys.executable, str(ROOT / "infra/dev/token_issuer.py"), "--port", str(options.token_port),
            "--key", str(keys / "token-private.pem"), "--issuer", issuer, "--web-origin", options.web_origin]))
        children.append(subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "--factory", "immo_api.main:create", "--host", "127.0.0.1",
             "--port", str(options.api_port)],
            env={**os.environ, "PYTHONPATH": PYTHONPATH, "IMMO_DATABASE_URL": database_url("immo_app"),
                 "IMMO_OIDC_ISSUER": issuer, "IMMO_OIDC_AUDIENCE": "immo-api",
                 "IMMO_OIDC_PUBLIC_KEY_FILES": str(keys / "token-public.pem"),
                 "IMMO_STORAGE_ROOT": str(HOME / "objects"), "IMMO_STORAGE_KEY_FILE": str(keys / "storage.key"),
                 "IMMO_JOURNAL_FILE": str(HOME / "journal/deletions.jsonl"),
                 "IMMO_JOURNAL_KEY_FILE": str(keys / "journal.key"),
                 "IMMO_PUBLIC_URL": api, "IMMO_CORS_ORIGINS": options.web_origin, "IMMO_FLOORPLAN_PROPOSALS": "1"}))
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
        postgres("pg_ctl", "-D", str(HOME / "pg/data"), "-m", "fast", "-w", "stop")


if __name__ == "__main__":
    main()
