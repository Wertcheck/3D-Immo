"""Berechnungen am Building Model; reine Funktionen mit JSON-Werten, laufen im Rechenprozess (worker.py)."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any, TypeVar

from immo_model.history import History, Revision, UncheckedDeletion, commit, commit_checked, new_history, restore
from immo_model.invariants import violations
from immo_model.model import Building, Conflict, Item, Level, MaterialAssignment, Measurement, Meta, Provenance, attributes, replace
from immo_model.operations import (
    AddElement, AddSource, CalibrateScale, DeleteElement, DeleteLevel, DeleteSource, Operation, OperationRejected,
    ResolveConflict, SplitWall,
)
from immo_model.tolerances import MAX_PROPOSAL_OPERATIONS
from immo_model.splitting import second_id
from pydantic import TypeAdapter, ValidationError

from .problems import Problem

T = TypeVar("T")
_operation: TypeAdapter[Operation] = TypeAdapter(Operation)

#: Setzt ausschliesslich der Server; Angaben des Clients werden verworfen (beide Schreibweisen).
SERVER_FIELDS = frozenset({"author", "userId", "user_id", "at", "baseRevision", "base_revision", "meta"})
#: Kennung von Quellen, die auf eine Datei verweisen; der Rest ist deren ID. Legt nur der Server an.
ASSET_SOURCE = "asset:"
#: Teile, die durch Teilen in einer Anfrage entstehen dürfen
MAX_COPIES = 2_000


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def plain_errors(error: ValidationError) -> list[dict[str, Any]]:
    """Ohne Eingabewerte."""
    return [{"loc": [str(p) for p in e["loc"]], "msg": e["msg"]} for e in error.errors()[:20]]


def guarded(change: Callable[[], T]) -> T:
    try:
        return change()
    except ValidationError as error:
        raise Problem(422, "Ungültige Operation", errors=plain_errors(error)) from None
    except OperationRejected as error:
        raise Problem(422, f"Operation abgewiesen: {error.reason[:500]}",
                      violations=[str(v)[:300] for v in error.violations[:20]]) from None
    except (UnicodeError, RecursionError, ValueError):
        raise Problem(422, "Ungültige Operation") from None


def _states(revision: Revision) -> dict[str, Conflict]:
    """Konfliktstände einer Revision; wie in immo_model gilt der Stand vor dem ausgelagerten."""
    return {c.id: c for c in (*revision.conflicts, *revision.snapshot.conflicts)}


def _sources(revision: Revision) -> set[str]:
    return {s.id for s in revision.snapshot.sources if s.status == "active"}


def _parts(revision: Revision) -> dict[tuple[str, str], str | None]:
    """Teile, deren Löschung im Löschjournal steht: (Art, ID) -> Etage eines Bauteils. Eine Quelle darf heissen wie ein
    Bauteil."""
    building = revision.snapshot
    return ({("element", i.id): level.id for level in building.levels for i in level.items()}
            | {("level", level.id): None for level in building.levels}
            | {("source", i): None for i in _sources(revision)})


def _journal(revision: Revision, head: Revision, target: Revision | None) -> dict[str, Any]:
    """Alles, was gegenüber der Vorgängerin verschwindet oder dazukommt; was davon als gelöscht gilt, entscheidet
    `deletion.note_revision`.

    Verschwunden ist auch, was erst in derselben Anfrage entstand, und jedes Bauteil einer gelöschten Etage. Eine
    geteilte Wand lebt in ihren Stücken weiter; `splits` hält fest, woraus die Teile entstanden.
    """
    before, after = _parts(head), _parts(revision)
    known = {d.id for d in head.snapshot.deletions}
    marks = {("level" if d.element_type == "level" else "element", d.element_id) for d in revision.snapshot.deletions
             if d.id not in known}
    splits, pieces, parted = _splits(revision, head,
        {i for kind, i in {*after, *marks} - before.keys() if kind == "element"})
    gone = {k for k in (*before, *marks, *pieces) if k not in after and k not in parted}
    appeared = after.keys() - before.keys()
    return {"splits": splits, "vanished": sorted(gone), "appeared": sorted(appeared),
            "created": sorted(appeared & (_created(revision) | pieces)),
            "present": sorted(after) if target is not None or gone else None}


def _created(revision: Revision) -> set[tuple[str, str]]:
    """Was eine Person neu angelegt hat; ein Vorschlag oder eine Quelle zu einer Datei darf dagegen wiederkommen."""
    out: set[tuple[str, str]] = set()
    for o in revision.operations:
        if isinstance(o, AddSource) and not o.source.id.startswith(ASSET_SOURCE):
            out.add(("source", o.source.id))
        elif isinstance(o, SplitWall):
            out.add(("element", o.node_id))
        elif isinstance(o, CalibrateScale):
            out.add(("element", o.measurement_id))
        elif isinstance(o, AddElement) and o.author == "user":
            level = isinstance(o.element, Level)
            out |= {("level" if level else "element", o.element.id)}
            out |= {("element", i.id) for i in o.element.items()} if isinstance(o.element, Level) else set()
    return out


def _splits(revision: Revision, head: Revision, new: set[str],
            ) -> tuple[list[str], set[tuple[str, str]], set[tuple[str, str]]]:
    """Herkunft beim Teilen: `Stück/Wand/anderes Stück`, für die Kopie eines Materials `Kopie/Material/Wand/Stück`;
    dazu alle entstandenen Teile und die geteilten Wände.

    `new`: Bauteil-IDs, die es vorher nicht gab. Kopien, die in derselben Anfrage wieder verschwanden, sind nur aus dem Ablauf zu
    erschliessen.
    """
    out: list[str] = []
    made: set[tuple[str, str]] = set()
    parted: set[tuple[str, str]] = set()
    on_wall: dict[str, list[str]] = {}
    for m in (m for level in head.snapshot.levels for m in level.materials):
        on_wall.setdefault(m.wall_id or "", []).append(m.id)
    left = {i.id for level in revision.snapshot.levels for i in level.items()}
    halves = {o.wall_id: o.new_wall_ids for o in revision.operations if isinstance(o, SplitWall)}

    def whole(wall: str) -> bool:
        return wall in left or wall in halves and all(whole(half) for half in halves[wall])

    resolved = any(isinstance(o, ResolveConflict) for o in revision.operations)
    for o in revision.operations:
        if isinstance(o, AddElement) and isinstance(o.element, MaterialAssignment):
            on_wall.setdefault(o.element.wall_id or "", []).append(o.element.id)
        elif isinstance(o, SplitWall):
            one, two = o.new_wall_ids
            parted.add(("element", o.wall_id))
            materials = on_wall.get(o.wall_id, [])
            certain = whole(two) and not resolved
            copies = {i: copy for i in materials if (copy := second_id(two, i)) in new or not certain}
            out += [f"{one}/{o.wall_id}/{two}", f"{two}/{o.wall_id}/{one}"]
            out += [f"{copy}/{i}/{o.wall_id}/{two}" for i, copy in copies.items()]
            made |= {("element", i) for i in (one, two, *copies.values())}
            if len(made) > MAX_COPIES:  # nicht sicher bestimmbare Kopien verdoppeln sich je Teilung
                raise Problem(422, "Zu viele Teilungen in einer Anfrage; bitte aufteilen")
            on_wall[one], on_wall[two] = materials, [*materials, *copies.values()]  # berührt sein Raum nur das zweite, zieht es dorthin
    return out, made, parted


def revision_result(revision: Revision, head: Revision | None, *, target: Revision | None = None) -> dict[str, Any]:
    """Revision als Dokument samt den Konfliktständen, die sich gegenüber der Vorgängerin geändert haben."""
    before = _states(head) if head else {}
    gone = _sources(head) - _sources(revision) if head else set()
    return {
        "id": revision.id, "parentId": revision.parent_id, "document": revision.model_dump_json(by_alias=True),
        "sourceGone": bool(gone), "journal": _journal(revision, head, target) if head else None,
        "conflicts": [{"id": c.id, "status": c.status, "resolution": c.resolution,
                       "document": c.model_dump_json(by_alias=True)}
                      for c in _states(revision).values() if before.get(c.id) != c],
    }


def earlier(head: Revision, conflicts: Sequence[str], operations: Sequence[Operation] = ()) -> Revision:
    """Ersatz für einen Verlaufsabschnitt: trägt nur dessen letzte Konfliktstände und Entscheidungen."""
    return Revision(id="earlier", parent_id=None, operations=tuple(operations),
                    snapshot=Building(id=head.snapshot.id, name=head.snapshot.name),
                    conflicts=tuple(Conflict.model_validate_json(c) for c in conflicts))


def create(building_id: str, name: str) -> dict[str, Any]:
    return revision_result(new_history(building_id, name).head, None)


def apply(document: str, operations: list[dict[str, Any]], user_id: str,
          conflicts: list[str], taken: list[str]) -> dict[str, Any]:
    """`conflicts`: Stände der angesprochenen Konflikte, beim Kalibrieren, Löschen einer Etage und Teilen einer Wand aller; `taken`: davon früher schon angenommene."""
    head = Revision.model_validate_json(document)
    common = {"author": "user", "userId": user_id, "at": now(), "baseRevision": head.id}

    parsed: list[Operation] = []

    def change() -> tuple[History, tuple[UncheckedDeletion, ...]]:
        for raw in operations:
            data = {k: v for k, v in raw.items() if k not in SERVER_FIELDS} | common
            operation = _operation.validate_json(json.dumps(data))
            if isinstance(operation, AddSource) and operation.source.id.startswith(ASSET_SOURCE):
                raise Problem(422, "Diese Quelle entsteht nur mit der Übernahme einer Datei")
            if isinstance(operation, AddElement):
                operation = replace(operation, element=_stamp(operation.element, common["at"]))
            parsed.append(operation)
        decided = [ResolveConflict.model_validate({**common, "conflictId": c, "choice": "take_proposed"})
                   for c in taken]
        return commit_checked(History(revisions=(earlier(head, conflicts, decided), head)), *parsed)

    history, missed = guarded(change)
    calibrated = next((o.level_id for o in parsed if isinstance(o, CalibrateScale)), None)
    found = hints(history.head, calibrated, missed) if calibrated else None
    return revision_result(history.head, head) | {
        "hints": found, "uncheckedDeletions": found["items"] if found else []}


def hints(revision: Revision, level_id: str, missed: Sequence[UncheckedDeletion]) -> dict[str, Any]:
    """Alle Hinweise dieser Etage zu ihrem jetzigen Massstabsstand."""
    stamp = next(x.scale_stamp for x in revision.snapshot.levels if x.id == level_id)
    return {"levelId": level_id, "scaleStamp": stamp, "items": [d.model_dump(mode="json", by_alias=True) for d in missed]}


def _stamp(element: Item | Level, at: str) -> Item | Level:
    """Ersetzt jede vom Client gelieferte Herkunft im Element, bevor die Operation gespeichert wird."""
    measured = isinstance(element, Measurement)
    meta = Meta(
        provenance=Provenance(method="user_measurement" if measured else "manual", created_at=at),
        confidence=1.0, verification="measured" if measured else "user_confirmed")
    changes: dict[str, Any] = {"existence": meta}
    for name, current in attributes(element):
        changes[name] = type(current)(value=current.value, **dict(meta))
    return replace(element, **changes)


def delete_again(document: str, conflicts: list[str], entries: list[tuple[str, str, str, str]],
                 ) -> tuple[list[dict[str, Any]], dict[tuple[str, str], str]]:
    """Wendet Löschungen aus dem Löschjournal auf einen älteren Stand an (Wiederherstellung).

    `entries`: (Art, ID, Person, Zeit) in ihrer Reihenfolge. Liefert höchstens wenige neue Revisionen mit
    Löschvermerken und je nicht anwendbarer Löschung den Grund; die Aufrufer brechen dann ab.
    """
    head = Revision.model_validate_json(document)
    history = History(revisions=(earlier(head, conflicts), head))
    results: list[dict[str, Any]] = []
    waiting = list(entries)
    while waiting:
        taken: list[Operation] = []
        left: list[tuple[str, str, str, str]] = []
        reasons: dict[tuple[str, str], str] = {}
        trial, progress = history, True
        while waiting and progress and len(taken) < MAX_PROPOSAL_OPERATIONS:
            progress, left = False, []  # Bezüge können eine andere Reihenfolge verlangen als damals
            for position, (kind, part, user_id, at) in enumerate(waiting):
                if len(taken) == MAX_PROPOSAL_OPERATIONS:
                    left += waiting[position:]
                    break
                common: dict[str, Any] = {"author": "user", "user_id": user_id, "at": at, "confirm_supersede": True,
                                          "base_revision": trial.head.id}
                operation: Operation = (
                    DeleteLevel(level_id=part, **common) if kind == "level"
                    else DeleteSource(source_id=part, **common) if kind == "source"
                    else DeleteElement(element_id=part, **common))
                try:
                    trial = commit(trial, operation)
                except OperationRejected as error:
                    if (kind, part) in _parts(trial.head):  # sonst schon mit etwas anderem verschwunden
                        # hinter "Schemaverletzung:" stünden Werte aus dem Modell
                        reasons[kind, part] = error.reason.partition(":")[0][:300]
                        left.append((kind, part, user_id, at))
                    continue
                taken.append(operation)
                progress = True
            waiting = left
        if not taken:
            return results, {(kind, part): reasons[kind, part] for kind, part, _, _ in waiting}
        # alles zusammen als eine Revision
        done = commit(history, *(replace(o, base_revision=history.head.id) for o in taken))
        results.append(revision_result(done.head, history.head))
        history = done
    return results, {}


def parts_of(document: str) -> dict[tuple[str, str], str | None]:
    """`_parts` eines gespeicherten Stands; prüft dabei das Schema."""
    return _parts(Revision.model_validate_json(document))


def nodes_of(document: str, walls: set[str]) -> set[str]:
    """Knoten, an denen diese Wände hängen."""
    return {i for level in Revision.model_validate_json(document).snapshot.levels for w in level.walls if w.id in walls
            for i in (w.start_node, w.end_node)}


def findings(document: str) -> int:
    """Verletzte Invarianten eines gespeicherten Stands."""
    return len(violations(Revision.model_validate_json(document).snapshot))


def restore_revision(head_document: str, target_document: str, then: list[str], latest: list[str],
                     user_id: str, at: str | None = None) -> dict[str, Any]:
    """Wiederherstellen ohne den ganzen Verlauf.

    `then`/`latest`: Stand zur Zeit der Zielrevision und heute, für jeden Konflikt, der sich seither geändert
    hat. Alle anderen sind nach `immo_model.restore` unverändert und werden nicht gebraucht.
    """
    head, target = Revision.model_validate_json(head_document), Revision.model_validate_json(target_document)
    revisions = [earlier(head, then), target]
    if target.id != head.id:
        revisions += [earlier(head, latest), head]
    return revision_result(guarded(lambda: restore(
        History(revisions=tuple(revisions)), target.id, base_revision=head.id, user_id=user_id, at=at or now(),
    ).head), head, target=target)
