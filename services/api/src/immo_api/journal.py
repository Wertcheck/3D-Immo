"""Löschjournal ausserhalb der Datenbank (P-01).

Eine nur anfügbare Datei mit IDs und Zeitpunkten, jede Zeile per HMAC mit der vorigen verkettet. Sie liegt in keinem
Backup-Stand und überlebt jede Wiederherstellung. Die Tabelle `deletion_journal` ist der Postausgang: eine Löschung
gilt erst als bestätigt, wenn ihre Zeile hier steht.
"""

from __future__ import annotations

import asyncio
import fcntl
import hashlib
import hmac
import json
import os
import time
from collections.abc import AsyncIterator, Collection, Iterable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import asyncpg  # type: ignore[import-untyped]

_BATCH, _ALL = 1000, 2_000_000_000


class JournalError(Exception):
    """Journal fehlt, ist beschädigt, unvollständig oder nicht beschreibbar."""


@dataclass(frozen=True)
class Entry:
    entry_id: UUID
    tenant_id: UUID
    kind: str
    object_id: UUID
    part: str | None
    event: str
    actor_id: UUID | None
    at: datetime
    seq: int = 0
    """Zeile in der Datei, ab 1."""

    @classmethod
    def from_row(cls, row: Any) -> Entry:
        return cls(**{k: row[k] for k in ("entry_id", "tenant_id", "kind", "object_id", "part", "event", "actor_id", "at")})

    def body(self, seq: int) -> str:
        return json.dumps({
            "seq": seq, "entry": str(self.entry_id), "tenant": str(self.tenant_id), "kind": self.kind,
            "object": str(self.object_id), "part": self.part, "event": self.event,
            "actor": str(self.actor_id) if self.actor_id else None, "at": self.at.isoformat()}, sort_keys=True)


def _parse(line: bytes) -> tuple[Entry, str, str]:
    data = json.loads(line)
    mac = data.pop("mac")
    entry = Entry(entry_id=UUID(data["entry"]), tenant_id=UUID(data["tenant"]), kind=data["kind"],
                  object_id=UUID(data["object"]), part=data["part"], event=data["event"],
                  actor_id=UUID(data["actor"]) if data["actor"] else None, at=datetime.fromisoformat(data["at"]),
                  seq=data["seq"])
    return entry, str(mac), json.dumps(data, sort_keys=True)


class Journal:
    def __init__(self, path: Path, key: bytes) -> None:
        if len(key) < 32:
            raise ValueError("Journalschlüssel braucht mindestens 32 Byte")
        self.path, self._key = path, key

    def _mac(self, previous: str, body: str) -> str:
        return hmac.new(self._key, f"{previous}\n{body}".encode(), hashlib.sha256).hexdigest()

    def _open(self) -> int:
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            return os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        except OSError as error:
            raise JournalError(f"Löschjournal ist nicht beschreibbar: {error.strerror}") from None

    def check_writable(self) -> None:
        os.close(self._open())

    def set_aside(self) -> Path:
        """Legt eine beschädigte Datei beiseite; gelöscht wird sie nie."""
        target = self.path.with_name(f"{self.path.name}.defekt-{time.time_ns()}")
        self.path.rename(target)
        return target

    @asynccontextmanager
    async def locked(self, timeout_s: float = 10.0) -> AsyncIterator[Log]:
        """Nur ein Schreiber, auch über Prozesse hinweg."""
        descriptor, end = self._open(), time.monotonic() + timeout_s
        try:
            while True:
                try:
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() > end:
                        raise JournalError("Löschjournal ist durch einen anderen Vorgang gesperrt") from None
                    await asyncio.sleep(0.02)
            yield Log(self, descriptor)
        finally:
            os.close(descriptor)

    def read(self) -> list[Entry]:
        """Alle Einträge; jede Abweichung in der Kette ist ein Fehler. Eine fehlende Datei ist ein leeres Journal."""
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return []
        except OSError as error:
            raise JournalError(f"Löschjournal ist nicht lesbar: {error.strerror}") from None
        entries, previous = [], ""
        # nach dem letzten Zeilenende steht höchstens ein abgebrochener, nie bestätigter Eintrag
        for number, line in enumerate(raw.split(b"\n")[:-1], 1):
            try:
                entry, mac, body = _parse(line)
            except (ValueError, KeyError, TypeError, AttributeError):
                raise JournalError(f"Löschjournal ist in Zeile {number} beschädigt") from None
            if entry.seq != number or not hmac.compare_digest(mac, self._mac(previous, body)):
                raise JournalError(f"Löschjournal ist in Zeile {number} verändert oder gehört zu einem anderen Schlüssel")
            entries.append(entry)
            previous = mac
        return entries


