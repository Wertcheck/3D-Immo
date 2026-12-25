"""Revisionen, Vorschläge, Undo/Wiederherstellen."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import Field, ValidationError, model_validator

from .identity import Context, Run, freeze, merge, observe, same_place
from .invariants import Index
from .model import (
    Building, Conflict, Deletion, Frozen, Id, Level, Node, NonNegMm, ScaleStatus, Text, Timestamp, Wall,
    conflict_weight, element_ids, points_of, replace,
)
from .operations import AddElement, Operation, OperationRejected, ResolveConflict, apply_operation, find
from .serialization import digest
from .tolerances import (
    MAX_ACCEPT_PASSES, MAX_CONFLICT_POINTS, MAX_CONFLICTS, MAX_PROPOSAL_OPERATIONS, MAX_PROPOSAL_POINTS, MAX_SOURCES,
)


class RestoreRevision(Frozen):
    op: Literal["RestoreRevision"] = "RestoreRevision"
    author: Literal["user"] = "user"
    base_revision: Text
    target_revision: Text
    user_id: Id
    at: Timestamp


class Revision(Frozen):
    id: str
    parent_id: str | None
    operations: tuple[Operation | RestoreRevision, ...]
    accepted_by: Id | None = None
    proposal_id: Id | None = None
    snapshot: Building
    conflicts: tuple[Conflict, ...] = ()
    """Konflikte dieser Revision, die im Stand keinen Platz mehr hatten."""


class History(Frozen):
    revisions: tuple[Revision, ...]

    @property
    def head(self) -> Revision:
        return self.revisions[-1]

    def get(self, revision_id: str) -> Revision:
        for revision in self.revisions:
            if revision.id == revision_id:
                return revision
        raise OperationRejected("Revision unbekannt")


class Outcome(Frozen):
    """Was aus einer Operation eines Vorschlags wurde. Nichts wird still verworfen."""

    index: NonNegMm
    result: Literal["applied", "conflict", "known_conflict", "unchanged", "rejected", "scale_blocked", "not_selected"]
    conflict_id: Id | None = None
    reason: str | None = None


class Proposal(Frozen):
    id: Id
    base_revision: Text
    author: Literal["pipeline", "assistant"]
    operations: Annotated[tuple[Operation, ...], Field(max_length=MAX_PROPOSAL_OPERATIONS)]
    source_ids: Annotated[tuple[Id, ...], Field(max_length=MAX_SOURCES)] = ()
    scale: ScaleStatus
    status: Literal["open", "accepted", "partially_accepted", "rejected", "stale"] = "open"
    outcomes: tuple[Outcome, ...] = ()

    @model_validator(mode="after")
    def _authors(self) -> Proposal:
        if any(o.author != self.author for o in self.operations):
            raise ValueError("Operationen müssen den Autor des Vorschlags tragen")
        if sum(points_of(getattr(o, "element", None)) + points_of(getattr(o, "value", None))
               for o in self.operations) > MAX_PROPOSAL_POINTS:
            raise ValueError("Vorschlag hat zu viele Punkte")
        return self


def _revision(parent: Revision | None, snapshot: Building, operations: tuple[Operation | RestoreRevision, ...],
              accepted_by: str | None = None, proposal_id: str | None = None,
              conflicts: tuple[Conflict, ...] = ()) -> Revision:
    parent_id = parent.id if parent else None
    content = {
        "parent": parent_id,
        "operations": [o.model_dump(mode="json", by_alias=True) for o in operations],
        "acceptedBy": accepted_by,
        "proposalId": proposal_id,
        "snapshot": snapshot.model_dump(mode="json", by_alias=True),
        "conflicts": [c.model_dump(mode="json", by_alias=True) for c in conflicts],
    }
    return Revision(id=f"rev_{digest(content)}", parent_id=parent_id, operations=operations,
                    accepted_by=accepted_by, proposal_id=proposal_id, snapshot=snapshot, conflicts=conflicts)


def new_history(building_id: str, name: str) -> History:
    return History(revisions=(_revision(None, Building(id=building_id, name=name), ()),))


def _append(history: History, revision: Revision) -> History:
    return History(revisions=(*history.revisions, revision))


def all_conflicts(history: History) -> dict[str, Conflict]:
    """Letzter Stand jedes je festgehaltenen Konflikts, auch ausserhalb des aktuellen Building Models."""
    out: dict[str, Conflict] = {}
    for revision in history.revisions:
        for conflict in (*revision.conflicts, *revision.snapshot.conflicts):
            out[conflict.id] = conflict
    return out


def list_conflicts(history: History, *, status: Literal["open", "resolved"] | None = None,
                   deletion_id: str | None = None, after: str = "", limit: int = 50) -> tuple[Conflict, ...]:
    """Seitenweise nach ID; `after` ist die letzte ID der vorigen Seite."""
    found = sorted((c for c in all_conflicts(history).values()
                    if c.id > after and (status is None or c.status == status)
                    and (deletion_id is None or c.deletion_id == deletion_id)), key=lambda c: c.id)
    return tuple(found[:limit])


def conflict_summary(history: History) -> dict[tuple[str, str, str], int]:
    """Anzahl je (Status, Sicherheit, Ursache)."""
    return dict(sorted(Counter(
        (c.status, c.certainty or "-", c.reasons[0] if c.reasons else c.kind)
        for c in all_conflicts(history).values()).items()))


def _bring_in(state: Building, conflict: Conflict) -> tuple[Building, list[Conflict]]:
    """Holt einen ausgelagerten Konflikt in den Stand und lagert dafür andere aus, gelöste zuerst."""
    kept = sorted(state.conflicts, key=lambda c: (c.status != "resolved", c.id))
    out: list[Conflict] = []
    weight = sum(map(conflict_weight, kept)) + conflict_weight(conflict)
    while kept and (len(kept) >= MAX_CONFLICTS or weight > MAX_CONFLICT_POINTS):
        out.append(kept.pop(0))
        weight -= conflict_weight(out[-1])
    return replace(state, conflicts=(*kept, conflict)), out


def commit(history: History, *operations: Operation) -> History:
    """Nutzeroperationen atomar als eine neue Revision. Automatik nur über Vorschläge."""
    if not operations or len(operations) > MAX_PROPOSAL_OPERATIONS:
        raise OperationRejected("Keine oder zu viele Operationen")
    state = history.head.snapshot
    moved: list[Conflict] = []
    for op in operations:
        if op.author != "user":
            raise OperationRejected("pipeline/assistant schreiben nur Vorschläge")
        if op.base_revision != history.head.id:
            raise OperationRejected("Veraltete Basisrevision")
        if isinstance(op, ResolveConflict) and all(c.id != op.conflict_id for c in state.conflicts):
            conflict = all_conflicts(history).get(op.conflict_id)
            if conflict is not None and conflict.status == "open":
                state, out = _bring_in(state, conflict)
                moved += out
        again = isinstance(op, ResolveConflict) and any(
            isinstance(o, ResolveConflict) and o.conflict_id == op.conflict_id and o.choice == "take_proposed"
            for r in history.revisions for o in r.operations)
        state = apply_operation(state, op, Run(accepted_before=again))
    kept = {c.id for c in state.conflicts}
    return _append(history, _revision(history.head, state, operations,
                                      conflicts=tuple(c for c in moved if c.id not in kept)))


def _context(proposal: Proposal, positions: Iterable[int]) -> Context:
    out: Context = {}
    for k in positions:
        op = proposal.operations[k]
        if isinstance(op, AddElement) and op.level_id is not None and not isinstance(op.element, Level):
            out.setdefault(op.level_id, []).append(op.element)
    return out


@dataclass(frozen=True)
class _Applied:
    state: Building
    operations: list[Operation]
    outcomes: list[Outcome]
    overflow: list[Conflict]
    compared: int


def _apply(history: History, proposal: Proposal, selected: tuple[int, ...] | None,
           contexts: list[Context], compared: int = 0) -> _Applied:
    state = history.head.snapshot
    stamps = {level.id: level.scale_stamp for level in history.get(proposal.base_revision).snapshot.levels}
    # Massstab: bestehende Etagen nur, wenn beide Seiten kalibriert sind
    blocked = {
        level.id for level in state.levels
        if proposal.scale != "calibrated" or level.scale_status.value != "calibrated"
        # seit der Basisrevision neu kalibriert (oder dort noch nicht vorhanden)
        or stamps.get(level.id) != level.scale_stamp
    }
    # eine neue Etage aus der Zeit vor einer Kalibrierung trägt deren Massstab nicht
    before_calibration = proposal.scale == "calibrated" and any(
        level.id in stamps and stamps[level.id] != level.scale_stamp for level in state.levels)
    existing = {item.id: level.id for level in state.levels for item in level.items()}
    applied: list[Operation] = []
    outcomes: list[Outcome] = []
    overflow: list[Conflict] = []
    run = Run(base=state, contexts=contexts, overflow=overflow, compared=compared)
    for conflict in all_conflicts(history).values():
        run.remember(conflict)
    for position, op in enumerate(proposal.operations):
        if selected is not None and position not in selected:
            outcomes.append(Outcome(index=position, result="not_selected"))
            continue
        target = getattr(op, "level_id", None)
        element_id = getattr(op, "element_id", None) or getattr(op, "node_id", None)
        if (target in blocked or existing.get(element_id or "") in blocked or element_id in blocked
                or (isinstance(op, AddElement) and isinstance(op.element, Level)
                    and (op.element.scale_status.value != proposal.scale or before_calibration))):
            outcomes.append(Outcome(index=position, result="scale_blocked"))
            continue
        op = replace(op, base_revision=history.head.id)
        try:
            result = apply_operation(state, op, run)
        except OperationRejected as error:
            outcomes.append(Outcome(index=position, result="rejected", reason=str(error)[:500]))
            continue
        if run.raised or run.repeated:
            outcomes.append(Outcome(index=position, result="conflict" if run.raised else "known_conflict",
                                    conflict_id=run.raised or run.repeated))
        elif result == state:
            outcomes.append(Outcome(index=position, result="unchanged"))
        else:
            applied.append(op)
            outcomes.append(Outcome(index=position, result="applied"))
        state = result
    return _Applied(state, applied, outcomes, overflow, run.compared)


def accept_proposal(
    history: History, proposal: Proposal, *, user_id: str, base_revision: str,
    selected: tuple[int, ...] | None = None,
) -> tuple[History, Proposal]:
    """Nutzeraktion. Jede Operation wird einzeln gegen den aktuellen Stand geprüft.

    Operationen, die abgewiesen werden oder nur einen Konflikt erzeugen, gelten als
    nicht übernommen; die Konflikte werden in der neuen Revision festgehalten.
    """
    if proposal.status != "open":
        raise OperationRejected("Vorschlag ist nicht offen")
    if base_revision != history.head.id:
        raise OperationRejected("Veraltete Basisrevision")
    outdated = proposal.base_revision != history.head.id
    everything = _context(proposal, range(len(proposal.operations)))
    done = _apply(history, proposal, selected, [everything])
    # Knoten und Wände bestimmen die Umgebung. Was davon nicht übernommen wird, darf sperren, aber nie freigeben:
    # deshalb zählt zusätzlich der Vergleich ohne sie, bis sich daran nichts mehr ändert.
    frame = {k for k, op in enumerate(proposal.operations)
             if isinstance(op, AddElement) and isinstance(op.element, (Node, Wall))}
    seen = set(range(len(proposal.operations)))
    for _ in range(MAX_ACCEPT_PASSES):
        taken = {o.index for o in done.outcomes if o.result in ("applied", "unchanged")}
        if not (frame & seen) - taken:
            break
        seen &= taken | (seen - frame)
        done = _apply(history, proposal, selected, [everything, _context(proposal, sorted(seen))], done.compared)
    else:
        raise OperationRejected("Vorschlag ist nicht eindeutig prüfbar; bitte aufteilen")
    state, applied, outcomes, overflow = done.state, done.operations, done.outcomes, done.overflow

    total = len(proposal.operations)
    status: Literal["accepted", "partially_accepted", "rejected", "stale"]
    if total and len(applied) == total:
        status = "accepted"
    elif applied:
        status = "partially_accepted"
    else:
        status = "stale" if outdated else "rejected"
    if overflow or state != history.head.snapshot:
        history = _append(history, _revision(
            history.head, state, tuple(applied), user_id, proposal.id, tuple(overflow)))
    return history, replace(proposal, status=status, outcomes=tuple(outcomes))


def _is_back(target: Building, d: Deletion) -> bool:
    """Enthält der Zielstand das gelöschte Element selbst, nicht nur dieselbe ID an anderer Stelle?"""
    found = find(target, d.element_id)
    if found is None or isinstance(found[1], Level):
        return False
    seen = observe(found[0], Index(found[0]), found[1])
    same_scale = [x for x in d.sightings if (x.element_type, x.level_id, x.scale_stamp)
                  == (seen.element_type, seen.level_id, seen.scale_stamp)]
    # ohne gemeinsamen Massstab ist die Lage nicht vergleichbar: dann genügt die ID, die der Nutzer wiederherstellt
    return not same_scale or not seen.geometry or any(
        same_place(d.element_type, x.geometry, seen.geometry) for x in same_scale)


def restore(history: History, target_revision: str, *, base_revision: str, user_id: str, at: str) -> History:
    """Neue Revision mit dem Stand der Zielrevision (inkl. Herkunft und Löschvermerken).

    Quellen werden nicht zurückgesetzt: eine gelöschte Quelle bleibt gelöscht.
    Ein Löschvermerk entfällt nur, wenn die Zielrevision das Element selbst enthält;
    nur dann hat der Nutzer es ausdrücklich wiederhergestellt.
    """
    if base_revision != history.head.id:
        raise OperationRejected("Veraltete Basisrevision")
    op = RestoreRevision(base_revision=base_revision, target_revision=target_revision, user_id=user_id, at=at)
    head, target = history.head.snapshot, history.get(target_revision).snapshot
    # einmal vergebene IDs bleiben gesperrt, auch wenn die Zielrevision sie nicht kennt
    retired = (*head.retired_ids, *(element_ids(head) - element_ids(target)))
    # dieselbe Löschung bleibt ein Vermerk und behält alle Sichtungen aus beiden Ständen
    deletions = {d.id: d for d in target.deletions}
    for d in head.deletions:
        if d.id in deletions:
            deletions[d.id] = merge(deletions[d.id], freeze(head, d))
        elif not _is_back(target, d):
            deletions[d.id] = freeze(head, d)
    try:
        state = replace(target, sources=head.sources, retired_ids=retired, deletions=tuple(deletions.values()))
    except ValidationError as error:
        raise OperationRejected(f"Schemaverletzung: {error}") from error
    # Auch Entscheidungen über ausgelagerte oder spätere Konflikte gelten wie im Zielstand
    position = next(k for k, r in enumerate(history.revisions) if r.id == target_revision)
    then = all_conflicts(History(revisions=history.revisions[:position + 1]))
    kept = {c.id for c in state.conflicts}
    changed = []
    for c in all_conflicts(history).values():
        wanted = then.get(c.id) or replace(c, status="open", resolution=None)
        if c.id not in kept and wanted != c:
            changed.append(wanted)
    return _append(history, _revision(history.head, state, (op,), conflicts=tuple(changed)))


def undo(history: History, *, base_revision: str, user_id: str, at: str) -> History:
    """Stellt den Stand vor der letzten Revision her. Erneutes undo hebt das wieder auf."""
    parent = history.head.parent_id
    if parent is None:
        raise OperationRejected("Nichts rückgängig zu machen")
    return restore(history, parent, base_revision=base_revision, user_id=user_id, at=at)
