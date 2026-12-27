"""Backup und Wiederherstellung auf der Kommandozeile: `python -m immo_api.backup --help`.

Läuft neben der API, nie in ihr: Die API besitzt weder den Backup-Schlüssel noch die nötige Datenbankrolle.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import asyncpg  # type: ignore[import-untyped]

from .archive import BackupError, verify
from .backups import HISTORY, STATE, Place, create, listing, now, prune
from .journal import Journal, JournalError, adopt, head_of, rebuild
from .restoring import Report, alone, recover, restore


def place_from_env() -> Place:
    def key(name: str) -> bytes:
        path = Path(os.environ[name])
        if path.stat().st_mode & 0o077:
            raise BackupError(f"{name}: Schlüsseldatei darf nur für den Besitzer lesbar sein (chmod 600)")
        return path.read_bytes()

    try:
        folder = Path(os.environ["IMMO_BACKUP_DIR"])
        for name in ("IMMO_BACKUP_KEY_FILE", "IMMO_JOURNAL_KEY_FILE"):
            if Path(os.environ[name]).resolve().is_relative_to(folder.resolve()):
                raise BackupError(f"{name}: Schlüssel nie zusammen mit den Backups aufbewahren")
        return Place(admin_url=os.environ["IMMO_ADMIN_DATABASE_URL"], storage_root=Path(os.environ["IMMO_STORAGE_ROOT"]),
                     journal=Journal(Path(os.environ["IMMO_JOURNAL_FILE"]), key("IMMO_JOURNAL_KEY_FILE")),
                     folder=folder, key=key("IMMO_BACKUP_KEY_FILE"))
    except KeyError as error:
        raise BackupError(f"Umgebungsvariable fehlt: {error.args[0]}") from None
    except OSError as error:
        raise BackupError(f"Schlüsseldatei nicht lesbar: {error.strerror}") from None


def _find(place: Place, name: str) -> Path:
    path = Path(name)
    return path if path.exists() or path.parent != Path(".") else place.folder / name


def _show(report: Report, real: bool) -> None:
    print(f"Backup {report.backup_id} vom {report.created_at}" + (f", nur Projekt {report.project}" if report.project else ""))
    names = {"projects": "Projekte", "buildings": "Gebäude", "variants": "Varianten", "assets": "Dateien"}
    print("Ergebnis: " + ", ".join(f"{n} {names[k]}" for k, n in report.counts.items()))
    for title, lines in (("Gelöscht und deshalb nicht wiederhergestellt", report.excluded),
                         ("Ausdrücklich zurückgeholt", report.revived),
                         ("Gelöschte Knoten, die bleiben, weil Wände daran hängen", report.kept),
                         ("Heute vorhanden, danach nicht mehr", [f"{n} {names[k]}" for k, n in report.lost.items()]),
                         ("Hinweise", report.warnings), ("Zu entscheiden", report.conflicts)):
        if lines:
            print(f"{title}:")
            for line in lines:
                print(f"  {line}")
    if report.safety_backup:
        print(f"Bisheriger Stand gesichert als {report.safety_backup}")
    if real:
        print("Wiederhergestellt. " + ("Die Freigabelinks dieses Projekts sind beendet." if report.project
                                       else "Alle Freigabelinks sind beendet."))
    elif report.conflicts:
        print("Trockenlauf: So nicht wiederherstellbar. Genannte Löschungen mit --revive ausdrücklich zurücknehmen.")
    else:
        print(f"Trockenlauf erfolgreich, nichts geändert. Ausführen mit --confirm {report.backup_id}")


async def _create(place: Place, reason: str, keep: int | None) -> None:
    try:
        path, manifest = await create(place, reason=reason)
    except BackupError as error:
        place.log("create", "failed", reason=str(error))
        raise
    removed = prune(place, keep) if keep else []
    size = path.stat().st_size
    place.log("create", "ok", id=manifest["id"], file=path.name, bytes=size, rows=manifest["rows"],
              files=sum(n.startswith("files/") for n in manifest["sections"]), pruned=[p.name for p in removed])
    print(f"Backup erstellt und geprüft: {path} ({size} Byte, Kennung {manifest['id']})")


async def _restore(place: Place, options: argparse.Namespace) -> None:
    path, real = _find(place, options.file), options.confirm is not None
    asked: dict[str, Any] = {"file": path.name, "project": options.project, "revive": options.revive,
                             "journalLost": options.journal_lost}
    action = "restore" if real else "restore-check"
    try:
        report = await restore(place, path, confirm=options.confirm, project=options.project, replace=options.replace,
                               revive=options.revive, journal_lost=options.journal_lost,
                               safety_backup=not options.no_safety_backup)
    except BackupError as error:
        place.log(action, "failed", reason=str(error), **asked)
        raise
    place.log(action, "conflicts" if report.conflicts else "ok", id=report.backup_id, excluded=report.excluded,
              revived=report.revived, kept=report.kept, conflicts=report.conflicts, warnings=report.warnings, counts=report.counts,
              lost=report.lost, safetyBackup=report.safety_backup, **asked)
    _show(report, real)
    if report.conflicts:
        raise SystemExit(3)


async def _status(place: Place) -> None:
    async with place.connect() as connection:
        entries = await asyncio.to_thread(place.journal.read)
        waiting = await connection.fetchval("SELECT count(*) FROM immo.deletion_journal WHERE secured_seq IS NULL")
        objects = await connection.fetchrow("SELECT count(*), min(created_at) FROM immo.object_deletions")
        seq, _ = await head_of(connection)
    print(f"Löschjournal: {len(entries)} Einträge, unversehrt; Datenbank kennt {seq}"
          + ("" if seq == len(entries) else "  ACHTUNG: passen nicht zusammen"))
    print(f"Noch nicht gesicherte Löschungen: {waiting}")
    print(f"Noch zu entfernende Dateien: {objects[0]}" + (f", älteste seit {objects[1]:%Y-%m-%d %H:%M}" if objects[0] else ""))
    backups = [h for _, h in listing(place) if h]
    print(f"Backups: {len(backups)}" + (f", neuestes {backups[-1]['createdAt']}" if backups else ""))
    if (place.folder / STATE).exists():
        print("ACHTUNG: Eine Wiederherstellung wurde unterbrochen; `recover` ausführen")


def _due(place: Place, hours: float) -> bool:
    newest = max((datetime.fromisoformat(h["createdAt"]) for _, h in listing(place) if h),
                 default=datetime.min.replace(tzinfo=UTC))
    return now() - newest >= timedelta(hours=hours)


def _watch(place: Place, hours: float, keep: int | None) -> None:
    """Automatisches Backup; ein Fehlschlag steht im Verlauf und wird nach spätestens 15 Minuten wiederholt."""
    while True:
        wait = 60.0
        try:
            if _due(place, hours):
                with place.exclusive():
                    asyncio.run(_create(place, "automatic", keep))
        except (BackupError, JournalError, asyncpg.PostgresError, OSError) as error:
            print(f"Automatisches Backup fehlgeschlagen: {error}", file=sys.stderr, flush=True)
            wait = 900.0
        time.sleep(wait)


async def _rebuild(place: Place, confirmed: bool) -> None:
    newest = None
    for path, head in reversed(listing(place)):
        if head:
            manifest = await asyncio.to_thread(verify, path, place.key)
            if manifest["reason"] != "before-restore":  # die sichern auch einen veralteten Stand
                newest = UUID(manifest["journal"]["entry"]) if manifest["journal"]["entry"] else None
                break
    async with place.connect() as connection:
        await alone(connection, place.database)
        count = await rebuild(connection, place.journal, newest, confirmed)
    place.log("rebuild-journal", "ok", entries=count)
    print(f"Löschjournal mit {count} Einträgen aus der Datenbank neu geschrieben")


async def _adopt(place: Place) -> None:
    async with place.connect() as connection, connection.transaction():
        print(f"{await adopt(connection, place.journal)} Einträge übernommen")


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m immo_api.backup", description="Backup und Wiederherstellung")
    commands = parser.add_subparsers(dest="command", required=True)
    made = commands.add_parser("create", help="Backup erstellen und prüfen; die API darf weiterlaufen")
    made.add_argument("--keep", type=int, help="danach nur die neuesten N Backups behalten")
    watch = commands.add_parser("watch", help="regelmässig Backups erstellen, bis zum Abbruch")
    watch.add_argument("--every-hours", type=float, default=24.0)
    watch.add_argument("--keep", type=int)
    commands.add_parser("list", help="Backups im Ziel")
    commands.add_parser("history", help="Verlauf aller Vorgänge")
    commands.add_parser("status", help="Löschjournal, offene Löschungen, letztes Backup")
    commands.add_parser("recover", help="unterbrochene Wiederherstellung aufräumen")
    commands.add_parser("adopt-journal", help="vorhandenes Löschjournal in eine leere Datenbank übernehmen")
    commands.add_parser("rebuild-journal", help="verlorenes oder beschädigtes Löschjournal aus der aktuellen Datenbank "
                        "neu schreiben").add_argument("--database-is-current", action="store_true")
    commands.add_parser("verify", help="alle Prüfsummen eines Backups prüfen").add_argument("file")
    back = commands.add_parser("restore", help="wiederherstellen; ohne --confirm nur ein vollständiger Trockenlauf")
    back.add_argument("file")
    back.add_argument("--confirm", metavar="KENNUNG", help="ausführen; Kennung des Backups aus dem Trockenlauf")
    back.add_argument("--project", type=UUID, help="nur dieses Projekt")
    back.add_argument("--replace", action="store_true", help="vorhandenes Projekt durch den Stand im Backup ersetzen")
    back.add_argument("--revive", action="append", default=[], metavar="ART:ID",
                      help="diese Löschung ausdrücklich zurücknehmen; mehrfach möglich")
    back.add_argument("--journal-lost", action="store_true",
                      help="Verlust des Löschjournals hinnehmen: später Gelöschtes kann zurückkommen")
    back.add_argument("--no-safety-backup", action="store_true", help="bisherigen Stand vorher nicht sichern")
    options = parser.parse_args(arguments)
    try:
        place = place_from_env()
        if options.command == "watch":
            _watch(place, options.every_hours, options.keep)
        elif options.command == "list":
            for path, head in listing(place):
                print(f"{path.name}  " + (f"{head['createdAt']}  {head['id']}" if head else "NICHT LESBAR"))
        elif options.command == "history":
            log = place.folder / HISTORY
            print(log.read_text(encoding="utf-8") if log.exists() else "Noch keine Vorgänge", end="")
        elif options.command == "verify":
            path = _find(place, options.file)
            try:
                manifest = verify(path, place.key)
            except BackupError as error:
                place.log("verify", "failed", file=path.name, reason=str(error))
                raise
            place.log("verify", "ok", file=path.name, id=manifest["id"])
            print(f"Unversehrt und vollständig: {manifest['id']} vom {manifest['createdAt']}, "
                  f"{len(manifest['sections'])} Abschnitte. Ob es sich einspielen lässt, zeigt `restore` ohne --confirm.")
        elif options.command == "status":
            asyncio.run(_status(place))
        else:
            with place.exclusive():
                if options.command == "create":
                    if done := asyncio.run(recover(place)):
                        print(f"Unterbrochene Wiederherstellung {done}")
                    asyncio.run(_create(place, "manual", options.keep))
                elif options.command == "restore":
                    asyncio.run(_restore(place, options))
                elif options.command == "recover":
                    print(f"Wiederherstellung: {asyncio.run(recover(place)) or 'nichts zu tun'}")
                elif options.command == "rebuild-journal":
                    asyncio.run(_rebuild(place, options.database_is_current))
                else:
                    asyncio.run(_adopt(place))
    except (BackupError, JournalError) as error:
        sys.exit(f"Fehler: {error}")
    except asyncpg.PostgresError as error:
        sys.exit(f"Fehler: Datenbank ({type(error).__name__})")
    except OSError as error:
        sys.exit(f"Fehler: {error.strerror or type(error).__name__}")


if __name__ == "__main__":
    main()