class Log:
    """Geöffnetes, gesperrtes Journal."""

    def __init__(self, journal: Journal, descriptor: int) -> None:
        self._journal, self._descriptor = journal, descriptor

    def tail(self) -> tuple[int, UUID | None, str]:
        """Nummer, Kennung und Prüfwert der letzten Zeile; schneidet einen abgebrochenen Rest ab."""
        size = os.fstat(self._descriptor).st_size
        take = min(size, 8192)  # länger ist keine Zeile: IDs haben höchstens 128 Zeichen
        data = os.pread(self._descriptor, take, size - take)
        complete = data.rfind(b"\n") + 1
        if complete < len(data):
            if not complete and size > take:
                raise JournalError("Löschjournal ist am Ende beschädigt")
            os.ftruncate(self._descriptor, size - len(data) + complete)
        lines = data[:complete].split(b"\n")
        if len(lines) < 2:
            return 0, None, ""
        try:
            entry, mac, _ = _parse(lines[-2])
        except (ValueError, KeyError, TypeError, AttributeError):
            raise JournalError("Löschjournal ist am Ende beschädigt") from None
        return entry.seq, entry.entry_id, mac

    def append(self, entries: Iterable[Entry]) -> list[int]:
        """Hängt an und wartet, bis die Zeilen auf dem Datenträger sind."""
        seq, _, mac = self.tail()
        start, lines, numbers = os.fstat(self._descriptor).st_size, [], []
        for entry in entries:
            seq += 1
            body = entry.body(seq)
            mac = self._journal._mac(mac, body)
            lines.append(json.dumps({**json.loads(body), "mac": mac}, sort_keys=True) + "\n")
            numbers.append(seq)
        data = "".join(lines).encode()
        try:
            while data:
                data = data[os.write(self._descriptor, data):]
            os.fsync(self._descriptor)
            if not start:  # neue Datei: auch der Verzeichniseintrag
                folder = os.open(self._journal.path.parent, os.O_RDONLY)
                try:
                    os.fsync(folder)
                finally:
                    os.close(folder)
        except OSError as error:
            os.ftruncate(self._descriptor, start)
            raise JournalError(f"Löschjournal ist nicht beschreibbar: {error.strerror}") from None
        return numbers


async def head_of(connection: asyncpg.Connection) -> tuple[int, UUID | None]:
    """Letzter gesicherter Eintrag, den diese Datenbank kennt."""
    row = await connection.fetchrow("SELECT seq, entry_id FROM immo.journal_head()")
    return (row["seq"], row["entry_id"]) if row else (0, None)


async def secure(connection: asyncpg.Connection, journal: Journal) -> bool:
    """Schreibt offene Einträge in die Datei. True: Datei und Datenbank enden mit demselben Eintrag.

    False: Die Datei kennt Entscheidungen, von denen die Datenbank nichts weiss. Dann wird nichts geschrieben, sonst
    sähe ein alter Stand danach vollständig aus.
    """
    async with journal.locked() as log:
        while True:
            head = await head_of(connection)
            seq, last, _ = await asyncio.to_thread(log.tail)
            rows = await connection.fetch("SELECT * FROM immo.unsecured_deletions($1)", _BATCH)
            if not rows and (seq, last) == head:
                return True
            known: dict[UUID, int] = {}
            if (seq, last) != head:  # Absturz zwischen Datei und Datenbank, oder fremder Stand
                entries = await asyncio.to_thread(journal.read)
                if not covers(entries, head):
                    raise JournalError("Löschjournal fehlt oder ist älter als die Datenbank; ist die Datenbank aktuell, "
                                       "hilft `python -m immo_api.backup rebuild-journal`")
                rows = await connection.fetch("SELECT * FROM immo.unsecured_deletions($1)", _ALL)
                known = {e.entry_id: e.seq for e in entries[head[0]:]}
                if not known.keys() <= {r["entry_id"] for r in rows}:
                    return False
            new = [Entry.from_row(r) for r in rows if r["entry_id"] not in known]
            known |= dict(zip((e.entry_id for e in new), await asyncio.to_thread(log.append, new), strict=True))
            ids = [r["entry_id"] for r in rows]
            await connection.execute("SELECT immo.secure_deletions($1, $2)", ids, [known[i] for i in ids])


