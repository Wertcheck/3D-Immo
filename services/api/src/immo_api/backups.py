"""Backups anlegen, prüfen, auflisten: Datenbank und Dateien eines Augenblicks in einer verschlüsselten Datei.

Die Datenbank wird in einer einzigen REPEATABLE-READ-Transaktion gelesen und darf dabei weiter benutzt werden.
Dateien sind nach ihrer Prüfung unveränderlich; verschwinden kann eine während des Backups nur durch eine Löschung,
und die steht dann im Löschjournal.
"""

from __future__ import annotations

import asyncio
import fcntl
import hashlib
import json
import os
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import asyncpg  # type: ignore[import-untyped]

from .archive import BackupError, Writer, authentic_head, verify
from .journal import Journal, JournalError, head_of, secure
from .migrate import MIGRATIONS
from .sealing import Rows, SealError, Vault, attach, opening, sealed_columns
from .storage import FileStore

SUFFIX = ".immobak"
APPLICATION = "immo-backup"
HISTORY = "history.jsonl"
STATE = ".restore.json"
SEALED = "0008_sealed.sql"
#: Dateien einer Freigabe gehören nicht dazu: Freigaben enden mit jeder Wiederherstellung.
FILES = ("SELECT a.id, a.original_key AS key, a.size, a.sha256 FROM immo.assets a WHERE a.status = 'ready' UNION ALL "
         "SELECT a.id, a.preview_key, a.preview_size, NULL FROM immo.assets a WHERE a.status = 'ready' ORDER BY key")


@dataclass(frozen=True)
class Place:
    """Alles, was Backup und Wiederherstellung brauchen."""

    admin_url: str = field(repr=False)
    """Rolle, die RLS umgeht und Datenbanken anlegt; nie die der API."""
    storage_root: Path
    journal: Journal
    folder: Path
    key: bytes = field(repr=False)
    vault: Vault | None = field(repr=False)
    """None nur für den unverschlüsselten Bestand, der gerade umgestellt wird (encryption.convert)."""
    older: tuple[bytes, ...] = field(default=(), repr=False)
    """Frühere Backup-Schlüssel; öffnen ältere Backups, schreiben nichts."""

    def __post_init__(self) -> None:
        if len(self.key) < 32:
            raise BackupError("Backup-Schlüssel braucht mindestens 32 Byte")
        if self.folder.resolve().is_relative_to(self.storage_root.resolve()):
            raise BackupError("Das Backup-Ziel darf nicht in der Dateiablage liegen")
        if self.journal.path.resolve().is_relative_to(self.folder.resolve()):
            raise BackupError("Das Löschjournal darf nicht im Backup-Ziel liegen")

    @property
    def keys(self) -> tuple[bytes, ...]:
        return self.key, *self.older

    @property
    def database(self) -> str:
        name = unquote(urlsplit(self.admin_url).path.lstrip("/"))
        if not name or name == "postgres":
            raise BackupError("IMMO_ADMIN_DATABASE_URL muss die Datenbank der Anwendung nennen")
        return name

    @asynccontextmanager
    async def connect(self, database: str | None = None) -> AsyncIterator[asyncpg.Connection]:
        try:
            connection = await asyncpg.connect(self.admin_url, database=database or self.database, timeout=10,
                                               server_settings={"application_name": APPLICATION})
        except (OSError, TimeoutError, asyncpg.PostgresError) as error:
            raise BackupError(f"Datenbank nicht erreichbar: {type(error).__name__}") from None
        try:
            # Fail closed: Mit einer anderen Rolle fehlten im Backup still die Zeilen, die RLS verbirgt.
            if not await connection.fetchval("SELECT rolsuper FROM pg_roles WHERE rolname = current_user"):
                raise BackupError("IMMO_ADMIN_DATABASE_URL braucht die Administratorrolle der Datenbank, nie die der API")
            if self.vault is not None:
                await attach(connection, self.vault)
            yield connection
        except SealError as error:
            raise BackupError(str(error)) from None
        finally:
            await connection.close()

    def store(self) -> FileStore:
        if self.vault is None:
            raise BackupError("In eine unverschlüsselte Ablage wird nichts geschrieben")
        return FileStore(self.storage_root, bytes(32), self.vault)  # signiert hier nichts

    def files(self) -> Readable:
        return PlainFiles(self.storage_root) if self.vault is None else self.store()

    def log(self, action: str, result: str, **details: Any) -> None:
        """Verlauf aller Vorgänge; nur Kennungen, Zahlen und Gründe."""
        self._folder()
        line = json.dumps({"at": now().isoformat(), "action": action, "result": result, **details}, default=str,
                          ensure_ascii=False)
        with os.fdopen(os.open(self.folder / HISTORY, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600), "a",
                       encoding="utf-8") as file:
            file.write(line + "\n")

    def _folder(self) -> None:
        try:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError as error:
            raise BackupError(f"Backup-Ziel nicht verfügbar: {error.strerror}") from None

    @contextmanager
    def exclusive(self) -> Iterator[None]:
        """Ein Backup- oder Wiederherstellungsvorgang zur Zeit."""
        self._folder()
        descriptor = os.open(self.folder / ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise BackupError("Ein anderer Backup-Vorgang läuft bereits") from None
            yield
        finally:
            os.close(descriptor)


class Readable(Protocol):
    async def read(self, key: str) -> tuple[int, AsyncIterator[bytes]]: ...


class PlainFiles:
    """Unverschlüsselte Ablage von vor der Umstellung; nur lesbar."""

    def __init__(self, root: Path) -> None:
        self._root = root

    async def read(self, key: str) -> tuple[int, AsyncIterator[bytes]]:
        file = (self._root / key).open("rb")

        async def chunks() -> AsyncIterator[bytes]:
            with file:
                while chunk := await asyncio.to_thread(file.read, 256 * 1024):
                    yield chunk

        return os.fstat(file.fileno()).st_size, chunks()


def now() -> datetime:
    return datetime.now(UTC)


def quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def known_migrations() -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_text(encoding="utf-8").encode()).hexdigest()
            for p in sorted(MIGRATIONS.glob("[0-9]*.sql"))}


