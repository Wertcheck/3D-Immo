"""Löschsperre: unabhängig davon, welchem Geschoss die Automatik ein Element zuordnet."""

import json
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from immo_model import (
    AddElement, AddSource, CalibrateScale, DeleteElement, DeleteSource, FixedElement, History, Meta, MoveNode, NodeRef,
    OperationRejected, Placement, Point, Proposal, ResolveConflict, Slab, Source, Sourced, accept_proposal, commit, from_json, replace, restore,
    to_canonical_json, undo,
)
from immo_model.model import FixedKind, Mm, Outline, PosMm, SlabKind
from immo_model.tolerances import MAX_DELETION_POINTS
from support import AT, distance, meta, node, opening, room, space, stem, user_add, wall
from test_protection import auto, get, propose, set_op, user
from test_regressions import raised


def sourced(element: Any, source: str | None) -> Any:
    existence = element.existence
    provenance = existence.provenance.model_copy(update={"source_id": source})
    return element.model_copy(update={"existence": existence.model_copy(update={"provenance": provenance})})


def deleted(source: str | None = None) -> History:
    """Raum, dessen Öffnung o1 (Wand w1, x 500-1400) der Nutzer gelöscht hat."""
    history = room()
    for i in ("plan", "photo"):
        history = commit(history, AddSource(source=Source(id=i, kind="floorplan"), **user(history)))
    if source:
        history, done = propose(history, AddElement(
            element=sourced(opening("src_o", "w1", 2000, 900), source), level_id="L1", **auto(history)))
        assert done.status == "accepted"
        return commit(history, DeleteElement(element_id="src_o", **user(history)))
    return commit(history, DeleteElement(element_id="o1", **user(history)))


def floor(history: History, level_id: str, dx: int = 0, tag: str = "", source: str | None = "photo",
          offset: int = 500) -> list[Any]:
    """Dieselbe Wand mit Öffnung, neu erkannt mit neuen IDs auf einem beliebigen Geschoss."""
    parts = [node(f"a{tag}", dx, 0), node(f"b{tag}", dx + 4000, 0), wall(f"v{tag}", f"a{tag}", f"b{tag}"),
             opening(f"new{tag}", f"v{tag}", offset, 900)]
    return [AddElement(element=sourced(p, source), level_id=level_id, **auto(history)) for p in parts]


def openings(history: History) -> list[str]:
    return [o.id for lv in history.head.snapshot.levels for o in lv.openings]


def locks(history: History) -> list[tuple[str, str | None]]:
    return [(c.element_id, stem(c)) for c in history.head.snapshot.conflicts if c.status == "open"]


def test_same_level() -> None:
    history = deleted()
    history, done = propose(history, AddElement(
        element=sourced(opening("new", "w1", 600, 900), "photo"), level_id="L1", **auto(history)))
    assert done.status == "rejected" and openings(history) == []
    assert locks(history) == [("new", "del:o1")]


@pytest.mark.parametrize("index,elevation", [(1, 2500), (7, 20_000), (-1, -3000)])
def test_new_level_that_is_not_recognised_as_parallel(index: int, elevation: int) -> None:
    history = deleted()
    history, _ = propose(history, AddElement(element=raised("L9", index, elevation), **auto(history)),
                         *floor(history, "L9"))
    assert get(history, "L9") is not None and get(history, "v") is not None
    assert openings(history) == [] and locks(history) == [("new", "del:o1")]


def test_existing_other_level() -> None:
    history = user_add(deleted(), raised("L2", 1, 2500), None)
    history, _ = propose(history, *floor(history, "L2"))
    assert openings(history) == [] and locks(history) == [("new", "del:o1")]


@pytest.mark.parametrize("source", ["plan", None, "photo"])
def test_shifted_on_wrong_level_with_any_source(source: str | None) -> None:
    """Anderer Ursprung auf dem falschen Geschoss: keine Quelle begründet eine neue Identität."""
    history = user_add(deleted("plan"), raised("L2", 1, 2500), None)
    history, _ = propose(history, *floor(history, "L2", dx=50_000, source=source))
    assert openings(history) == ["o1"] and locks(history) == [("new", "del:src_o")]


@pytest.mark.parametrize("level_id", [None, "unknown"])
def test_missing_or_unknown_level(level_id: str | None) -> None:
    history = deleted()
    before = history.head.snapshot
    history, done = propose(history, AddElement(
        element=opening("new", "w1", 500, 900), level_id=level_id, **auto(history)))
    assert done.status == "rejected" and history.head.snapshot == before


