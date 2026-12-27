"""Schlüsselbund und Verschlüsselung des Bestands (P-02): `python -m immo_api.encryption --help`.

`convert` übernimmt einen unverschlüsselten Bestand in eine neue Datenbank und Ablage, statt ihn an Ort und Stelle zu
ändern: PostgreSQL behielte sonst Klartext in alten Zeilen und im Transaktionsprotokoll. Bis zum Vergleich beider
Bestände bleibt der bisherige unverändert.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import mmap
import os
import sys
from collections.abc import AsyncIterator, Iterable
from dataclasses import replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import asyncpg  # type: ignore[import-untyped]

from . import keyring
from .archive import BackupError
from .backup import place_with
from .backups import FILES, SEALED, STATE, Place, applied_migrations, create, known_migrations, quoted, tables
from .journal import JournalError
from .keyring import Keyring, KeyringError
from .restoring import alone, restore
from .sealing import SealError, Vault, sealed_columns

#: Enden mit jeder Wiederherstellung (restoring._settle), also auch hier
_ENDING = {"shares", "share_ends", "share_items", "idempotency_keys", "object_deletions"}
#: Spalten, die eine Wiederherstellung neu vergibt
_RENEWED = {"projects": {"share_epoch"}, "analyses": {"lease", "lease_until"}, "deletion_journal": {"id"}}
_KEPT = {"assets": "WHERE status = 'ready'", "audit_log": "WHERE action <> 'backup.restored'"}
#: Feldnamen, die jedes gespeicherte Building Model und jede Einrichtung enthält, PostgreSQL selbst aber nicht
MARKERS = (b'"provenance"', b'"buildingRevisionId"', b'"parentId"')


async def inventory(old: Place) -> dict[str, Any]:
    """Was umgestellt würde. `id` steht für genau diesen Stand und dient als Zustimmung."""
    async with old.connect() as connection:
        found = await applied_migrations(connection)
        if SEALED in found:
            raise BackupError("Der Bestand ist schon verschlüsselt")
        plain = {n: d for n, d in known_migrations().items() if n < SEALED}
        if found != plain:
            raise BackupError("Der Bestand ist nicht auf dem Schema 0007; zuerst mit der vorigen Programmversion migrieren")
        async with connection.transaction(isolation="repeatable_read", readonly=True):
            rows = {name: await connection.fetchval(f"SELECT count(*) FROM immo.{quoted(name)}")
                    for name in await tables(connection)}
            files = await connection.fetch(FILES)
            marks = await connection.fetchrow("SELECT (SELECT max(id) FROM immo.audit_log), "
                                              "(SELECT max(id) FROM immo.deletion_journal)")
    missing = [str(f["id"]) for f in files if not (old.storage_root / f["key"]).is_file()]
    facts = {"rows": rows, "files": len(files), "bytes": sum(f["size"] for f in files), "missing": missing}
    seen = json.dumps([facts, list(marks)], sort_keys=True).encode()
    return {"id": hashlib.sha256(seen).hexdigest()[:12], **facts}


async def _rows(connection: asyncpg.Connection, table: str, names: Iterable[str], vault: Vault) -> tuple[int, str]:
    """Anzahl und von der Reihenfolge unabhängige Prüfsumme über den entschlüsselten Inhalt."""
    count, total = 0, 0
    async with connection.transaction(isolation="repeatable_read", readonly=True):
        async for row in connection.cursor(
                f"SELECT {', '.join(map(quoted, names))} FROM immo.{quoted(table)} {_KEPT.get(table, '')}", prefetch=20):
            values = dict(row)
            if table == "users" and not values["subject"].startswith("h1:"):
                values["subject"] = vault.person(values["issuer"], values["subject"])
            count += 1
            total += int.from_bytes(hashlib.sha256(repr(sorted(values.items())).encode()).digest(), "big")
    return count, f"{total % 2**256:064x}"


async def _digest(chunks: AsyncIterator[bytes]) -> str:
    digest = hashlib.sha256()
    async for chunk in chunks:
        digest.update(chunk)
    return digest.hexdigest()


async def compare(old: Place, new: Place) -> dict[str, Any]:
    """Jede Zeile und jede Datei beider Bestände; der neue wird dafür ganz entschlüsselt."""
    assert new.vault is not None
    result: dict[str, Any] = {"rows": {}, "files": 0}
    async with old.connect() as before, new.connect() as after:
        for table, columns in (await tables(before)).items():
            if table in _ENDING:
                continue
            names = [c for c in columns if c not in _RENEWED.get(table, set())]
            one, two = [await _rows(c, table, names, new.vault) for c in (before, after)]
            if one != two:
                raise BackupError(f"Vergleich gescheitert: Tabelle {table} ({one[0]} Zeilen vorher, {two[0]} nachher)")
            result["rows"][table] = one[0]
        files = [dict(r) for r in await before.fetch(FILES)]
        if files != [dict(r) for r in await after.fetch(FILES)]:
            raise BackupError("Vergleich gescheitert: Dateiverzeichnis")
    for item in files:
        first, second = [await _digest((await place.files().read(item["key"]))[1]) for place in (old, new)]
        if first != second:
            raise BackupError(f"Vergleich gescheitert: Datei zu Asset {item['id']}")
        result["files"] += 1
    unsealed = await asyncio.to_thread(lambda: [n for n, identity in new.store().stored() if identity is None])
    if unsealed:
        raise BackupError(f"Unverschlüsselte Datei in der neuen Ablage: {unsealed[0]}")
    return result


async def convert(old: Place, new: Place, confirm: str | None) -> dict[str, Any]:
    """Sichern, verschlüsselt neu aufbauen, vergleichen. Der alte Bestand bleibt stehen; ihn entfernt der Aufrufer.

    Der Aufrufer hält `exclusive`. Nach einem Abbruch mit leerem Ziel wiederholbar.
    """
    facts = await inventory(old)
    if confirm is None:
        return facts
    if confirm != facts["id"]:
        raise BackupError(f"Zustimmung passt nicht zum heutigen Bestand ({facts['id']}); erst ansehen, dann bestätigen")
    if facts["missing"]:
        raise BackupError(f"In der Ablage fehlen {len(facts['missing'])} Dateien, zum Beispiel zu Asset "
                          f"{facts['missing'][0]}; diese Dateien zurücklegen oder mit der vorigen Programmversion löschen")
    async with old.connect() as connection:
        await alone(connection, old.database)
    async with new.connect("postgres") as server:
        if await server.fetchval("SELECT EXISTS (SELECT FROM pg_database WHERE datname = $1)", new.database):
            raise BackupError("Im Ziel gibt es schon eine Datenbank dieses Namens")
    if new.storage_root.exists() and any(p.is_file() for p in new.storage_root.rglob("*")):
        raise BackupError("Die Ablage im Ziel ist nicht leer")
    path, manifest = await create(old, reason="before-encryption")
    report = await restore(new, path, confirm=manifest["id"])
    if report.excluded or not report.done:
        raise BackupError(f"Bestand und Löschjournal widersprechen sich: {', '.join(report.excluded[:5])}")
    compared = await compare(old, new)
    async with old.connect() as connection:
        await alone(connection, old.database)
    if (await inventory(old))["id"] != facts["id"]:
        raise BackupError("Der Bestand wurde während der Umstellung geändert; bitte wiederholen")
    return {**facts, "backup": path.name, "backupId": manifest["id"], "compared": compared}


def scan(folder: Path, needles: Iterable[bytes] = MARKERS) -> list[str]:
    """Dateien, die einen der Texte unverschlüsselt enthalten."""
    found, wanted = [], tuple(needles)
    for path in sorted(folder.rglob("*")):
        if path.is_symlink() or not path.is_file() or not path.stat().st_size:
            continue
        with path.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as content:
            if any(content.find(needle) >= 0 for needle in wanted):
                found.append(path.relative_to(folder).as_posix())
    return found


async def _old_rows(connection: asyncpg.Connection, table: str, columns: list[str], active: bytes) -> list[Any]:
    old = " OR ".join(f"encode(substring({quoted(c)} FROM 2 FOR 4), 'hex') <> $1" for c in columns)
    return [r[0] for r in await connection.fetch(f"SELECT ctid FROM immo.{quoted(table)} WHERE {old}", active.hex())]


async def _reseal(connection: asyncpg.Connection, vault: Vault, table: str, columns: list[str]) -> int:
    """Alle Zeilen, die noch einen früheren Schlüssel nennen; in kleinen Transaktionen, also fortsetzbar."""
    names = ", ".join(map(quoted, columns))
    changes = ", ".join(f"{quoted(c)} = ${n}" for n, c in enumerate(columns, 2))
    rows = await _old_rows(connection, table, columns, vault.active)
    for start in range(0, len(rows), 50):
        async with connection.transaction():
            for ctid in rows[start:start + 50]:  # einzeln: Ein Modell kann mehrere MB gross sein
                try:
                    values = await connection.fetchrow(f"SELECT {names} FROM immo.{quoted(table)} WHERE ctid = $1", ctid)
                except SealError as error:
                    raise BackupError(f"{error}: Tabelle {table}, Zeile {ctid}") from None
                if values:  # sonst inzwischen geändert; _unchanged prüft am Ende alles
                    await connection.execute(f"UPDATE immo.{quoted(table)} SET {changes} WHERE ctid = $1", ctid, *values)
    return len(rows)


async def _unchanged(place: Place, connection: asyncpg.Connection) -> None:
    """Nichts nennt noch einen früheren Schlüssel. Erst danach darf er weg."""
    assert place.vault is not None
    for table, columns in (await sealed_columns(connection)).items():
        if await _old_rows(connection, table, columns, place.vault.active):
            raise BackupError(f"Tabelle {table} ist nicht vollständig umgeschlüsselt")
    active, store = place.vault.active, place.store()
    if any(identity != active for _, identity in await asyncio.to_thread(lambda: list(store.stored()))):
        raise BackupError("Die Ablage ist nicht vollständig umgeschlüsselt")


async def rotate(place: Place, ring: Keyring) -> dict[str, int]:
    """Neuer Datenschlüssel für alles Gespeicherte. Bis zum Ende stehen beide im Schlüsselbund; ein erneuter Aufruf setzt
    einen unterbrochenen Wechsel fort."""
    if (place.folder / STATE).exists():
        raise BackupError("Eine Wiederherstellung wurde unterbrochen; zuerst `recover`")
    async with place.connect() as connection:
        await alone(connection, place.database)
        if SEALED not in await applied_migrations(connection):
            raise BackupError("Der Bestand ist nicht verschlüsselt")
        if kept := [r[0] for r in await connection.fetch(
                "SELECT datname FROM pg_database WHERE starts_with(datname, $1) OR starts_with(datname, $2)",
                f"{place.database}_before_", f"{place.database}_restore_")]:
            raise BackupError(f"Datenbank {kept[0]} hängt noch am bisherigen Schlüssel und wäre danach unlesbar; prüfen und "
                              "entfernen (BACKUP_RESTORE.md)")
        # der heutige Schlüssel muss passen, bevor es einen neuen gibt
        await connection.fetch("SELECT sealed FROM immo.key_check")
        if len(ring.data) == 1:
            ring.add_data_key()
        place = replace(place, vault=ring.vault())
    assert place.vault is not None
    async with place.connect() as connection:
        columns = await sealed_columns(connection)
        # Zuerst der Prüfwert: Wer nur den früheren Schlüssel kennt, startet danach nicht mehr
        await _reseal(connection, place.vault, "key_check", columns.pop("key_check"))
        await alone(connection, place.database)
        rows = sum([await _reseal(connection, place.vault, table, names) for table, names in columns.items()])
        store, files = place.store(), 0
        store.drop_parts(0)
        for name, identity in await asyncio.to_thread(lambda: list(store.stored())):
            if identity is None:
                raise BackupError(f"Datei der Ablage ist nicht verschlüsselt: {name}")
            if identity != place.vault.active:
                try:
                    _, chunks = await store.read(name)
                    await store.write(name, chunks)
                except SealError as error:
                    raise BackupError(f"{error}: {name}") from None
                files += 1
        await alone(connection, place.database)
        await connection.execute("VACUUM (FULL)", timeout=3600)  # keine alten Zeilen mit dem früheren Schlüssel
        await connection.execute("CHECKPOINT")
        await _unchanged(place, connection)
    ring.drop_old_data_keys()
    return {"rows": rows, "files": files}


async def _status(place: Place, ring: Keyring, full: bool) -> None:
    async with place.connect() as connection:
        if SEALED not in await applied_migrations(connection):
            raise BackupError("Die Datenbank ist NICHT verschlüsselt")
        fields = {t: await connection.fetchval(f"SELECT count(*) FROM immo.{quoted(t)}")
                  for t in await sealed_columns(connection)}
        if await connection.fetchval("SELECT count(*) FROM immo.key_check"):
            await connection.fetch("SELECT sealed FROM immo.key_check")
        damaged = 0
        for table, columns in (await sealed_columns(connection)).items() if full else []:
            names = ", ".join(map(quoted, columns))
            for row in await connection.fetch(f"SELECT ctid FROM immo.{quoted(table)}"):
                try:  # die Entschlüsselung prüft jeden Wert
                    await connection.fetchrow(f"SELECT {names} FROM immo.{quoted(table)} WHERE ctid = $1", row[0])
                except SealError:
                    damaged += 1
                    print(f"Nicht lesbar: Tabelle {table}, Zeile (ctid) {row[0]}")
    files = await asyncio.to_thread(lambda: list(place.store().stored()))
    stored = [identity for _, identity in files]
    for name in [name for name, identity in files if identity is None]:
        print(f"Nicht verschlüsselt oder unbekannter Schlüssel: {name}")
    for name, _ in files if full else []:
        try:
            await _digest((await place.store().read(name))[1])
        except (SealError, ValueError):
            damaged += 1
            print(f"Nicht lesbar: {name}")
    print(f"Datenbank: Inhalte verschlüsselt, {sum(fields.values())} Zeilen in {len(fields)} Tabellen")
    print(f"Ablage: {len(stored)} Dateien, davon {stored.count(None)} NICHT verschlüsselt oder mit unbekanntem Schlüssel")
    print(f"Schlüsselbund: {ring.path}; Wiederherstellungscode {'eingerichtet' if ring.has_recovery_code else 'FEHLT'}; "
          f"{len(ring.backup)} Backup-Schlüssel")
    if len(ring.data) > 1:
        print("ACHTUNG: Schlüsselwechsel unterbrochen; `rotate` erneut ausführen")
    print("Im Klartext bleiben IDs, Zeiten, Grössen, Rollen und Beziehungen (docs/architecture/ENCRYPTION.md)")
    if full:
        print(f"Alles gelesen und geprüft: {damaged} Werte oder Dateien nicht lesbar" if damaged else "Alles gelesen und geprüft")
    if None in stored or damaged:
        raise SystemExit(3)


def _terminal() -> bool:
    """Den Wiederherstellungscode nur am Terminal zeigen: Eine umgeleitete Ausgabe landete in einer Datei."""
    return sys.stdout.isatty()


def _show(code: str | None) -> None:
    if code is None:
        print("Kein Terminal: Es gilt jetzt KEIN Wiederherstellungscode; mit `recovery-code` einen einrichten")
        return
    print(f"\nWiederherstellungscode (öffnet den Schlüsselbund ohne Passphrase, wird nie wieder angezeigt):\n\n    {code}\n\n"
          "Auf Papier notieren und getrennt vom Rechner aufbewahren.")


def new_passphrase(path: Path) -> str:
    if path.exists():
        raise KeyringError(f"Schlüsselbund besteht schon: {path}")
    print(f"Neuer Schlüsselbund {path}.\nOhne Passphrase und ohne Wiederherstellungscode sind Datenbank, Dateien und "
          "Backups unwiederbringlich verloren.", flush=True)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    return keyring.read_secret("IMMO_KEYRING_PASSPHRASE_FILE", "Neue Passphrase", path, repeat=True)


def set_up(path: Path, secret: str, *, journal: Path | None = None, backup: Path | None = None) -> Keyring:
    """Neuer Schlüsselbund; bisherige Schlüsseldateien werden übernommen."""
    ring = Keyring.create(path, secret, journal=journal.read_bytes() if journal else None,
                          backup=backup.read_bytes() if backup else None)
    _show(ring.protect(code=True) if _terminal() else None)
    return ring


COPY = "Den Schlüsselbund jetzt neu an den zweiten Ort kopieren: Eine ältere Kopie öffnet den heutigen Bestand nicht."


OLDER = "Ältere Kopien des Schlüsselbunds öffnen weiterhin die bisherigen Angaben; sie jetzt ersetzen."


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m immo_api.encryption", description="Schlüsselbund und Verschlüsselung")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Schlüsselbund anlegen")
    init.add_argument("--journal-key", type=Path, help="bisherige Schlüsseldatei des Löschjournals übernehmen")
    init.add_argument("--backup-key", type=Path, help="bisherige Schlüsseldatei der Backups übernehmen")
    status = commands.add_parser("status", help="prüfen, was verschlüsselt ist")
    status.add_argument("--full", action="store_true", help="jeden Wert und jede Datei lesen und ihre Prüfsumme prüfen")
    commands.add_parser("passphrase", help="Passphrase ändern, auch mit dem Wiederherstellungscode; ein neuer Code entsteht")
    commands.add_parser("recovery-code", help="neuen Wiederherstellungscode anzeigen; der bisherige gilt nicht mehr")
    commands.add_parser("rotate", help="Bestand mit einem neuen Datenschlüssel verschlüsseln; API vorher beenden")
    commands.add_parser("rotate-backup-key", help="neuer Schlüssel für künftige Backups; ältere bleiben lesbar")
    turn = commands.add_parser("convert", help="unverschlüsselten Bestand in das (leere) Ziel übernehmen; ohne --confirm "
                               "nur ansehen. Quelle: IMMO_PLAIN_ADMIN_DATABASE_URL und IMMO_PLAIN_STORAGE_ROOT")
    turn.add_argument("--confirm", metavar="KENNUNG", help="ausdrückliche Zustimmung; Kennung aus der Ansicht")
    options = parser.parse_args(arguments)
    try:
        if options.command == "init":
            path = keyring.ring_path()
            set_up(path, new_passphrase(path), journal=options.journal_key, backup=options.backup_key)
            return
        ring = keyring.from_env()
        if options.command == "passphrase":
            _show(ring.protect(keyring.read_secret("IMMO_KEYRING_NEW_PASSPHRASE_FILE", "Neue Passphrase", ring.path,
                                                   repeat=True), code=_terminal()))
            print("Passphrase geändert; ein früherer Wiederherstellungscode gilt nicht mehr. " + OLDER
                  + " Laufende automatische Backups (`watch`, `dev.py --backup-every`) neu starten.")
        elif options.command == "recovery-code":
            if not _terminal():
                raise KeyringError("Der Wiederherstellungscode wird nur an einem Terminal angezeigt")
            _show(ring.protect(code=True))
            print("Ein früherer Code gilt nicht mehr. " + OLDER)
        else:
            _with_place(place_with(ring), ring, options)
    except (BackupError, JournalError, KeyringError, SealError) as error:
        sys.exit(f"Fehler: {error}")
    except asyncpg.PostgresError as error:
        sys.exit(f"Fehler: Datenbank ({type(error).__name__})")
    except OSError as error:
        sys.exit(f"Fehler: {error.strerror or type(error).__name__}")


def _with_place(place: Place, ring: Keyring, options: argparse.Namespace) -> None:
    if options.command == "status":
        asyncio.run(_status(place, ring, options.full))
        return
    with place.exclusive():
        if options.command == "rotate-backup-key":
            if (place.folder / STATE).exists():
                raise BackupError("Eine Wiederherstellung wurde unterbrochen; zuerst `recover`")
            ring.add_backup_key()
            place.log("rotate-backup-key", "ok")
            print("Künftige Backups nutzen einen neuen Schlüssel. Den Schlüsselbund jetzt neu an den zweiten Ort kopieren: "
                  "Eine ältere Kopie öffnet sie nicht.")
        elif options.command == "rotate":
            try:
                done = asyncio.run(rotate(place, ring))
            except BackupError as error:
                place.log("rotate", "failed", reason=str(error))
                raise
            place.log("rotate", "ok", **done)
            print(f"Neu verschlüsselt: {done['rows']} Zeilen, {done['files']} Dateien. {COPY}")
        else:
            source = {n: os.environ.get(n) for n in ("IMMO_PLAIN_ADMIN_DATABASE_URL", "IMMO_PLAIN_STORAGE_ROOT")}
            if missing := [n for n, value in source.items() if not value]:
                raise BackupError(f"Umgebungsvariable fehlt: {missing[0]}")
            url, root = (str(v) for v in source.values())
            old = replace(place, admin_url=url, storage_root=Path(root), vault=None)
            if urlsplit(url) == urlsplit(place.admin_url) or old.storage_root.resolve() == place.storage_root.resolve():
                raise BackupError("Quelle und Ziel müssen verschieden sein")
            _convert(old, place, options.confirm)


def _convert(old: Place, new: Place, confirm: str | None) -> None:
    try:
        facts = asyncio.run(convert(old, new, confirm))
    except BackupError as error:
        new.log("convert", "failed", reason=str(error))
        raise
    if confirm is None:
        print(f"Unverschlüsselter Bestand: {sum(facts['rows'].values())} Zeilen in {len(facts['rows'])} Tabellen, "
              f"{facts['files']} Dateien ({facts['bytes']} Byte), {len(facts['missing'])} Dateien fehlen")
        print("Dabei enden alle Freigabelinks, und unfertige Uploads entfallen. Vorher entsteht ein verschlüsseltes Backup.")
        print(f"Nichts geändert. Zustimmen und ausführen mit --confirm {facts['id']}")
        return
    new.log("convert", "ok", **{k: facts[k] for k in ("backup", "backupId", "compared")})
    print(f"Verschlüsselt übernommen und verglichen: {sum(facts['compared']['rows'].values())} Zeilen, "
          f"{facts['compared']['files']} Dateien. Sicherung: {facts['backup']}")
    print("Der bisherige, UNVERSCHLÜSSELTE Bestand besteht noch und muss entfernt werden.")


if __name__ == "__main__":
    main()