async def applied_migrations(connection: asyncpg.Connection) -> dict[str, str]:
    try:
        return {r["name"]: r["sha256"] for r in await connection.fetch("SELECT * FROM public.immo_migrations ORDER BY name")}
    except asyncpg.UndefinedTableError:
        return {}


async def tables(connection: asyncpg.Connection) -> dict[str, list[str]]:
    """Tabellen mit Spalten; was auf andere verweist, steht nach ihnen. Der Prüfwert gehört zu einer Datenbank, nicht zum
    Inhalt."""
    columns: dict[str, list[str]] = {}
    for row in await connection.fetch(
            "SELECT c.relname, a.attname FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid "
            "WHERE c.relnamespace = 'immo'::regnamespace AND c.relkind = 'r' AND a.attnum > 0 AND NOT a.attisdropped "
            "AND c.relname <> 'key_check' ORDER BY c.relname, a.attnum"):
        columns.setdefault(row["relname"], []).append(row["attname"])
    needs: dict[str, set[str]] = {name: set() for name in columns}
    for row in await connection.fetch(
            "SELECT DISTINCT t.relname AS child, p.relname AS parent FROM pg_constraint c "
            "JOIN pg_class t ON t.oid = c.conrelid JOIN pg_class p ON p.oid = c.confrelid "
            "WHERE c.contype = 'f' AND c.connamespace = 'immo'::regnamespace AND c.conrelid <> c.confrelid"):
        needs[row["child"]].add(row["parent"])
    out: dict[str, list[str]] = {}
    while needs:
        ready = sorted(name for name, parents in needs.items() if parents <= set(out))
        if not ready:
            raise BackupError("Tabellen verweisen im Kreis aufeinander")
        for name in ready:
            out[name] = columns[name]
            del needs[name]
    return out


async def create(place: Place, *, reason: str = "manual", check: bool = True) -> tuple[Path, dict[str, Any]]:
    """Neues, danach vollständig zurückgelesenes Backup. Der Aufrufer hält `exclusive`.

    `check=False` sichert auch einen Stand, der nicht zum Löschjournal passt (vor einer Wiederherstellung).
    """
    created, identity = now(), str(uuid4())
    place._folder()
    for leftover in place.folder.glob(".partial-*"):  # nie fertig geworden, also kein Backup
        leftover.unlink()
    part = place.folder / f".partial-{identity}"
    path = place.folder / f"immo-{created:%Y%m%dT%H%M%SZ}-{identity[:8]}{SUFFIX}"
    head = {"id": identity, "createdAt": created.isoformat()}
    try:
        with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
            writer = Writer(file, place.key, head)
            writer.close({**head, "reason": reason, **await _content(place, writer, check)})
            file.flush()
            os.fsync(file.fileno())
        manifest = verify(part, place.keys)  # erst nach dem Zurücklesen gilt es als Backup
        os.replace(part, path)
        folder = os.open(place.folder, os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)
    except (JournalError, SealError) as error:
        raise BackupError(str(error)) from None
    except asyncpg.PostgresError as error:
        raise BackupError(f"Datenbankfehler beim Backup ({type(error).__name__})") from None
    except OSError as error:
        raise BackupError(f"Backup konnte nicht geschrieben werden: {error.strerror}") from None
    finally:
        part.unlink(missing_ok=True)
    return path, manifest


