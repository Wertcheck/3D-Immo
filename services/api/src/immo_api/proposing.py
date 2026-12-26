"""Übernahme einer Analyse als Vorschlag; läuft im Rechenprozess (worker.py)."""

from __future__ import annotations

from typing import Any

from immo_floorplan import Analysis, PlanRejected, to_operations
from immo_model.history import History, Proposal, Revision, accept_proposal, commit, unchecked_deletions
from immo_model.model import Source, replace
from immo_model.operations import AddElement, AddSource

from .modeling import ASSET_SOURCE, earlier, guarded, hints, now, revision_result
from .problems import Problem

#: Identität der Automation an jeder ihrer Operationen; kann keine Benutzer-ID (UUID) sein
SERVICE = "service:floorplan"


def _source_id(head: Revision, asset_id: str) -> tuple[str, bool]:
    """Kennung der Datei im Modell und ob sie schon angelegt ist. Eine gelöschte Quelle lebt nicht wieder auf."""
    known = {s.id: s.status for s in head.snapshot.sources}
    source_id, number = f"{ASSET_SOURCE}{asset_id}", 1
    while known.get(source_id) == "deleted":
        number += 1
        source_id = f"{ASSET_SOURCE}{asset_id}.{number}"
    return source_id, source_id in known


def _reason(text: str | None) -> str:
    # Schemafehler enthalten Eingabewerte
    return (text or "").partition("Schemaverletzung:")[0][:200] or "Passt nicht in das Gebäudemodell"


def accept(document: str, analysis_document: str, conflicts: list[str], user_id: str, analysis_id: str, asset_id: str,
           level_id: str, include: dict[str, bool]) -> dict[str, Any]:
    """Legt die Datei als Quelle und die Erkennung als neue Etage ohne Massstab an: eine oder zwei Revisionen.

    `conflicts` sind die letzten Stände aller Konflikte, damit schon Vorgelegtes nicht erneut gefragt wird.
    `include` wählt Öffnungen und Räume ab; für den Abgleich mit Gelöschtem zählen auch abgewählte.
    """
    head = Revision.model_validate_json(document)
    analysis = Analysis.model_validate_json(analysis_document)
    left_out = {kind for kind, name in (("opening", "openings"), ("space", "rooms")) if not include[name]}
    at, (source_id, known) = now(), _source_id(head, asset_id)

    def change() -> tuple[History, Proposal]:
        history = History(revisions=(earlier(head, conflicts), head))
        if not known:
            history = commit(history, AddSource(author="user", user_id=user_id, at=at, base_revision=head.id,
                                                source=Source(id=source_id, kind="floorplan")))
        base = history.head
        try:
            operations = to_operations(analysis, base.snapshot, level_id, source_id, at=at, base_revision=base.id)
        except PlanRejected as error:
            raise Problem(422, str(error)) from None
        if not operations:
            raise Problem(422, "Keine Wände erkannt, nichts zu übernehmen")
        proposal = Proposal(
            id=f"analysis:{analysis_id}", base_revision=base.id, author="pipeline", scale="uncalibrated",
            source_ids=(source_id,), operations=tuple(replace(o, user_id=SERVICE) for o in operations))
        selected = tuple(k for k, o in enumerate(operations)
                         if not (isinstance(o, AddElement) and o.element.type in left_out)) if left_out else None
        return accept_proposal(history, proposal, user_id=user_id, base_revision=base.id, selected=selected)

    history, done = guarded(change)
    if all(level.id != level_id for level in history.head.snapshot.levels):
        raise Problem(422, f"Etage lässt sich nicht anlegen: {_reason(done.outcomes[0].reason)}")
    rejected = []
    for outcome in done.outcomes:
        operation = done.operations[outcome.index]
        if outcome.result in ("rejected", "scale_blocked") and isinstance(operation, AddElement):
            rejected.append({"elementId": operation.element.id, "elementType": operation.element.type,
                             "reason": _reason(outcome.reason)})
    new = history.revisions[1:]
    results = [revision_result(revision, parent) for parent, revision in zip(new, new[1:])]
    results[-1]["hints"] = hints(history.head, level_id, unchecked_deletions(history, done))
    return {"revisions": results,
            "conflictIds": sorted({o.conflict_id for o in done.outcomes if o.conflict_id}), "rejected": rejected,
            "uncheckedDeletions": results[-1]["hints"]["items"]}
