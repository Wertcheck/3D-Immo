"""Wiederherstellung (P-01): in eine eigene Datenbank laden, Löschjournal anwenden, prüfen, erst dann umschalten.

Bis zum Umschalten (zwei Umbenennungen in einer Transaktion, beim einzelnen Projekt eine Transaktion) bleibt der
Bestand unverändert. Was laut Journal gelöscht ist, kommt nur mit einer ausdrücklich genannten Rückholung zurück.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import re
from collections.abc import AsyncIterator, Collection, Iterable, Iterator, Sequence
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import asyncpg  # type: ignore[import-untyped]

from . import designing, modeling
from .archive import BackupError, Reader, verify
from .backups import APPLICATION, FILES, SEALED, STATE, Place, applied_migrations, create, known_migrations, quoted, tables
from .journal import Entry, JournalError, Lineage, VariantParts, covers, head_of, returned, secure, store_entries
from .migrate import migrate
from .sealing import Rows, SealError, closing, sealed_columns
from .storage import FileStore, sync_folders

NOBODY = UUID(int=0)
#: Art -> Tabelle und Schlüsselspalte
ROOTS = {"organization": ("organizations", "tenant_id"), "project": ("projects", "id"), "building": ("buildings", "id"),
         "variant": ("variants", "id"), "asset": ("assets", "id"), "analysis": ("analyses", "id"),
         "hint": ("hints", "id")}
#: `element:<Gebäude>/*`, `item:<Variante>/*`: alle vermerkten Teile
ALL = "*"
IN_BUILDING, IN_VARIANT = ("element", "level", "source"), ("item", "surface")
#: Was zu einem Projekt gehört; $1 ist seine ID. Reihenfolge wie die Fremdschlüssel.
_BUILDINGS = "(SELECT id FROM immo.buildings WHERE project_id = $1)"
PROJECT = {
    "projects": "id = $1", "buildings": "project_id = $1", "revisions": f"building_id IN {_BUILDINGS}",
    "conflict_states": f"building_id IN {_BUILDINGS}", "hints": f"building_id IN {_BUILDINGS}",
    "variants": f"building_id IN {_BUILDINGS}",
    "variant_revisions": f"variant_id IN (SELECT id FROM immo.variants WHERE building_id IN {_BUILDINGS})",
    "assets": "project_id = $1", "analyses": "asset_id IN (SELECT id FROM immo.assets WHERE project_id = $1)",
}

Key = tuple[str, UUID, str | None]


def key_of(entry: Entry) -> Key:
    """Bei Mitgliedschaften gehört die Organisation dazu: Eine Person kann in mehreren sein."""
    return entry.kind, entry.object_id, str(entry.tenant_id) if entry.kind == "member" else entry.part


def named(key: Key) -> str:
    kind, object_id, part = key
    return f"{kind}:{object_id}" + (f"/{part}" if part else "")


def parse_key(text: str) -> Key:
    """`project:<ID>`, `element:<Gebäude-ID>/<Element-ID>`, `item:<Varianten-ID>/<Objekt-ID>` usw."""
    kind, _, rest = text.partition(":")
    target, _, part = rest.partition("/")
    if kind not in {*ROOTS, *IN_BUILDING, *IN_VARIANT} or bool(part) != (kind not in ROOTS):
        raise BackupError(f"Rückholung nicht verstanden: {text!r}; Schreibweise wie in der Prüfliste")
    try:
        return kind, UUID(target), part or None
    except ValueError:
        raise BackupError(f"Rückholung nicht verstanden: {text!r}; ungültige ID") from None


def _final(entries: Iterable[Entry]) -> tuple[dict[Key, Entry], dict[UUID, VariantParts]]:
    """Letzter Eintrag je Objekt oder Teil; in Varianten bleibt es bei der Löschung, wenn nur Bestimmtes zurückkam."""
    latest: dict[Key, Entry] = {}
    variants: dict[UUID, VariantParts] = {}
    for entry in entries:
        if entry.kind in IN_VARIANT and entry.part:
            variants.setdefault(entry.object_id, VariantParts(())).add(entry.kind, entry.part, entry.event)
            if entry.event != "deleted":
                continue
        latest[key_of(entry)] = entry
    return latest, variants


@dataclass
class Report:
    """Was die Wiederherstellung täte oder getan hat."""

    backup_id: str
    created_at: str
    project: str | None = None
    excluded: list[str] = field(default_factory=list)
    """Gelöscht laut Journal und im Backup noch vorhanden: kommt nicht zurück."""
    revived: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)
    """Gelöschte Knoten, die an bleibenden Wänden hängen."""
    conflicts: list[str] = field(default_factory=list)
    """Verhindern die Wiederherstellung, bis sie ausdrücklich entschieden sind."""
    warnings: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    lost: dict[str, int] = field(default_factory=dict)
    """Heute vorhanden, im Ergebnis nicht mehr; steht im Sicherungs-Backup."""
    safety_backup: str | None = None
    done: bool = False


async def _exists(place: Place, name: str) -> bool:
    async with place.connect("postgres") as server:
        return bool(await server.fetchval("SELECT EXISTS (SELECT FROM pg_database WHERE datname = $1)", name))


async def _drop(place: Place, name: str) -> None:
    async with place.connect("postgres") as server:
        await server.execute(f"DROP DATABASE IF EXISTS {quoted(name)}")


def _seal(key: bytes, text: str) -> str:
    """Mit dem Backup-Schlüssel: Wer nur ins Backup-Ziel schreiben kann, darf keine Datenbank löschen lassen."""
    return hmac.new(key, b"immo-restore-state\n" + text.encode(), hashlib.sha256).hexdigest()


def _state(place: Place) -> dict[str, Any] | None:
    try:
        seal, _, text = (place.folder / STATE).read_text(encoding="utf-8").partition("\n")
        if not any(hmac.compare_digest(seal, _seal(key, text)) for key in place.keys):
            raise ValueError
        data: dict[str, Any] = json.loads(text)
    except FileNotFoundError:
        return None
    except (ValueError, TypeError):
        raise BackupError(f"{STATE} im Backup-Ziel ist verändert oder gehört zu einem anderen Schlüssel; Herkunft klären, "
                          "dann wie in BACKUP_RESTORE.md beschrieben von Hand aufräumen") from None
    if data["live"] != place.database:
        raise BackupError(f"{STATE} gehört zur Datenbank {data['live']}")
    # Ein früherer Schlüssel genügt für das Siegel. Gelöscht wird darum nur, was dieses Werkzeug selbst angelegt haben kann
    run = str(data["staging"]).removeprefix(f"{place.database}_restore_")
    if not re.fullmatch(r"[0-9a-f]{8}", run) or data["old"] != f"{place.database}_before_{run}" \
            or data["safety"] and not data["exists"]:
        raise BackupError(f"{STATE} nennt fremde Datenbanken; Herkunft klären, dann von Hand aufräumen")
    return data


def _write_state(place: Place, state: dict[str, Any]) -> None:
    part, text = place.folder / f"{STATE}.neu", json.dumps(state)
    part.unlink(missing_ok=True)
    with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        file.write(f"{_seal(place.key, text)}\n{text}")
        file.flush()
        os.fsync(file.fileno())
    os.replace(part, place.folder / STATE)
    sync_folders(place.folder, place.folder)


async def recover(place: Place) -> str | None:
    """Bringt eine unterbrochene Wiederherstellung zu Ende oder nimmt sie zurück; der Aufrufer hält `exclusive`.

    Massgeblich ist die Datenbank: Existiert die beiseitegelegte (oder erstmals eine), war das Umschalten vollzogen.
    Bis zum Schluss bleibt die Datenbank für die Anwendung gesperrt; sonst verschwänden hier deren neue Dateien.
    """
    state = _state(place)
    if state is None:
        return None
    live, files = await _exists(place, state["live"]), list(state["files"])
    switched = await _exists(place, state["old"]) if state["exists"] else live
    await _drop(place, state["staging"])
    if state.get("writing"):
        with suppress(BackupError):  # nur solange die Anwendung ausgesperrt ist, stammt alles Angefangene von hier
            async with place.connect("postgres") as server:
                await alone(server, state["live"])
            place.store().drop_parts(0)
        state["writing"] = False  # ein erneutes `recover` könnte schon neben ihr laufen
        _write_state(place, state)
    if not live:
        await place.store().delete(files)
    else:
        async with place.connect(state["live"]) as connection:
            if switched:
                await alone(connection, state["live"])
            used = {r["key"] for r in await connection.fetch(f"SELECT key FROM ({FILES}) f")}
            await place.store().delete([k for k in files if k not in used])
            if switched and state["safety"]:
                await _remove_unused(place, used)
            await _secure_after(place, connection, switched, state["journalLost"])
        if state["limit"] is not None:
            async with place.connect("postgres") as server:
                await server.execute(f"ALTER DATABASE {quoted(state['live'])} CONNECTION LIMIT {int(state['limit'])}")
        if switched and state["safety"]:
            # zuletzt: solange es sie gibt, setzt ein erneutes `recover` hier fort
            await _drop(place, state["old"])
    (place.folder / STATE).unlink()
    return "abgeschlossen" if switched else "aufgeräumt, es gilt der Stand der Datenbank"


async def _secure_after(place: Place, connection: asyncpg.Connection, switched: bool, lost: bool) -> None:
    """Rückholungen und, nach einem Verlust, das ganze bekannte Journal in die Datei."""
    if "0007_backup.sql" not in await applied_migrations(connection):
        return
    try:
        if switched and lost and not _readable(place):
            place.journal.set_aside()
        if not await secure(connection, place.journal):
            raise JournalError("Die Datenbank ist älter als das Löschjournal")
    except JournalError as error:
        if switched:
            raise BackupError(f"Wiederhergestellt, aber das Journal ist nicht gesichert: {error}. Danach `recover`") from None
        place.log("journal", "failed", reason=str(error))  # die Einträge bleiben offen; die API startet nicht ohne sie


async def _remove_unused(place: Place, used: Iterable[str]) -> int:
    """Dateien ohne Eintrag im neuen Stand; sie stehen im Sicherungs-Backup oder waren gelöscht."""
    wanted, keys = set(used), []
    for area in ("original", "preview", "quarantine", "shared"):
        keys += [p.relative_to(place.storage_root).as_posix() for p in place.storage_root.glob(f"*/{area}/*")]
    unused = [k for k in keys if k not in wanted]
    return len(unused) - len(await place.store().delete(unused))


async def alone(connection: asyncpg.Connection, live: str) -> None:
    others = await connection.fetchval(
        "SELECT count(*) FROM pg_stat_activity WHERE datname = $1 AND backend_type = 'client backend' "
        "AND application_name <> $2", live, APPLICATION)
    if others:
        raise BackupError(f"Die Anwendung läuft noch ({others} Verbindungen); erst API und Aufträge beenden")


async def _lock(place: Place, state: dict[str, Any]) -> None:
    """Sperrt die laufende Datenbank für die Anwendung bis zum Ende von `recover`. Ist noch jemand verbunden, geschieht
    nichts."""
    live = state["live"]
    async with place.connect("postgres") as server:
        state["limit"] = await server.fetchval("SELECT datconnlimit FROM pg_database WHERE datname = $1", live)
        _write_state(place, state)
        await server.execute(f"ALTER DATABASE {quoted(live)} CONNECTION LIMIT 0")
        await alone(server, live)


def _check_schema(manifest: dict[str, Any]) -> list[str]:
    known, schema = known_migrations(), manifest["schema"]
    unknown = sorted(set(schema) - set(known))
    if unknown:
        raise BackupError(f"Backup stammt aus einer neueren Programmversion (Schema {unknown[-1]}); erst aktualisieren")
    changed = [n for n in schema if schema[n] != known[n]]
    if changed or list(schema) != sorted(known)[:len(schema)] or "0007_backup.sql" not in schema:
        raise BackupError(f"Schema des Backups ist nicht verträglich ({', '.join(changed) or 'Reihenfolge'})")
    return list(schema)


async def _load(place: Place, path: Path, manifest: dict[str, Any], staging: str) -> None:
    """Legt die Datenbank im Schema des Backups an, füllt sie und migriert sie auf den heutigen Stand.

    Klartext erreicht PostgreSQL dabei nie: Auch ein Backup von vor der Verschlüsselung wird in deren Schema geladen.
    """
    names, vault = _check_schema(manifest), place.vault
    if vault is None:
        raise BackupError("Wiederherstellen gibt es nur verschlüsselt")
    if SEALED not in names:
        names.append(SEALED)
    async with place.connect("postgres") as server:
        if not await server.fetchval("SELECT count(*) = 3 FROM pg_roles WHERE rolname IN "
                                     "('immo_owner', 'immo_app', 'immo_definer')"):
            raise BackupError("Datenbankrollen fehlen; zuerst migrations/bootstrap_roles.sql ausführen")
        await server.execute(f"CREATE DATABASE {quoted(staging)} OWNER immo_owner TEMPLATE template0 "
                             "CONNECTION LIMIT 0")
    async with place.connect(staging) as connection:
        await connection.execute("SET SESSION AUTHORIZATION immo_owner")
        await migrate(connection, only=names)
        await connection.execute("RESET SESSION AUTHORIZATION")
        columns = await tables(connection)
        if {t: sorted(c) for t, c in columns.items()} != {t: sorted(c) for t, c in manifest["columns"].items()}:
            raise BackupError("Tabellen des Backups passen nicht zu seinem Schema")
        sealed = await sealed_columns(connection)
        await connection.execute("INSERT INTO immo.key_check (sealed) VALUES ($1)", "3d-immo")
        loaded: list[str] = []
        with Reader(path, place.keys, manifest["id"]) as reader:
            for name, content in reader.sections():
                if not name.startswith("tables/"):
                    continue  # Dateien erst, wenn feststeht, welche bleiben

                table = name.removeprefix("tables/")
                if table not in columns:
                    raise BackupError(f"Unbekannte Tabelle im Backup: {table}")
                rows = closing(vault, table, manifest["columns"][table], sealed.get(table, []))

                async def source(content: Iterator[bytes] = content, rows: Rows = rows) -> AsyncIterator[bytes]:
                    for chunk in content:
                        if ready := rows.feed(chunk):
                            yield ready
                    rows.end()

                status = await connection.copy_to_table(
                    table, schema_name="immo", columns=manifest["columns"][table], source=source(), format="text")
                if int(status.split()[-1]) != manifest["rows"][table]:
                    raise BackupError(f"Tabelle {table} ist unvollständig")
                loaded.append(table)
        if sorted(loaded) != sorted(columns):
            raise BackupError("Backup enthält nicht alle Tabellen")
        for table in ("audit_log", "deletion_journal"):
            await connection.execute(f"SELECT setval(pg_get_serial_sequence('immo.{table}', 'id'), "
                                     f"(SELECT coalesce(max(id), 0) + 1 FROM immo.{table}), false)")
        await connection.execute("SET SESSION AUTHORIZATION immo_owner")
        await migrate(connection)
        await connection.execute("RESET SESSION AUTHORIZATION")


async def _journal_for(place: Place, staging: asyncpg.Connection, live: asyncpg.Connection | None,
                       manifest: dict[str, Any], journal_lost: bool, warnings: list[str]) -> list[Entry]:
    """Alle bekannten Löschentscheidungen in ihrer Reihenfolge. Ein unvollständiges Journal ist ein Fehler."""
    problem, entries = "", list[Entry]()
    try:
        entries = await asyncio.to_thread(place.journal.read)
        head = manifest["journal"]
        if not covers(entries, (head["seq"], UUID(head["entry"]) if head["entry"] else None)):
            problem = "Das Löschjournal ist älter als das Backup oder fehlt"
        elif live is not None and not covers(entries, await head_of(live)):
            problem = "Das Löschjournal ist älter als die heutige Datenbank oder fehlt"
    except JournalError as error:
        problem = str(error)
    if problem and not journal_lost:
        raise BackupError(f"{problem}. Später Gelöschtes wäre unbemerkt wieder da. Journal wiederbeschaffen oder den "
                          "Verlust mit --journal-lost ausdrücklich hinnehmen")
    if problem:
        warnings.append(f"{problem}: Löschungen nach dem letzten bekannten Eintrag bleiben unberücksichtigt")
    known = {e.entry_id for e in entries}
    columns = "SELECT entry_id, tenant_id, kind, object_id, part, event, actor_id, at FROM immo.deletion_journal ORDER BY id"
    older = [Entry.from_row(r) for r in await staging.fetch(columns)]
    if live is not None:
        older += [Entry.from_row(r) for r in await live.fetch(columns)]
    # Nur bei Verlust oder als Trockenlauf gibt es Einträge, die noch nicht in der Datei stehen
    missing = [e for e in {e.entry_id: e for e in older}.values() if e.entry_id not in known]
    merged = entries + missing
    return merged if not problem else sorted(merged, key=lambda e: e.at)


async def _replay(connection: asyncpg.Connection, entries: Sequence[Entry], known: set[UUID], revive: set[Key],
                  report: Report) -> None:
    """Wendet das Journal auf den geladenen Stand an. Danach steht dort nichts mehr, was als gelöscht gilt.

    `known`: Einträge, die das Backup selbst schon enthielt.
    """
    latest, variants = _final(e for e in entries if e.kind != "split")
    splits: dict[UUID, list[str]] = {}
    every: set[Key] = set()
    for entry in entries:
        if entry.kind == "split" and entry.part:
            splits.setdefault(entry.object_id, []).append(entry.part)
    gone = {k: e for k, e in latest.items() if e.event == "deleted" and k[0] not in ("share",)}
    for key in [k for k in revive if k[2] == ALL]:
        group = IN_BUILDING if key[0] in IN_BUILDING else IN_VARIANT
        revive.discard(key)
        if not (some := {k for k in gone if k[0] in group and k[1] == key[1]}):
            raise BackupError(f"Nicht als gelöscht vermerkt: {named(key)}")
        revive |= some
        every |= some
    for key in sorted(revive - set(gone), key=named):
        raise BackupError(f"Nicht als gelöscht vermerkt: {named(key)}")
    asked = set(revive) - every
    lineages = {i: Lineage(parts) for i, parts in splits.items()}
    # mit einer ganzen Wand gelten auch die Stücke, in die sie einmal geteilt war, als zurückgeholt
    revive |= {k for k in gone if k[0] == "element" and k[1] in lineages
               and any(("element", k[1], origin) in revive for origin in lineages[k[1]].origins(k[2] or ""))}
    # mit einer Etage kommt zurück, was mit ihr verschwand: Eine Löschung hat für alles dieselbe Zeit.
    # Erst nach den Wänden: Ein schon vorher einzeln gelöschtes Stück bleibt gelöscht
    with_level = {k for k, e in gone.items() if k[0] == "element" and k not in revive
                  and any(r[:2] == ("level", k[1]) and gone[r].at == e.at for r in asked)}
    revive |= with_level

    # Journal der neuen Datenbank ist das ganze bekannte Journal, dahinter die Rückholungen
    await connection.execute("DELETE FROM immo.deletion_journal")
    await store_entries(connection, entries)

    # Rückholung -> Teil, wie es im Journal steht
    contained: dict[Key, str | None] = {k: None for k in revive if k[0] in ROOTS and await _present(connection, k)}
    for key in gone:
        if key[0] in ROOTS and key not in revive:
            table, column = ROOTS[key[0]]
            if await connection.fetchval(f"DELETE FROM immo.{table} WHERE {column} = $1 RETURNING 1", key[1]):
                report.excluded.append(named(key))
    for key, entry in latest.items():
        if key[0] != "member":
            continue
        if entry.event == "deleted":
            if await connection.fetchval("DELETE FROM immo.memberships WHERE tenant_id = $1 AND user_id = $2 RETURNING 1",
                                         entry.tenant_id, key[1]):
                report.excluded.append(named(key))
        else:
            await connection.execute("UPDATE immo.memberships SET role = $3 WHERE tenant_id = $1 AND user_id = $2",
                                     entry.tenant_id, key[1], entry.part)
    for row in await connection.fetch("SELECT tenant_id FROM immo.organizations o WHERE NOT EXISTS (SELECT FROM "
                                      "immo.memberships m WHERE m.tenant_id = o.tenant_id AND m.role = 'owner')"):
        report.warnings.append(f"organization:{row[0]} hat danach keinen Owner mehr")

    inner: dict[UUID, list[Entry]] = {}
    for key, entry in gone.items():
        if key[0] in (*IN_BUILDING, *IN_VARIANT):
            inner.setdefault(key[1], []).append(entry)
    for object_id, parts in inner.items():
        if parts[0].kind in IN_BUILDING:
            contained |= await _replay_building(connection, object_id, parts, lineages.get(object_id, Lineage(())), revive, with_level,
                                                report)
        else:
            contained |= await _replay_variant(connection, object_id, parts, variants[object_id], known, revive,
                                                 report)
    for key in sorted(revive, key=named):
        if key not in contained and key not in asked:
            continue
        if key not in contained:
            report.conflicts.append(f"{named(key)}: Rückholung nicht möglich, im Backup nicht enthalten oder mit "
                                    "dem übergeordneten Objekt gelöscht")
        elif key[0] in ROOTS and not await _present(connection, key):
            report.conflicts.append(f"{named(key)}: Rückholung nicht möglich, auch das übergeordnete Objekt ist gelöscht")
        else:
            if named(key) not in report.kept:
                report.revived.append(named(key))
            await store_entries(connection, [Entry(uuid4(), gone[key].tenant_id, key[0], key[1], contained[key],
                                                   "restored", None, datetime.now(UTC))])
    for key, entry in latest.items():
        if key[0] in ROOTS and entry.event == "restored" and entry.entry_id not in known and await _present(connection, key):
            report.warnings.append(f"{named(key)}: nach diesem Backup gelöscht und aus einem Backup zurückgeholt. Hier "
                                   "kommt es mit allem wieder, was dieses Backup enthält")


async def _parts_of(document: str, name: str) -> dict[tuple[str, str], str | None]:
    try:
        return await asyncio.to_thread(modeling.parts_of, document)
    except ValueError as error:  # ohne Werte aus dem Modell
        raise BackupError(f"Building Model nicht lesbar: {name} ({type(error).__name__})") from None


async def _compare(connection: asyncpg.Connection, current: asyncpg.Connection, revive: set[Key], report: Report) -> None:
    """Unabhängig vom Journal: Was heute in einem Gebäude oder einer Variante fehlt und danach da wäre, wird genannt."""
    async def in_building(document: str, name: str) -> dict[tuple[str, ...], str]:
        labels = {"level": " (Etage)", "source": " (Quelle)"}
        return {k: k[1] + labels.get(k[0], "") for k in await _parts_of(document, name)}

    async def in_variant(document: str, name: str) -> dict[tuple[str, ...], str]:
        return {(kind, part, what): f"{part} ({what})" for (kind, part), what in designing.parts(json.loads(document)).items()}

    heads = {
        "building": ("SELECT b.id, r.id AS head, r.document FROM immo.buildings b JOIN immo.revisions r ON "
                     "r.building_id = b.id AND r.seq = b.head_seq WHERE b.id = $1", in_building),
        "variant": ("SELECT id, document AS head, document FROM immo.variants WHERE id = $1", in_variant)}
    for kind, (query, parts) in heads.items():
        for row in await connection.fetch(f"SELECT id FROM immo.{kind}s ORDER BY id"):
            then, name = await connection.fetchrow(query, row["id"]), f"{kind}:{row['id']}"
            try:
                today = await current.fetchrow(query, row["id"])
            except SealError:  # gerade dann wird ein Backup gebraucht
                report.warnings.append(f"{name}: heutiger Stand ist nicht lesbar; kein Vergleich, es schützt nur das Journal")
                continue
            if today is None or today["head"] == then["head"]:
                continue
            old = await parts(today["document"], name)
            back = [text for key, text in (await parts(then["document"], name)).items()
                    if key not in old and (key[0], row["id"], key[1]) not in revive]
            if back:
                report.warnings.append(f"{name}: heute nicht vorhanden, danach wieder da: {_some(back)}")


def _some(names: Collection[str]) -> str:
    return ", ".join(sorted(names)[:50]) + (f" und {len(names) - 50} weitere" if len(names) > 50 else "")


async def _name_returned(connection: asyncpg.Connection, entries: Sequence[Entry], known: set[UUID], revive: set[Key],
                         report: Report) -> None:
    """Ohne heutigen Stand zum Vergleich: Teile, die nach dem Backup gelöscht und wieder zurückgeholt wurden. Durch eine
    andere Wiederherstellung können sie zuletzt trotzdem gefehlt haben; das steht nicht im Journal."""
    later: dict[tuple[str, UUID], set[tuple[str, str]]] = {}
    for e in entries:
        if e.event != "deleted" or e.entry_id in known or e.kind not in (*IN_BUILDING, *IN_VARIANT):
            continue
        if key_of(e) not in revive and named(key_of(e)) not in report.kept:
            kind = "building" if e.kind in IN_BUILDING else "variant"
            later.setdefault((kind, e.object_id), set()).add((e.kind, e.part or ""))
    for (kind, object_id), gone in sorted(later.items()):
        name = f"{kind}:{object_id}"
        if kind == "building":
            document = await connection.fetchval("SELECT r.document FROM immo.buildings b JOIN immo.revisions r ON "
                                                 "r.building_id = b.id AND r.seq = b.head_seq WHERE b.id = $1", object_id)
            here = {k: k[1] for k in await _parts_of(document, name)} if document else {}
            lineage = Lineage(e.part for e in entries if e.kind == "split" and e.object_id == object_id and e.part)
            walls = {part for of, part in here if of == "element"}  # ein Stück kann in der ganzen Wand stecken
            gone |= {("element", origin) for of, part in gone if of == "element" and (origin := lineage.elsewhere(part, walls))}
        else:
            document = await connection.fetchval("SELECT document FROM immo.variants WHERE id = $1", object_id)
            here = {k: f"{k[1]} ({what})" for k, what in designing.parts(json.loads(document)).items()} if document else {}
        if back := [here[k] for k in gone if k in here]:
            report.warnings.append(f"{name}: nach diesem Backup gelöscht und wieder zurückgeholt, danach da: {_some(back)}")


async def _present(connection: asyncpg.Connection, key: Key) -> bool:
    table, column = ROOTS[key[0]]
    return bool(await connection.fetchval(f"SELECT EXISTS (SELECT FROM immo.{table} WHERE {column} = $1)", key[1]))


async def _replay_building(connection: asyncpg.Connection, building_id: UUID, entries: list[Entry], lineage: Lineage,
                           revive: set[Key], with_level: set[Key], report: Report) -> dict[Key, str | None]:
    """`with_level`: nur zurückgeholt, weil es zugleich mit einer zurückgeholten Etage verschwand."""
    row = await connection.fetchrow(
        "SELECT b.tenant_id, b.head_seq, r.document, r.created_by FROM immo.buildings b JOIN immo.revisions r "
        "ON r.building_id = b.id AND r.seq = b.head_seq WHERE b.id = $1", building_id)
    if row is None:
        return {}
    name = f"building:{building_id}"
    here = await _parts_of(row["document"], name)
    # In derselben Anfrage kann auch etwas auf einer anderen Etage gelöscht sein
    elements = {i for kind, i in here if kind == "element"}
    times = {key_of(e): e.at for e in entries}
    for key in [k for k in with_level if k[1] == building_id]:
        part = key[2] or ""
        level = here.get(("element", part if part in elements else lineage.elsewhere(part, elements) or ""))
        if level and (("level", building_id, level) not in revive or times[key] != times.get(("level", building_id, level))):
            revive.discard(key)
    going = {(e.kind, e.part or "") for e in entries if key_of(e) not in revive}
    # was nach Etagen und Bauteilen bleibt; mit einer Etage geht alles auf ihr
    staying = {i for (kind, i), level in here.items() if kind == "element" and (kind, i) not in going
               and ("level", level) not in going}
    # Ein Knoten verschwindet auch, wenn eine Teilung zurückgenommen wird. Für sich ist er kein Inhalt
    held = await asyncio.to_thread(modeling.nodes_of, row["document"], staying)
    contained: dict[Key, str | None] = {}
    wanted: list[Entry] = []
    for entry in entries:
        key, part, there = key_of(entry), entry.part or "", (entry.kind, entry.part or "") in here
        element = entry.kind == "element"
        origin = lineage.elsewhere(part, staying) if element else None
        if key in revive:
            if there or origin:
                contained[key] = part
        elif element and there and ("level", here["element", part]) in going:
            continue  # steht bei der Etage
        elif element and there and part in held:
            revive.add(key)
            report.kept.append(named(key))
            contained[key] = part
        elif element and (copy := lineage.overlapping(part, staying)):
            report.conflicts.append(f"{named(key)}: gelöscht, aber im Backup kann {copy} dieselbe Fläche bedecken (Wand "
                                    "damals anders geteilt)")
        elif there:
            wanted.append(entry)
        elif origin:
            report.conflicts.append(f"{named(key)}: gelöscht, aber im Backup noch in {origin} enthalten (Wand damals "
                                    "nicht oder anders geteilt)")
    if not wanted:
        return contained
    conflicts = [r["document"] for r in await connection.fetch(
        "SELECT DISTINCT ON (id) document FROM immo.conflict_states WHERE building_id = $1 ORDER BY id, seq DESC",
        building_id)]
    results, failed = await asyncio.to_thread(modeling.delete_again, row["document"], conflicts, [
        (e.kind, e.part or "", str(e.actor_id or NOBODY),
         e.at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")) for e in wanted])
    for entry in wanted:
        if reason := failed.get((entry.kind, entry.part or "")):
            report.conflicts.append(f"{named(key_of(entry))}: Löschung lässt sich auf den älteren Stand nicht anwenden "
                                    f"({reason})")
        else:
            report.excluded.append(named(key_of(entry)))
    if failed:
        return contained
    if results:  # mit einem ausgeschlossenen Teil kann auch Zurückgeholtes verschwunden sein
        end = await _parts_of(results[-1]["document"], name)
        elements = {i for kind, i in end if kind == "element"}
        contained = {k: p for k, p in contained.items() if (k[0], k[2]) in end
                     or k[0] == "element" and lineage.elsewhere(k[2] or "", elements)}
    for seq, result in enumerate(results, row["head_seq"] + 1):
        # die löschende Person steht in den Operationen; die Spalte verlangt eine im Backup bekannte
        await connection.execute(
            "INSERT INTO immo.revisions (tenant_id, building_id, seq, id, parent_id, document, created_by) "
            "VALUES ($1,$2,$3,$4,$5,$6,$7)", row["tenant_id"], building_id, seq, result["id"], result["parentId"],
            result["document"], row["created_by"])
        await connection.executemany(
            "INSERT INTO immo.conflict_states (tenant_id, building_id, id, seq, status, resolution, document) "
            "VALUES ($1,$2,$3,$4,$5,$6,$7)", [(row["tenant_id"], building_id, c["id"], seq, c["status"],
                                              c["resolution"], c["document"]) for c in result["conflicts"]])
        await connection.execute(
            "UPDATE immo.buildings SET head_seq = $2, head_revision = $3, bytes = bytes + $4 WHERE id = $1",
            building_id, seq, result["id"],
            len(result["document"].encode()) + sum(len(c["document"].encode()) for c in result["conflicts"]))
    return contained


async def _replay_variant(connection: asyncpg.Connection, variant_id: UUID, entries: list[Entry], states: VariantParts,
                          known: set[UUID], revive: set[Key], report: Report) -> dict[Key, str | None]:
    """Kannte das Backup die Löschung schon und enthält das Teil trotzdem, entstand danach ein neues mit derselben ID."""
    row = await connection.fetchrow(
        "SELECT v.*, r.created_by AS editor FROM immo.variants v JOIN immo.variant_revisions r "
        "ON r.variant_id = v.id AND r.revision = v.revision WHERE v.id = $1", variant_id)
    if row is None:
        return {}
    here = designing.parts(json.loads(row["document"]))
    found = [e for e in entries if (e.kind, e.part or "") in here and (e.entry_id not in known or key_of(e) in revive)]
    contained: dict[Key, str | None] = {
        key_of(e): returned(e.part or "", here[e.kind, e.part or ""]) for e in found if key_of(e) in revive}
    drop = [e for e in found if key_of(e) not in revive
            and states.deleted((e.kind, e.part or ""), here[e.kind, e.part or ""])]
    if drop:
        variant = designing.without(row["document"], {(e.kind, e.part or "") for e in drop})
        document = json.dumps(variant, ensure_ascii=False, separators=(",", ":"))
        await connection.execute(
            "INSERT INTO immo.variant_revisions (tenant_id, variant_id, revision, building_revision_id, document, "
            "author, created_by) VALUES ($1,$2,$3,$4,$5,'user',$6)", row["tenant_id"], variant_id, variant["revision"],
            variant["buildingRevisionId"], document, row["editor"])
        await connection.execute("UPDATE immo.variants SET revision = $2, document = $3, bytes = bytes + $4 WHERE id = $1",
                                 variant_id, variant["revision"], document, len(document.encode()))
        report.excluded += [named(key_of(e)) for e in drop]
    return contained


async def _settle(connection: asyncpg.Connection) -> None:
    """Freigaben, Idempotenzschlüssel und halbe Uploads gelten nicht über eine Wiederherstellung hinweg."""
    await connection.execute("DELETE FROM immo.shares")
    await connection.execute("DELETE FROM immo.share_ends")
    await connection.execute("UPDATE immo.projects SET share_epoch = share_epoch + 1")
    await connection.execute("DELETE FROM immo.idempotency_keys")
    await connection.execute("DELETE FROM immo.assets WHERE status <> 'ready'")
    await connection.execute("DELETE FROM immo.object_deletions")  # Dateien kommen nur für vorhandene Zeilen zurück
    await connection.execute("UPDATE immo.analyses SET lease = NULL, lease_until = now() WHERE status = 'running'")


async def _validate(connection: asyncpg.Connection, manifest: dict[str, Any], entries: Sequence[Entry],
                    known: set[UUID], revive: set[Key], report: Report) -> None:
    """Unabhängig vom Anwenden: Verläufe, Bezüge und Löschungen des Ergebnisses."""
    broken = await connection.fetch(
        "SELECT b.id FROM immo.buildings b LEFT JOIN LATERAL (SELECT count(*) AS n, max(seq) AS top, "
        "  bool_and(parent_id IS NOT DISTINCT FROM previous) AS linked FROM (SELECT seq, parent_id, "
        "    lag(id) OVER (ORDER BY seq) AS previous FROM immo.revisions r WHERE r.building_id = b.id) c) h ON true "
        "WHERE h.n = 0 OR h.top <> b.head_seq OR h.n <> b.head_seq + 1 OR NOT h.linked OR NOT EXISTS ("
        "  SELECT FROM immo.revisions r WHERE r.building_id = b.id AND r.seq = b.head_seq AND r.id = b.head_revision)")
    if broken:
        raise BackupError(f"Verlauf unvollständig: building:{broken[0][0]}")
    broken = await connection.fetch(
        "SELECT v.id FROM immo.variants v WHERE NOT EXISTS (SELECT FROM immo.revisions r WHERE "
        "r.building_id = v.building_id AND r.id = v.building_revision_id) OR v.revision <> (SELECT max(revision) "
        "FROM immo.variant_revisions h WHERE h.variant_id = v.id)")
    if broken:
        raise BackupError(f"Variante ohne passenden Gebäudestand oder Verlauf: variant:{broken[0][0]}")

    last, variants = _final(entries)
    gone = {k for k, e in last.items() if e.event == "deleted"
            and not (e.kind in IN_VARIANT and e.entry_id in known)} - revive
    for key in gone:
        if key[0] in ROOTS and await _present(connection, key):
            raise BackupError(f"Gelöschtes wäre wieder da: {named(key)}")
    for row in await connection.fetch("SELECT b.id FROM immo.buildings b ORDER BY b.id"):
        document = await connection.fetchval(
            "SELECT document FROM immo.revisions r JOIN immo.buildings b ON b.id = r.building_id AND b.head_seq = r.seq "
            "WHERE b.id = $1", row["id"])
        try:
            here = await _parts_of(document, f"building:{row['id']}")
            if count := await asyncio.to_thread(modeling.findings, document):
                report.warnings.append(f"building:{row['id']} verletzt {count} Invarianten, wie schon im Backup")
        except ValueError as error:
            raise BackupError(f"Building Model nicht lesbar: building:{row['id']} ({type(error).__name__})") from None
        if back := {k for k in gone if k[0] in IN_BUILDING and k[1] == row["id"] and (k[0], k[2]) in here}:
            raise BackupError(f"Gelöschtes wäre wieder da: {named(min(back, key=named))}")
    for row in await connection.fetch("SELECT id, building_id, document FROM immo.variants"):
        try:
            variant = designing.parsed(row["document"])
        except ValueError as error:
            raise BackupError(f"Einrichtung nicht lesbar: variant:{row['id']} ({type(error).__name__})") from None
        if (variant["id"], variant["buildingId"]) != (str(row["id"]), str(row["building_id"])):
            raise BackupError(f"Einrichtung gehört nicht zu ihrem Gebäude: variant:{row['id']}")
        content = designing.parts(variant)
        if back := {k for k in gone if k[1] == row["id"] and k[2] and (k[0], k[2]) in content
                    and variants[row["id"]].deleted((k[0], k[2]), content[k[0], k[2]])}:
            raise BackupError(f"Gelöschtes wäre wieder da: {named(min(back, key=named))}")
    rights = {(e.tenant_id, e.object_id): e for e in entries if e.kind == "member"}
    for row in await connection.fetch("SELECT tenant_id, user_id, role FROM immo.memberships"):
        right = rights.get((row["tenant_id"], row["user_id"]))
        if right is not None and (right.event == "deleted" or right.part != row["role"]):
            raise BackupError(f"Entzogenes Recht wäre wieder da: member:{row['user_id']}/{row['tenant_id']}")
    files = {name.removeprefix("files/"): f for name, f in manifest["sections"].items() if name.startswith("files/")}
    for item in await connection.fetch(FILES):
        have = files.get(item["key"])
        if have is None:
            raise BackupError(f"Datei fehlt im Backup: asset:{item['id']}")
        if have["size"] != item["size"] or item["sha256"] not in (None, have["sha256"]):
            raise BackupError(f"Datei passt nicht zu ihrem Eintrag: asset:{item['id']}")


async def _counts(connection: asyncpg.Connection, project: UUID | None) -> dict[str, set[UUID]]:
    out: dict[str, set[UUID]] = {}
    for table in ("projects", "buildings", "variants", "assets"):
        where, arguments = (f" WHERE {PROJECT[table]}", [project]) if project else ("", [])
        out[table] = {r["id"] for r in await connection.fetch(f"SELECT id FROM immo.{table}{where}", *arguments)}
    return out


async def _stored(store: FileStore, key: str, sha256: str) -> bool:
    digest = hashlib.sha256()
    try:
        _, content = await store.read(key)
        async for chunk in content:
            digest.update(chunk)
    except (FileNotFoundError, SealError):
        return False
    return digest.hexdigest() == sha256


async def _write_files(place: Place, path: Path, identity: str, wanted: dict[str, str]) -> None:
    """Schreibt nur Dateien, zu denen es im Ergebnis eine Zeile gibt. Was schon richtig da liegt, bleibt unberührt,
    Beschädigtes wird unteilbar ersetzt."""
    store, left = place.store(), set(wanted)
    with Reader(path, place.keys, identity) as reader:
        for name, content in reader.sections():
            key = name.removeprefix("files/")
            if not name.startswith("files/") or key not in left:
                continue

            async def chunks() -> AsyncIterator[bytes]:
                for chunk in content:
                    yield chunk

            left.discard(key)
            if not await _stored(store, key, wanted[key]):
                await store.write(key, chunks())
    if left:
        raise BackupError("Backup enthält nicht alle Dateien")
    for key, sha256 in wanted.items():  # was tatsächlich in der Ablage liegt
        if not await _stored(store, key, sha256):
            raise BackupError("Eine Datei liess sich nicht richtig ablegen")


async def _copy_project(source: asyncpg.Connection, target: asyncpg.Connection, project: UUID, replace: bool) -> None:
    """Innerhalb der Transaktion von `target`: bisherigen Stand des Projekts durch den aus `source` ersetzen."""
    columns = await tables(target)
    tenant = await source.fetchval("SELECT tenant_id FROM immo.projects WHERE id = $1", project)
    if not await target.fetchval("SELECT EXISTS (SELECT FROM immo.organizations WHERE tenant_id = $1)", tenant):
        raise BackupError("Die Organisation des Projekts gibt es nicht mehr; nur eine vollständige Wiederherstellung hilft")
    people: set[UUID] = set()
    for table in ("revisions", "variants", "variant_revisions", "assets", "analyses"):
        people |= {r[0] for r in await source.fetch(
            f"SELECT DISTINCT created_by FROM immo.{table} WHERE {PROJECT[table]}", project)}
    known = {r[0] for r in await target.fetch("SELECT id FROM immo.users WHERE id = ANY ($1)", list(people))}
    if people - known:
        raise BackupError("Das Backup stammt aus einer anderen Installation: beteiligte Personen sind hier unbekannt")
    if replace:
        await target.execute("DELETE FROM immo.projects WHERE id = $1", project)
    for table in PROJECT:
        queue: asyncio.Queue[bytes | None] = asyncio.Queue(16)

        async def produce(names: str, table: str = table, queue: asyncio.Queue[bytes | None] = queue) -> str:
            try:
                return str(await source.copy_from_query(
                    f"SELECT {names} FROM immo.{table} WHERE {PROJECT[table]}", project, output=queue.put,
                    format="text"))
            finally:
                await queue.put(None)

        async def consume(queue: asyncio.Queue[bytes | None] = queue) -> AsyncIterator[bytes]:
            while (chunk := await queue.get()) is not None:
                yield chunk

        try:
            async with asyncio.TaskGroup() as group:
                producer = group.create_task(produce(", ".join(map(quoted, columns[table]))))
                status = await target.copy_to_table(table, schema_name="immo", columns=columns[table],
                                                    source=consume(), format="text")
        except ExceptionGroup as errors:
            raise BackupError(f"Tabelle {table}: {type(errors.exceptions[0]).__name__}") from None
        if status != producer.result():
            raise BackupError(f"Tabelle {table} wurde nicht vollständig übernommen")
    keys = [r["key"] for r in await source.fetch(FILES)]
    await target.execute("DELETE FROM immo.object_deletions WHERE key = ANY ($1)", keys)  # vom Ersetzen angemeldet


async def restore(place: Place, path: Path, *, confirm: str | None = None, project: UUID | None = None,
                  replace: bool = False, revive: Sequence[str] = (), journal_lost: bool = False,
                  other_key: bool = False, safety_backup: bool = True) -> Report:
    """Ohne `confirm` ein vollständiger Trockenlauf: alles bis auf das Umschalten. Der Aufrufer hält `exclusive`.

    `confirm` ist die Kennung des Backups. Bestand, Dateien und Journal bleiben bei jedem Fehler wie zuvor. Ausnahme:
    Dateien, die sich mit dem heutigen Schlüsselbund nicht lesen lassen, können schon durch die aus dem Backup ersetzt sein.
    """
    await recover(place)
    keys = {parse_key(text) for text in revive}
    manifest = await asyncio.to_thread(verify, path, place.keys)
    _check_schema(manifest)
    if confirm is not None and confirm != manifest["id"]:
        raise BackupError(f"Zur Bestätigung die Kennung des Backups angeben: {manifest['id']}")
    report = Report(manifest["id"], manifest["createdAt"], str(project) if project else None)
    run = uuid4().hex[:8]
    live, staging, old = place.database, f"{place.database}_restore_{run}", f"{place.database}_before_{run}"
    exists = await _exists(place, live)
    if project and not exists:
        raise BackupError("Ein einzelnes Projekt braucht eine vorhandene Datenbank")
    if project and journal_lost:
        raise BackupError("--journal-lost gibt es nur für eine vollständige Wiederherstellung. Ist die heutige Datenbank "
                          "aktuell, schreibt `rebuild-journal` das Journal neu")
    state: dict[str, Any] = {"live": live, "staging": staging, "old": old, "exists": exists, "files": [],
                             "writing": False,
                             "limit": -1 if confirm and not exists else None,  # None: nichts gesperrt
                             "safety": safety_backup and exists, "journalLost": journal_lost}
    _write_state(place, state)
    try:
        if confirm is not None and exists:
            await _lock(place, state)
        await _run(place, path, manifest, report, state, exists, confirm is not None, project, replace, keys,
                   journal_lost, other_key)
    except SealError as error:
        raise BackupError(str(error)) from None
    except asyncpg.PostgresError as error:
        # ohne Zeileninhalte aus der Datenbankmeldung
        raise BackupError(f"Datenbankfehler ({type(error).__name__}); der bisherige Stand gilt weiter") from None
    except OSError as error:
        raise BackupError(f"Dateifehler ({error.strerror}); der bisherige Stand gilt weiter") from None
    finally:
        await recover(place)
    return report


async def _run(place: Place, path: Path, manifest: dict[str, Any], report: Report, state: dict[str, Any], exists: bool,
               real: bool, project: UUID | None, replace: bool, revive: set[Key], journal_lost: bool,
               other_key: bool) -> None:
    live, staging = state["live"], state["staging"]
    await _load(place, path, manifest, staging)
    async with place.connect(staging) as connection:
        async with _maybe(place, live if exists else None) as current:
            if current is not None:
                if await applied_migrations(current) != known_migrations():
                    raise BackupError("Die heutige Datenbank ist nicht auf dem Schema dieser Programmversion; erst migrieren")
                await _check_key(current, real, project, other_key, report)
                if real and not journal_lost:
                    await _secure_live(current, place, project)
            marks = await _marks(current) if current is not None else None
            known = {r[0] for r in await connection.fetch("SELECT entry_id FROM immo.deletion_journal")}
            entries = await _journal_for(place, connection, current, manifest, journal_lost, report.warnings)
            if project and current is not None:  # auch im Trockenlauf
                there = {r[0] for r in await current.fetch("SELECT entry_id FROM immo.deletion_journal")}
                if any(e.entry_id not in there for e in entries):
                    raise BackupError(STALE)
            async with connection.transaction():
                if project:
                    if not await _present(connection, ("project", project, None)):
                        raise BackupError(f"project:{project} ist in diesem Backup nicht enthalten")
                    tenant = await connection.fetchval("SELECT tenant_id FROM immo.projects WHERE id = $1", project)
                    mine = {str(tenant), *(str(i) for ids in (await _counts(connection, project)).values() for i in ids)}
                    mine |= {str(r[0]) for t in ("hints", "analyses") for r in await connection.fetch(
                        f"SELECT id FROM immo.{t} WHERE {PROJECT[t]}", project)}
                    await connection.execute("DELETE FROM immo.projects WHERE id <> $1", project)
                await _replay(connection, entries, known, revive, report)
                await _settle(connection)
            if project:
                report.excluded = [name for name in report.excluded if name.partition(":")[2][:36] in mine]
                if not await _present(connection, ("project", project, None)):
                    key = f"project:{project}"
                    raise BackupError(f"{key} ist gelöscht; nur mit ausdrücklicher Rückholung (--revive {key})"
                                      if key in report.excluded else "Die Organisation des Projekts ist gelöscht; nur "
                                      "eine vollständige Wiederherstellung mit Rückholung hilft")
            if not report.conflicts:
                await _validate(connection, manifest, entries, known, revive, report)
            if current is not None:
                await _compare(connection, current, revive, report)
            elif not report.conflicts:
                await _name_returned(connection, entries, known, revive, report)
            result = await _counts(connection, project)
            report.counts = {name: len(ids) for name, ids in result.items()}
            if current is not None:
                before = await _counts(current, project)
                report.lost = {n: len(before[n] - result[n]) for n in result if before[n] - result[n]}
                if project and before["projects"] and not replace:
                    report.conflicts.append(f"project:{project}: ist vorhanden; ersetzen nur mit --replace")
        if report.conflicts:
            if real:
                raise BackupError("Wiederherstellung angehalten:\n  " + "\n  ".join(report.conflicts))
            return
        if not real:
            return
        if exists and state["safety"]:
            try:
                safety, _ = await create(place, reason="before-restore", check=False)
            except BackupError as error:
                raise BackupError(f"Der heutige Stand lässt sich nicht sichern: {error}. Ohne Sicherung fortfahren: "
                                  "`--no-safety-backup`") from None
            report.safety_backup = safety.name
        elif exists:
            report.warnings.append(f"Ohne Sicherungs-Backup; der bisherige Stand bleibt als Datenbank {state['old']}"
                                   if not project else "Ohne Sicherungs-Backup")
        files = {name.removeprefix("files/"): f["sha256"] for name, f in manifest["sections"].items()}
        wanted = {r["key"]: files[r["key"]] for r in await connection.fetch(FILES)}
        state["files"] = [k for k in wanted if not (place.storage_root / k).exists()]
        state["writing"] = True
        _write_state(place, state)
        await _write_files(place, path, manifest["id"], wanted)
        for tenant in await connection.fetch("SELECT tenant_id FROM immo.organizations"):
            await connection.execute("INSERT INTO immo.audit_log (tenant_id, actor_id, action, target_id) VALUES "
                                     "($1, $2, 'backup.restored', $3)", tenant[0], NOBODY, UUID(manifest["id"]))
        if exists:
            async with place.connect() as current:
                await alone(current, live)
                if await _marks(current) != marks:
                    raise BackupError("Der Bestand wurde während der Wiederherstellung geändert; bitte wiederholen")
        if project:
            await _switch_project(place, connection, project, replace)
    if not project:
        async with place.connect("postgres") as server, server.transaction():
            if exists:
                await server.execute(f"ALTER DATABASE {quoted(live)} RENAME TO {quoted(state['old'])}")
            await server.execute(f"ALTER DATABASE {quoted(staging)} RENAME TO {quoted(live)}")
    report.done = True


STALE = "Die heutige Datenbank ist älter als das Löschjournal; nur eine vollständige Wiederherstellung hilft"


async def _check_key(current: asyncpg.Connection, real: bool, project: UUID | None, other_key: bool,
                     report: Report) -> None:
    """Passt der Schlüsselbund nicht zum heutigen Bestand, ist meist nur eine ältere Kopie am Platz."""
    try:
        await current.fetch("SELECT sealed FROM immo.key_check")
    except SealError:
        problem = ("Der heutige Bestand gehört zu einem anderen Schlüsselbund. Zuerst dessen aktuelle Kopie "
                   "suchen; nur mit ihr bleibt er lesbar")
        if project:
            raise BackupError(problem + ". Ein einzelnes Projekt lässt sich so nicht wiederherstellen") from None
        if real and not other_key:
            raise BackupError(problem + ". Den heutigen Bestand samt Dateien aufgeben: --other-key") from None
        report.warnings.append(problem)


async def _secure_live(current: asyncpg.Connection, place: Place, project: UUID | None) -> None:
    try:
        matching = await secure(current, place.journal)
    except JournalError as error:
        raise BackupError(f"{error}. Journal wiederbeschaffen oder den Verlust mit --journal-lost hinnehmen") from None
    if project and not matching:
        raise BackupError(STALE)


async def _marks(connection: asyncpg.Connection) -> tuple[Any, ...]:
    """Ändert sich mit jeder Löschung, Bearbeitung und Neuanlage."""
    return tuple(await connection.fetchrow(
        "SELECT (SELECT max(id) FROM immo.deletion_journal), (SELECT max(id) FROM immo.audit_log), "
        "(SELECT count(*) FROM immo.revisions), (SELECT count(*) FROM immo.variant_revisions), "
        "(SELECT count(*) FROM immo.assets WHERE status = 'ready'), (SELECT count(*) FROM immo.projects)"))


def _readable(place: Place) -> bool:
    try:
        place.journal.read()
        return True
    except JournalError:
        return False


async def _switch_project(place: Place, source: asyncpg.Connection, project: UUID, replace: bool) -> None:
    async with place.connect() as target, target.transaction():
        await _copy_project(source, target, project, replace)
        await target.execute("INSERT INTO immo.audit_log (tenant_id, actor_id, action, target_id) SELECT tenant_id, $2, "
                             "'project.restored', id FROM immo.projects WHERE id = $1", project, NOBODY)
        await store_entries(target, [Entry.from_row(r) for r in await source.fetch(
            "SELECT * FROM immo.deletion_journal WHERE event = 'restored' AND secured_seq IS NULL ORDER BY id")])


@asynccontextmanager
async def _maybe(place: Place, database: str | None) -> AsyncIterator[asyncpg.Connection | None]:
    if database is None:
        yield None
        return
    async with place.connect(database) as connection:
        yield connection