async def _content(place: Place, writer: Writer, check: bool) -> dict[str, Any]:
    async with place.connect() as connection, place.connect() as current:
        schema = await applied_migrations(connection)
        expected = known_migrations()
        if place.vault is None:
            expected = {name: digest for name, digest in expected.items() if name < SEALED}
        if schema != expected:
            raise BackupError("Datenbank und Programmversion passen nicht zusammen; zuerst migrieren")
        if check:
            await asyncio.to_thread(place.journal.read)  # ein Backup ohne unversehrtes Journal wiegt in Sicherheit
        if check and not await secure(connection, place.journal):
            raise BackupError("Die Datenbank ist älter als das Löschjournal; kein Backup von einem solchen Stand")
        rows: dict[str, int] = {}
        async with connection.transaction(isolation="repeatable_read", readonly=True):
            columns = await tables(connection)
            sealed = await sealed_columns(connection)
            seq, entry = await head_of(connection)
            for name, names in columns.items():
                writer.begin(f"tables/{name}")
                # im Backup steht der Text; es ist selbst verschlüsselt und hängt so nicht am Datenschlüssel
                rows_out = opening(place.vault, names, sealed.get(name, [])) if place.vault else None
                failure: list[Exception] = []

                async def output(chunk: bytes, rows_out: Rows | None = rows_out, failure: list[Exception] = failure) -> None:
                    if failure:  # eine Ausnahme von hier liesse asyncpg hängen; der Rest der Tabelle läuft ins Leere
                        return
                    try:
                        writer.data(rows_out.feed(chunk) if rows_out else chunk)
                    except Exception as error:
                        failure.append(error)

                status = await connection.copy_from_query(
                    f"SELECT {', '.join(map(quoted, names))} FROM immo.{quoted(name)}", output=output, format="text")
                if failure:
                    raise failure[0]
                if rows_out:
                    rows_out.end()
                rows[name] = int(status.split()[-1])
                writer.end()
            files = await connection.fetch(FILES)
        store, deleted = place.files(), []
        for item in files:
            try:
                _, chunks = await store.read(item["key"])
            except FileNotFoundError:
                if await current.fetchval("SELECT EXISTS (SELECT FROM immo.assets WHERE id = $1)", item["id"]):
                    raise BackupError(f"Datei fehlt in der Ablage: Asset {item['id']}. Zum Wiederherstellen "
                                      "aus einem Backup `restore … --no-safety-backup`") from None
                deleted.append(item["key"])
                continue
            except SealError as error:
                raise BackupError(f"{error}: Asset {item['id']}") from None
            writer.begin(f"files/{item['key']}")
            try:
                async for chunk in chunks:
                    writer.data(chunk)
            except SealError as error:
                raise BackupError(f"{error}: Asset {item['id']}") from None
            written = writer.end()
            if written["size"] != item["size"] or item["sha256"] not in (None, written["sha256"]):
                raise BackupError(f"Datei in der Ablage ist beschädigt: Asset {item['id']}")
    return {"schema": schema, "columns": columns, "rows": rows,
            "journal": {"seq": seq, "entry": str(entry) if entry else None},
            "deletedMeanwhile": deleted,
            "notIncluded": ["Schlüsseldateien", "Dateien von Freigaben (sie enden mit jeder Wiederherstellung)",
                            "nicht geprüfte oder abgewiesene Uploads"]}


def listing(place: Place) -> list[tuple[Path, dict[str, Any] | None]]:
    """Backups im Ziel, älteste zuerst; None: beschädigt, fremd oder mit einem anderen Schlüssel erstellt."""
    out: list[tuple[Path, dict[str, Any] | None]] = []
    for path in sorted(place.folder.glob(f"immo-*{SUFFIX}")):
        try:
            out.append((path, authentic_head(path, place.keys)))
        except (BackupError, OSError):
            out.append((path, None))
    # nach Zeit, nicht nach Dateiname: der ist nur auf die Sekunde genau
    return sorted(out, key=lambda item: str(item[1]["createdAt"]) if item[1] else "")


def prune(place: Place, keep: int) -> list[Path]:
    """Entfernt ältere Backups; `keep` neueste bleiben. Unlesbare zählen nicht mit und bleiben liegen."""
    if keep < 1:
        raise BackupError("Mindestens ein Backup muss bleiben")
    old = [path for path, head in listing(place) if head is not None][:-keep]
    for path in old:
        path.unlink()
    return old