def test_uncalibrated_level() -> None:
    history = deleted()
    history, _ = propose(history, AddElement(element=raised("L9", 1, 2500, "uncalibrated"), **auto(history)),
                         *floor(history, "L9", dx=50_000), scale="uncalibrated")
    assert get(history, "v") is not None and openings(history) == []


def test_repeated_runs_with_new_ids_and_levels() -> None:
    history = deleted()
    for run in range(4):
        history, _ = propose(
            history, AddElement(element=raised(f"R{run}", run + 1, 2500 * (run + 1)), **auto(history)),
            *floor(history, f"R{run}", tag=str(run)))
        cid = next(c.id for c in history.head.snapshot.conflicts if c.status == "open")
        history = commit(history, ResolveConflict(conflict_id=cid, choice="keep_existing", **user(history)))
    # auch die Wiederholung eines bereits abgelehnten Vorschlags
    history, _ = propose(history, AddElement(
        element=sourced(opening("new0", "v0", 500, 900), "photo"), level_id="R0", **auto(history)))
    assert openings(history) == [] and len(history.head.snapshot.deletions) == 1


def test_changed_level_ids() -> None:
    """Das Geschoss verschwindet durch Wiederherstellen und kommt mit neuer ID und neuem Index zurück."""
    history = deleted()
    empty = history.revisions[0].id
    history = restore(history, empty, base_revision=history.head.id, user_id="u1", at=AT)
    assert history.head.snapshot.levels == () and len(history.head.snapshot.deletions) == 1
    history, _ = propose(history, AddElement(element=raised("renamed", 4, 9000), **auto(history)),
                         *floor(history, "renamed"))
    assert get(history, "v") is not None and openings(history) == []


def test_host_wall_moved_and_then_removed() -> None:
    history = deleted()
    for i, x in (("n1", 0), ("n2", 4000)):
        history = commit(history, MoveNode(node_id=i, position=Point(x=x, y=-2000), **user(history)))
    for offset in (500, 700):
        trial, _ = propose(history, AddElement(
            element=sourced(opening("new", "w1", offset, 900), "photo"), level_id="L1", **auto(history)))
        assert openings(trial) == []
    # Wirtswand löschen: die verschobene Lage bleibt im Vermerk
    for i in ("s1", "w1"):
        history = commit(history, DeleteElement(element_id=i, **user(history)))
    mark = next(d for d in history.head.snapshot.deletions if d.element_id == "o1")
    assert {p.y for x in mark.sightings for p in x.geometry} == {0, -2000}


def test_recalibration_rescales_the_lock() -> None:
    history = deleted()
    history = commit(history, CalibrateScale(level_id="L1", measurement_id="c", first=NodeRef(node_id="n1"),
                                             second=NodeRef(node_id="n2"), value=16_000, **user(history)))
    (mark,) = history.head.snapshot.deletions
    assert [p.x for p in mark.sightings[0].geometry] == [2000, 5600]
    history, _ = propose(history, AddElement(
        element=sourced(opening("new", "w1", 3000, 900), "photo"), level_id="L1", **auto(history)))
    assert openings(history) == []


def test_deletion_while_a_proposal_is_pending() -> None:
    history = room()
    base = history.head.id
    pending = Proposal(id="p", base_revision=base, author="pipeline", scale="calibrated", operations=tuple(
        op.model_copy(update={"author": "pipeline"}) for op in [
            AddElement(element=raised("L9", 1, 2500), **auto(history)), *floor(history, "L9", source=None)]))
    history = commit(history, DeleteElement(element_id="o1", **user(history)))
    with pytest.raises(OperationRejected, match="Basisrevision"):
        accept_proposal(history, pending, user_id="u1", base_revision=base)
    history, _ = accept_proposal(history, pending, user_id="u1", base_revision=history.head.id)
    assert openings(history) == [] and ("new", "del:o1") in locks(history)


def test_concurrent_edit_and_open_conflict_do_not_revive() -> None:
    history = room()
    edit = set_op(user(history), "o1", "width", 1000)
    history, _ = propose(history, set_op(auto(history), "o1", "width", 1100))
    cid = history.head.snapshot.conflicts[0].id
    history = commit(history, DeleteElement(element_id="o1", **user(history)))
    with pytest.raises(OperationRejected, match="Basisrevision"):
        commit(history, edit)
    with pytest.raises(OperationRejected, match="veraltet"):
        commit(history, ResolveConflict(conflict_id=cid, choice="take_proposed", **user(history)))
    assert openings(history) == []


