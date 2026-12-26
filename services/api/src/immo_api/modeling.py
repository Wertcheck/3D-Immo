"""Berechnungen am Building Model; reine Funktionen mit JSON-Werten, laufen im Rechenprozess (worker.py)."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any, TypeVar

from immo_model.history import History, Revision, UncheckedDeletion, commit_checked, new_history, restore
from immo_model.model import Building, Conflict, Item, Level, Measurement, Meta, Provenance, attributes, replace
from immo_model.operations import AddElement, AddSource, CalibrateScale, Operation, OperationRejected, ResolveConflict
from pydantic import TypeAdapter, ValidationError

from .problems import Problem

T = TypeVar("T")
_operation: TypeAdapter[Operation] = TypeAdapter(Operation)

#: Setzt ausschliesslich der Server; Angaben des Clients werden verworfen (beide Schreibweisen).
SERVER_FIELDS = frozenset({"author", "userId", "user_id", "at", "baseRevision", "base_revision", "meta"})
#: Kennung von Quellen, die auf eine Datei verweisen; der Rest ist deren ID. Legt nur der Server an.
ASSET_SOURCE = "asset:"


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


def revision_result(revision: Revision, head: Revision | None) -> dict[str, Any]:
    """Revision als Dokument samt den Konfliktständen, die sich gegenüber der Vorgängerin geändert haben."""
    before = _states(head) if head else {}
    gone = _sources(head) - _sources(revision) if head else set()
    return {
        "id": revision.id, "parentId": revision.parent_id, "document": revision.model_dump_json(by_alias=True),
        "sourceGone": bool(gone),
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
    ).head), head)
