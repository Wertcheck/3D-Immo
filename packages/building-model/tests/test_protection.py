"""Gezielte Tests je Schutzregel."""

from typing import Any

import pytest

from immo_model import (
    AddElement, AddSource, CalibrateScale, ConfirmMeasurement, DeleteElement, DeleteSource, History,
    Meta, MoveNode, NodeRef, OperationRejected, Point, Proposal, ResolveConflict, SetAttribute, Source,
    accept_proposal, apply_operation, commit, find, from_json, model_hash, restore, to_canonical_json, undo,
    violations,
)
from support import AT, USER, distance, meta, node, opening, room, space, user_add, wall


def get(history: History, element_id: str) -> Any:
    found = find(history.head.snapshot, element_id)
    return None if found is None else found[1]


def propose(history: History, *ops: Any, scale: str = "calibrated") -> tuple[History, Proposal]:
    proposal = Proposal.model_validate(
        {"id": "p1", "base_revision": history.head.id, "author": "assistant", "operations": ops, "scale": scale})
    return accept_proposal(history, proposal, user_id="u1", base_revision=history.head.id)


def auto(history: History) -> dict[str, Any]:
    return {"author": "assistant", "base_revision": history.head.id, "at": AT}


def user(history: History, **extra: Any) -> dict[str, Any]:
    return {**USER, "base_revision": history.head.id, **extra}


def set_op(who: dict[str, Any], element_id: str, field: str, value: Any) -> SetAttribute:
    extra = {} if who["author"] == "user" else {"meta": Meta(**meta("ai_estimate"))}
    return SetAttribute(element_id=element_id, field=field, value=value, **who, **extra)


def test_user_values_are_stamped_and_pipeline_values_kept() -> None:
    history = room()
    assert get(history, "w1").thickness.provenance.method == "floorplan_extraction"
    history = commit(history, set_op(user(history), "w1", "thickness", 240))
    value = get(history, "w1").thickness
    assert (value.value, value.provenance.method, value.verification) == (240, "manual", "user_confirmed")


@pytest.mark.parametrize("protect", [True, False])
def test_automation_never_overwrites_existing_value_but_records_conflict(protect: bool) -> None:
    history = room()
    if protect:
        history = commit(history, set_op(user(history), "w1", "thickness", 240))
    before = get(history, "w1")
    history, done = propose(history, set_op(auto(history), "w1", "thickness", 300))
    assert done.status == "rejected"
    assert get(history, "w1") == before
    (conflict,) = history.head.snapshot.conflicts
    assert (conflict.kind, conflict.field) == ("value", "thickness")


def test_equal_value_creates_no_conflict() -> None:
    history = room()
    history, _ = propose(history, set_op(auto(history), "w1", "thickness", 200))
    assert history.head.snapshot.conflicts == ()


def test_resolve_conflict_take_keeps_provenance_and_confirms() -> None:
    history = room()
    history, _ = propose(history, set_op(auto(history), "w1", "thickness", 300))
    cid = history.head.snapshot.conflicts[0].id
    history = commit(history, ResolveConflict(conflict_id=cid, choice="take_proposed", **user(history)))
    value = get(history, "w1").thickness
    assert (value.value, value.provenance.method, value.verification) == (300, "ai_estimate", "user_confirmed")
    assert history.head.snapshot.conflicts[0].status == "resolved"


def test_resolve_conflict_is_user_only_and_stale_take_rejected() -> None:
    history = room()
    history, _ = propose(history, set_op(auto(history), "w1", "thickness", 300))
    cid = history.head.snapshot.conflicts[0].id
    with pytest.raises(OperationRejected, match="Nutzeraktion"):
        apply_operation(history.head.snapshot,
                        ResolveConflict(conflict_id=cid, choice="take_proposed", **auto(history)))
    history = commit(history, set_op(user(history), "w1", "thickness", 240))
    with pytest.raises(OperationRejected, match="veraltet"):
        commit(history, ResolveConflict(conflict_id=cid, choice="take_proposed", **user(history)))


@pytest.mark.parametrize("verification,method", [("user_confirmed", "ai_estimate"), ("measured", "ai_estimate"),
                                                 ("unverified", "manual"), ("unverified", "user_measurement")])
def test_automation_cannot_claim_verification_or_manual(verification: str, method: str) -> None:
    history = room()
    bad = node("n9", 9000, 9000).model_copy(update={"existence": Meta(**meta(method, verification))})
    with pytest.raises(OperationRejected, match="Verifikation|Schemaverletzung"):
        apply_operation(history.head.snapshot, AddElement(element=bad, level_id="L1", **auto(history)))