def test_only_an_explicit_user_operation_restores() -> None:
    history = deleted()
    history, _ = propose(history, AddElement(element=raised("L9", 1, 2500), **auto(history)), *floor(history, "L9"))
    (conflict,) = [c for c in history.head.snapshot.conflicts if c.status == "open"]
    choice: dict[str, Any] = {"conflict_id": conflict.id, "choice": "take_proposed"}
    with pytest.raises(ValueError):  # im Vorschlag bleibt sie wirkungslos
        Proposal(id="p", base_revision=history.head.id, author="assistant", scale="calibrated",
                 operations=(ResolveConflict(**choice, **user(history)),))
    trial, done = propose(history, ResolveConflict(**choice, **auto(history)))
    assert done.status == "rejected" and openings(trial) == []
    history = commit(history, ResolveConflict(**choice, **user(history)))
    assert openings(history) == ["new"] and get(history, "new").existence.verification == "user_confirmed"
    operation = history.head.operations[0]
    assert (operation.author, operation.user_id, operation.op) == ("user", "u1", "ResolveConflict")
    assert stem(conflict) == "del:o1" and len(history.head.snapshot.deletions) == 1


def test_undo_is_explicit_and_repeated_restore_does_not_multiply_locks() -> None:
    history = deleted()
    present, absent = history.head.parent_id, history.head.id
    assert present is not None
    history = undo(history, base_revision=history.head.id, user_id="u1", at=AT)
    assert openings(history) == ["o1"] and history.head.snapshot.deletions == ()
    empty = history.revisions[0].id
    for target in (absent, empty, absent, empty, absent):
        history = restore(history, target, base_revision=history.head.id, user_id="u1", at=AT)
        assert openings(history) == [] and len(history.head.snapshot.deletions) == 1


def test_manual_values_survive_a_run_on_the_wrong_level() -> None:
    history = commit(deleted(), set_op(user(deleted()), "w1", "thickness", 240))
    before = history.head.snapshot
    history, _ = propose(history, AddElement(element=raised("L9", 1, 2500), **auto(history)), *floor(history, "L9"),
                         set_op(auto(history), "w1", "thickness", 300))
    after = history.head.snapshot
    assert get(history, "w1").thickness.value == 240 and after.deletions == before.deletions
    assert next(x for x in after.levels if x.id == "L1") == before.levels[0]


def test_unrelated_elements_are_not_blocked() -> None:
    history = deleted("plan")
    parts = [node("a", 50_000, 0), node("b", 54_000, 0), wall("v", "a", "b"), opening("new", "v", 500, 1500)]
    history, done = propose(history, AddElement(element=raised("L9", 1, 2500), **auto(history)),
                            *[AddElement(element=sourced(p, "photo"), level_id="L9", **auto(history)) for p in parts])
    assert done.status == "accepted" and "new" in openings(history)


def test_older_marks_are_refused_instead_of_losing_their_lock() -> None:
    data = json.loads(to_canonical_json(deleted().head.snapshot))
    (mark,) = data["deletions"]
    del mark["sightings"]
    mark["geometry"] = [{"x": 500, "y": 0}, {"x": 1400, "y": 0}]
    with pytest.raises(ValueError, match="geometry"):
        from_json(json.dumps(data))


@given(st.integers(-5, 5), st.integers(-20_000, 20_000), st.integers(-90_000, 90_000),
       st.sampled_from(["calibrated", "uncalibrated"]), st.sampled_from([None, "plan", "photo"]),
       st.booleans(), st.integers(1, 3))
def test_no_level_assignment_bypasses_the_lock(index: int, elevation: int, shift: int, scale: str,
                                               source: str | None, known: bool, runs: int) -> None:
    history = deleted()
    if known:
        try:
            history = user_add(history, raised("L9", index, elevation, scale), None)
        except OperationRejected:
            return
    for run in range(runs):
        ops = [] if known else [AddElement(element=raised(f"X{run}", index, elevation, scale), **auto(history))]
        ops += floor(history, "L9" if known else f"X{run}", dx=shift, tag=str(run), source=source)
        history, _ = propose(history, *ops, scale=scale)
        assert openings(history) == []
        if get(history, f"v{run}") is not None:
            assert "del:o1" in {d for _, d in locks(history)}