def covers(entries: Sequence[Entry], head: tuple[int, UUID | None]) -> bool:
    """Kennt das Journal den Eintrag, mit dem ein anderer Stand endet?"""
    seq, entry_id = head
    return seq == 0 or (len(entries) >= seq and entries[seq - 1].entry_id == entry_id)


async def adopt(connection: asyncpg.Connection, journal: Journal) -> int:
    """Übernimmt ein vorhandenes Journal in eine noch leere Datenbank (neuer Rechner, zurückgesetzte Umgebung)."""
    if await connection.fetchval("SELECT EXISTS (SELECT FROM immo.organizations) "
                                 "OR EXISTS (SELECT FROM immo.deletion_journal)"):
        return 0
    entries = await asyncio.to_thread(journal.read)
    await store_entries(connection, entries)
    return len(entries)


async def store_entries(connection: asyncpg.Connection, entries: Sequence[Entry]) -> None:
    await connection.executemany(
        "INSERT INTO immo.deletion_journal (entry_id, tenant_id, kind, object_id, part, event, actor_id, at, secured_seq) "
        "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)",
        [(e.entry_id, e.tenant_id, e.kind, e.object_id, e.part, e.event, e.actor_id, e.at, e.seq or None)
         for e in entries])


def returned(part: str, what: str) -> str:
    """Teil eines `restored`-Eintrags in einer Variante: ID und was unter ihr zurückkam."""
    return f"{part}/{what}"


class VariantParts:
    """Stand der Teile einer Variante aus ihren Einträgen in zeitlicher Folge.

    Eine Löschung gilt für alles, was die ID bisher trug; eine Rückholung nur für den genannten Artikel oder das
    genannte Material.
    """

    def __init__(self, entries: Iterable[Any]) -> None:
        self._back: dict[tuple[str, str], set[str]] = {}
        """Gelöschte ID -> seither Zurückgeholtes"""
        for entry in entries:
            self.add(entry["kind"], entry["part"], entry["event"])

    def add(self, kind: str, part: str, event: str) -> None:
        name, _, what = part.rpartition("/")
        if event == "deleted":
            self._back[kind, part] = set()
        elif (kind, name) in self._back:
            self._back[kind, name].add(what)

    def deleted(self, key: tuple[str, str], what: str) -> bool:
        return key in self._back and what not in self._back[key]