def test_automation_cannot_delete_protected_element() -> None:
    history = room()
    history = commit(history, set_op(user(history), "o1", "width", 1000))
    history, _ = propose(history, DeleteElement(element_id="o1", **auto(history)))
    assert get(history, "o1") is not None
    assert history.head.snapshot.conflicts[0].kind == "existence"


def test_automation_moving_node_under_manual_opening_is_conflict() -> None:
    history = room()
    history = commit(history, set_op(user(history), "o1", "offset", 600))
    history, _ = propose(history, MoveNode(node_id="n1", position=Point(x=-100, y=0),
                                           meta=Meta(**meta("ai_estimate")), **auto(history)))
    assert get(history, "n1").position.value == Point(x=0, y=0)
    assert history.head.snapshot.conflicts


@pytest.mark.parametrize("new_id,offset", [("o1", 500), ("o_other", 700)])
def test_automation_cannot_silently_recreate_deleted_element(new_id: str, offset: int) -> None:
    history = room()
    history = commit(history, DeleteElement(element_id="o1", **user(history)))
    assert history.head.snapshot.deletions[0].user_id == "u1"
    history, done = propose(history, AddElement(element=opening(new_id, "w1", offset, 900), level_id="L1",
                                                **auto(history)))
    assert done.status == "rejected" and get(history, new_id) is None
    cid = history.head.snapshot.conflicts[0].id
    history = commit(history, ResolveConflict(conflict_id=cid, choice="take_proposed", **user(history)))
    assert get(history, new_id).existence.verification == "user_confirmed"
    assert history.head.snapshot.deletions  # Löschvermerk bleibt


def test_pipeline_cannot_commit_directly_or_use_user_only_operations() -> None:
    history = room()
    with pytest.raises(OperationRejected, match="Vorschläge"):
        commit(history, set_op(auto(history), "w1", "thickness", 300))
    for op in (DeleteSource(source_id="x", **auto(history)),
               ConfirmMeasurement(measurement_id="m", **auto(history)),
               DeleteElement(element_id="o1", confirm_supersede=True, **auto(history))):
        with pytest.raises(OperationRejected, match="Nutzeraktion"):
            apply_operation(history.head.snapshot, op)


def test_stale_base_revision_rejected() -> None:
    history = room()
    op = set_op(user(history), "w1", "thickness", 240)
    history = commit(history, op)
    with pytest.raises(OperationRejected, match="Basisrevision"):
        commit(history, op)


def with_measure(history: History) -> History:
    return user_add(history, distance("m1", "n1", "n2", 4000))


def test_confirmed_measure_requires_explicit_confirmation() -> None:
    history = with_measure(room())
    assert get(history, "m1").value.verification == "measured"
    move = {"node_id": "n2", "position": Point(x=4500, y=0)}
    with pytest.raises(OperationRejected, match="Invariante"):
        commit(history, MoveNode(**move, **user(history)))
    history = commit(history, MoveNode(**move, **user(history, confirm_supersede=True)))
    assert get(history, "m1").status == "superseded"


def test_measurement_within_tolerance_and_confirm_only_sets_verification() -> None:
    history = room()
    history, done = propose(history, AddElement(element=distance("m1", "n1", "n2", 4008), level_id="L1",
                                                **auto(history)))
    assert done.status == "accepted"
    history = commit(history, ConfirmMeasurement(measurement_id="m1", **user(history)))
    value = get(history, "m1").value
    assert (value.verification, value.provenance.method) == ("user_confirmed", "floorplan_extraction")
    with pytest.raises(OperationRejected, match="Invariante"):
        commit(history, MoveNode(node_id="n2", position=Point(x=4100, y=0), **user(history)))


def test_deleting_measured_element_supersedes_measure_only_with_confirmation() -> None:
    history = with_measure(room(author="user"))
    for element_id in ("s1", "o1", "w1", "w2", "w4"):
        history = commit(history, DeleteElement(element_id=element_id, **user(history)))
    with pytest.raises(OperationRejected, match="Bestätig"):
        commit(history, DeleteElement(element_id="n1", **user(history)))
    history = commit(history, DeleteElement(element_id="n1", **user(history, confirm_supersede=True)))
    assert get(history, "m1").status == "superseded"
    assert violations(history.head.snapshot) == []