def placed(tag: str, dx: int, source: str) -> list[Any]:
    """Je ein Element jedes automatisch erkennbaren Typs an einer Stelle."""
    ids = [f"{tag}{k}" for k in range(1, 5)]
    corners = [(dx, 0), (dx + 3000, 0), (dx + 3000, 2000), (dx, 2000)]
    outline = tuple(Point(x=x, y=y) for x, y in corners)
    walls = [wall(f"{tag}w{k}", ids[k], ids[(k + 1) % 4]) for k in range(4)]
    parts = [
        *(node(i, *xy) for i, xy in zip(ids, corners)), *walls, opening(f"{tag}o", f"{tag}w0", 500, 900),
        space(f"{tag}s", [(w.id, w.start_node, w.end_node) for w in walls]),
        Slab(id=f"{tag}slab", existence=Meta(**meta()), kind=Sourced[SlabKind](value="floor", **meta()),
             outline=Sourced[Outline](value=outline, **meta()), thickness=Sourced[PosMm](value=200, **meta())),
        FixedElement(id=f"{tag}f", existence=Meta(**meta()), kind=Sourced[FixedKind](value="other", **meta()),
                     outline=Sourced[Outline](value=outline, **meta()), height=Sourced[PosMm](value=900, **meta()),
                     base_height=Sourced[Mm](value=0, **meta())),
        distance(f"{tag}m", ids[0], ids[1], 3000),
    ]
    return [sourced(p, source) for p in parts]


@pytest.mark.parametrize("victims,new", [
    (["ao"], "bo"), (["as"], "bs"), (["aslab"], "bslab"), (["af"], "bf"), (["am"], "bm"),
    (["as", "ao", "aw0"], "bw0"), (["as", "ao", "aw0", "aw3", "a1"], "b1")])
@pytest.mark.parametrize("dx", [0, 60_000])
def test_user_drawn_elements_of_every_type(victims: list[str], new: str, dx: int) -> None:
    """Vom Nutzer Gezeichnetes hat keine Quelle; dann belegt auch eine fremde Quelle keine andere Stelle."""
    history = commit(room(), AddSource(source=Source(id="photo", kind="photo"), **user(room())))
    for part in placed("a", 20_000, "photo"):
        history = user_add(history, part)
    for i in victims:
        history = commit(history, DeleteElement(element_id=i, **user(history, confirm_supersede=True)))
    history, _ = propose(history, AddElement(element=raised("L9", 1, 2500), **auto(history)),
                         *[AddElement(element=p, level_id="L9", **auto(history))
                           for p in placed("b", 20_000 + dx, "photo")])
    assert get(history, "L9") is not None and get(history, new) is None
    assert any(i == new and d == f"del:{victims[-1]}" for i, d in locks(history))


def test_automation_cannot_create_its_own_evidence() -> None:
    history = user_add(deleted("plan"), raised("L2", 1, 2500), None)
    own = Source(id="own", kind="photo")
    history, _ = propose(history, AddSource(source=own, **auto(history)),
                         *floor(history, "L2", dx=50_000, source="own"))
    assert openings(history) == ["o1"] and all(x.id != "own" for x in history.head.snapshot.sources)


def test_deleted_source_is_no_evidence() -> None:
    history = user_add(deleted("plan"), raised("L2", 1, 2500), None)
    history = commit(history, DeleteSource(source_id="photo", **user(history)))
    history, _ = propose(history, *floor(history, "L2", dx=50_000, source="photo"))
    assert openings(history) == ["o1"] and ("new", "del:src_o") in locks(history)


def test_references_count_against_the_limit() -> None:
    state = commit(room(), DeleteElement(element_id="s1", **user(room()))).head.snapshot
    big = state.deletions[0].model_copy(update={"placement": Placement(nodes=tuple(f"n{i}" for i in range(600)))})
    marks = tuple(big.model_copy(update={"id": f"d{i}"}) for i in range(MAX_DELETION_POINTS // 600 + 1))
    with pytest.raises(ValueError, match="Bezüge"):
        replace(state, deletions=marks)


def test_calibration_and_undo_leave_one_matching_lock() -> None:
    history = deleted("plan")
    for run in range(3):
        history = commit(history, CalibrateScale(
            level_id="L1", measurement_id=f"c{run}", first=NodeRef(node_id="n1"), second=NodeRef(node_id="n2"),
            value=8000, **user(history)))
        history = undo(history, base_revision=history.head.id, user_id="u1", at=AT)
    (mark,) = history.head.snapshot.deletions
    assert [p.x for p in mark.sightings[0].geometry] == [2000, 2900]
    history, _ = propose(history, AddElement(
        element=sourced(opening("far", "w3", 0, 900), "photo"), level_id="L1", **auto(history)))
    assert "far" in openings(history)  # keine dauerhafte Sperre des ganzen Typs


def test_lock_keeps_no_content_of_the_deleted_element() -> None:
    history = commit(room(), DeleteElement(element_id="s1", **user(room())))
    (mark,) = history.head.snapshot.deletions
    assert "Raum" not in mark.model_dump_json() and "living" not in mark.model_dump_json()