class Lineage:
    """Herkunft geteilter Wände und ihrer Materialkopien aus den `split`-Einträgen eines Gebäudes.

    Dieselbe Wand kann nach Undo ein zweites Mal anders geteilt sein. Welche Stücke sich dann decken, steht nicht fest;
    im Zweifel gilt das andere als dieselbe Stelle.
    """

    def __init__(self, splits: Iterable[str]) -> None:
        self.parents: dict[str, str] = {}
        """Stück -> Wand, Kopie -> Material"""
        self._splits: dict[str, list[tuple[str, str]]] = {}
        self._place: dict[str, str] = {}
        """Materialkopie -> Stück, auf dem sie entstand"""
        for split in splits:
            new, old, *more = split.split("/")
            self.parents[new] = old
            if len(more) == 2:
                self._place[new] = more[1]
            elif (more[0], new) not in self._splits.setdefault(old, []):
                self._splits[old].append((new, more[0]))
        self._families: dict[str, list[str]] = {}
        """Ursprung -> alles daraus Entstandene"""
        for part in self.parents:
            self._families.setdefault(self._root(part), []).append(part)

    def origins(self, part: str) -> list[str]:
        """Vom nächsten bis zum ersten."""
        out: list[str] = []
        while part in self.parents and self.parents[part] not in out:
            out.append(part := self.parents[part])
        return out

    def elsewhere(self, part: str, here: Collection[str]) -> str | None:
        """Vorhandenes, das ein fehlendes Teil enthält oder enthalten kann: Ursprung oder Stück einer anderen Teilung."""
        if place := self._place.get(part):
            family = [p for p in (*self.origins(part), *self._families.get(self._root(part), ())) if p in here]
            return family[0] if family and self.elsewhere(place, here) else None
        if (old := self.parents.get(part)) is None:
            return None
        if old in here:
            return old
        others = (self._piece(p, here) for pair in self._splits.get(old, ()) if part not in pair for p in pair)
        return next(filter(None, others), None) or self.elsewhere(old, here)

    def covered(self, part: str, here: Collection[str]) -> bool:
        """Das Teil ist da: selbst, in anderem enthalten oder in Stücken."""
        return self._piece(part, here) is not None or self.elsewhere(part, here) is not None

    def overlapping(self, material: str, here: Collection[str]) -> str | None:
        """Vorhandene Kopie eines gelöschten Materials aus einer Teilung, zu der es eine andere gibt: Sie kann die
        Fläche bedecken, auf der es gelöscht wurde."""
        return next((copy for copy in sorted(here) if copy in self._place and material in self.origins(copy) and any(
            len(self._splits.get(wall, ())) > 1 for wall in self.origins(self._place[copy]))), None)

    def _piece(self, part: str, here: Collection[str]) -> str | None:
        if part in here:
            return part
        return next(filter(None, (self._piece(p, here) for pair in self._splits.get(part, ()) for p in pair)), None)

    def _root(self, part: str) -> str:
        return (self.origins(part) or [part])[-1]


async def rebuild(connection: asyncpg.Connection, journal: Journal, newest: UUID | None,
                  confirmed: bool) -> int:
    """Schreibt ein verlorenes oder beschädigtes Journal aus einer aktuellen Datenbank neu.

    Kennt die alte Datei oder das neueste Backup (`newest`: sein letzter Eintrag) mehr als die Datenbank, wird abgelehnt.
    `confirmed`: Ohne solchen Widerspruch bleibt die Aktualität eine Behauptung, die der Betreiber ausspricht.
    """
    rows = [replace(Entry.from_row(r), seq=r["secured_seq"] or 0) for r in await connection.fetch(
        "SELECT * FROM immo.deletion_journal ORDER BY secured_seq NULLS LAST, id")]
    secured = [e for e in rows if e.seq]
    if [e.seq for e in secured] != list(range(1, len(secured) + 1)):
        raise JournalError("Die Datenbank kennt nicht das ganze Löschjournal")
    raw = await asyncio.to_thread(journal.path.read_bytes) if journal.path.exists() else b""
    try:
        intact = covers(await asyncio.to_thread(journal.read), (len(secured), secured[-1].entry_id if secured else None))
    except JournalError:
        intact = False
    if intact:
        raise JournalError("Das Löschjournal ist unversehrt; nichts zu tun")
    ours = {str(e.entry_id) for e in rows}
    for line in raw.split(b"\n"):
        try:
            other = str(json.loads(line)["entry"])
        except (ValueError, KeyError, TypeError):
            continue
        if other not in ours:
            raise JournalError("Das vorhandene Löschjournal nennt Löschungen, die diese Datenbank nicht kennt; sie ist "
                               "nicht aktuell")
    if raw.count(b"\n") > len(rows) or newest is not None and str(newest) not in ours:
        raise JournalError("Das vorhandene Löschjournal oder ein Backup kennt mehr Löschungen als diese Datenbank; sie "
                           "ist nicht aktuell")
    if not confirmed:
        raise JournalError("Nur richtig, wenn die heutige Datenbank der aktuelle Stand ist und kein eingespielter alter: "
                           "Sonst gilt später Gelöschtes wieder als vorhanden. Bestätigen mit --database-is-current")
    if raw:
        journal.set_aside()
    async with journal.locked() as log:
        await asyncio.to_thread(log.append, secured)
    await secure(connection, journal)
    return len(rows)