def test_calibrate_scales_planar_values_and_keeps_provenance() -> None:
    history = room(scale="uncalibrated")
    with pytest.raises(OperationRejected, match="CalibrateScale"):
        with_measure(history)
    history = commit(history, CalibrateScale(
        level_id="L1", measurement_id="m1", first=NodeRef(node_id="n1"), second=NodeRef(node_id="n2"),
        value=8000, **user(history)))
    assert get(history, "n3").position.value == Point(x=8000, y=6000)
    assert get(history, "n3").position.provenance.method == "floorplan_extraction"
    assert (get(history, "o1").offset.value, get(history, "o1").width.value) == (1000, 1800)
    assert get(history, "w1").thickness.value == 400 and get(history, "w1").height.value == 2500
    assert get(history, "L1").scale_status.value == "calibrated"
    assert get(history, "m1").value.provenance.method == "user_measurement"
    history = commit(history, CalibrateScale(
        level_id="L1", measurement_id="m2", first=NodeRef(node_id="n1"), second=NodeRef(node_id="n4"),
        value=3000, **user(history)))
    assert get(history, "m1").status == "superseded" and get(history, "m2").status == "active"


def test_uncalibrated_proposal_does_not_touch_existing_level() -> None:
    history = room()
    history, done = propose(history, AddElement(element=node("n9", 9000, 9000), level_id="L1", **auto(history)),
                            scale="uncalibrated")
    assert done.status == "rejected" and get(history, "n9") is None


def test_partial_and_stale_proposal() -> None:
    history = room()
    base = history.head.id
    ops = (AddElement(element=node("n9", 9000, 9000), level_id="L1", **auto(history)),
           AddElement(element=node("n1", 1, 1), level_id="L1", **auto(history)))
    proposal = Proposal(id="p1", base_revision=base, author="assistant", operations=ops, scale="calibrated")
    history = commit(history, set_op(user(history), "w1", "thickness", 240))
    history, done = accept_proposal(history, proposal, user_id="u1", base_revision=history.head.id)
    assert done.status == "partially_accepted"
    assert history.head.accepted_by == "u1" and history.head.operations[0].author == "assistant"
    _, again = accept_proposal(history, proposal, user_id="u1", base_revision=history.head.id)
    assert again.status == "stale"


def test_undo_and_restore_reset_values_provenance_and_deletions_but_not_source_deletion() -> None:
    history = room()
    history = commit(history, AddSource(source=Source(id="src1", kind="floorplan"), **user(history)))
    before = history.head
    history = commit(history, DeleteElement(element_id="o1", **user(history)))
    history = commit(history, DeleteSource(source_id="src1", **user(history)))
    history = restore(history, before.id, base_revision=history.head.id, user_id="u1", at=AT)
    assert history.head.snapshot.deletions == ()
    assert history.head.snapshot.sources[0].status == "deleted"
    assert history.head.snapshot.levels == before.snapshot.levels
    history = undo(history, base_revision=history.head.id, user_id="u1", at=AT)
    assert get(history, "o1") is None and history.head.snapshot.deletions


@pytest.mark.parametrize("element,reason", [
    (wall("x", "n1", "n1"), "Wand ohne Länge"),
    (wall("x", "n1", "ghost"), "Knoten nicht auflösbar"),
    (opening("x", "w1", 3500, 900), "über die Wandlänge"),
    (opening("x", "w1", 1000, 100), "überlappt o1"),
    (space("x", [("w1", "n1", "n2"), ("w2", "n2", "n3"), ("w3", "n3", "n4"), ("w4", "n4", "n1")]), "Raum überlappt"),
    (space("x", [("w1", "n2", "n1")]), "nicht geschlossen"),
])
def test_invariants_reject(element: Any, reason: str) -> None:
    history = room()
    with pytest.raises(OperationRejected, match=reason):
        user_add(history, element)


def test_round_trip_and_invalid_document() -> None:
    state = room().head.snapshot
    text = to_canonical_json(state)
    assert from_json(text) == state and model_hash(from_json(text)) == model_hash(state)
    assert '"schemaVersion":"1.0"' in text and '"startNode":"n1"' in text
    with pytest.raises(ValueError):
        from_json(text.replace('"startNode":"n1"', '"startNode":"ghost"'))
    with pytest.raises(ValueError):
        from_json(text.replace('"schemaVersion":"1.0"', '"schemaVersion":"0.1"'))
