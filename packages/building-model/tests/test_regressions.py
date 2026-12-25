"""Regressionen aus dem unabhängigen Review."""

from typing import Any

import pytest

from immo_model import (
    AddElement, CalibrateScale, DeleteElement, History, Measurement, Meta, MoveNode, NodeRef,
    OperationRejected, Point, ResolveConflict, WallSideRef, apply_operation, commit, replace, undo,
)
from immo_model.model import Mm, PosMm, Sourced
from support import AT, distance, level, meta, node, opening, room, space, user_add, wall
from test_protection import auto, get, propose, user


def raised(i: str, index: int, elevation: int, scale: str = "calibrated") -> Any:
    base = level(i, scale)
    return replace(base, index=Sourced[int](value=index, **meta()),
                   elevation=Sourced[Mm](value=elevation, **meta()))


@pytest.mark.parametrize("index,elevation", [(0, 10_000), (1, 100)])
def test_automated_parallel_level_is_conflict(index: int, elevation: int) -> None:
    history = commit(room(), DeleteElement(element_id="o1", **user(room())))
    history, done = propose(
        history,
        AddElement(element=raised("L2", index, elevation), **auto(history)),
        AddElement(element=node("m1", 0, 0), level_id="L2", **auto(history)),
    )
    assert done.status == "rejected" and get(history, "L2") is None
    assert [c.element_id for c in history.head.snapshot.conflicts] == ["L2"]


def test_deletion_also_applies_to_accepted_parallel_level() -> None:
    history = commit(room(), DeleteElement(element_id="o1", **user(room())))
    history, _ = propose(history, AddElement(element=raised("L2", 0, 10_000), **auto(history)))
    cid = history.head.snapshot.conflicts[0].id
    history = commit(history, ResolveConflict(conflict_id=cid, choice="take_proposed", **user(history)))
    history = user_add(history, node("a", 0, 0), "L2")
    history = user_add(history, node("b", 4000, 0), "L2")
    history = user_add(history, wall("v", "a", "b"), "L2")
    history, _ = propose(history, AddElement(element=opening("new", "v", 500, 900), level_id="L2", **auto(history)))
    assert get(history, "new") is None


def calibrate(history: History, mid: str, value: int) -> History:
    return commit(history, CalibrateScale(level_id="L1", measurement_id=mid, first=NodeRef(node_id="n1"),
                                          second=NodeRef(node_id="n2"), value=value, **user(history)))


def test_proposal_older_than_calibration_is_blocked() -> None:
    history = room()
    base = history.head.id
    op = AddElement(element=node("n9", 9000, 9000), level_id="L1", **auto(history))
    history = calibrate(history, "c1", 8000)
    from immo_model import Proposal, accept_proposal

    old = Proposal(id="p", base_revision=base, author="assistant", operations=(op,), scale="calibrated")
    history, done = accept_proposal(history, old, user_id="u1", base_revision=history.head.id)
    assert done.status == "stale" and get(history, "n9") is None
    history, fresh = propose(history, AddElement(element=node("n9", 9000, 9000), level_id="L1", **auto(history)))
    assert fresh.status == "accepted"


def test_new_level_must_match_proposal_scale() -> None:
    history = room()
    history, done = propose(history, AddElement(element=raised("L2", 1, 3000, "uncalibrated"), **auto(history)))
    assert done.status == "rejected" and get(history, "L2") is None


def test_removed_ids_are_never_reused() -> None:
    history = user_add(room(), node("z", 9000, 9000))
    history = undo(history, base_revision=history.head.id, user_id="u1", at=AT)
    with pytest.raises(OperationRejected, match="wiederverwenden"):
        user_add(history, wall("z", "n1", "n3"))


def test_resolve_after_type_change_is_rejected_not_crashing() -> None:
    history = user_add(room(), node("z", 9000, 9000))
    history, _ = propose(history, MoveNode(node_id="z", position=Point(x=1, y=9000),
                                           meta=Meta(**meta()), **auto(history)))
    state = history.head.snapshot
    cid = state.conflicts[0].id
    # Dokument, in dem die ID inzwischen ein anderes Element bezeichnet
    lv = state.levels[0]
    swapped = lv.model_copy(update={
        "nodes": tuple(n for n in lv.nodes if n.id != "z"), "walls": (*lv.walls, wall("z", "n1", "n3"))})
    changed = state.model_copy(update={"levels": (swapped,)})
    with pytest.raises(OperationRejected, match="Elementtyp"):
        apply_operation(changed, ResolveConflict(conflict_id=cid, choice="take_proposed", **user(history)))


def test_automated_measurement_tolerance_is_capped() -> None:
    history = room()
    loose = distance("m", "n1", "n2", 9000).model_copy(update={"tolerance": 100_000})
    with pytest.raises(OperationRejected, match="Toleranz"):
        apply_operation(history.head.snapshot, AddElement(element=loose, level_id="L1", **auto(history)))


@pytest.mark.parametrize("protect", [False, True])
def test_automated_delete_is_always_conflict(protect: bool) -> None:
    history = room(author="user" if protect else "pipeline")
    history, done = propose(
        history,
        DeleteElement(element_id="o1", **auto(history)),
        AddElement(element=opening("o1", "w1", 1000, 700), level_id="L1", **auto(history)),
    )
    assert done.status == "rejected" and get(history, "o1").width.value == 900
    assert history.head.snapshot.conflicts[0].kind == "existence"


def test_stale_delete_conflict_cannot_be_taken() -> None:
    history = room()
    history, _ = propose(history, DeleteElement(element_id="o1", **auto(history)))
    cid = history.head.snapshot.conflicts[0].id
    history = commit(history, MoveNode(node_id="n3", position=Point(x=4000, y=3000), **user(history)))
    from immo_model import SetAttribute

    history = commit(history, SetAttribute(element_id="o1", field="width", value=1000, **user(history)))
    with pytest.raises(OperationRejected, match="veraltet"):
        commit(history, ResolveConflict(conflict_id=cid, choice="take_proposed", **user(history)))


@pytest.mark.parametrize("first,second", [("n2", "n1"), ("twin", "n2")])
def test_measure_conflict_for_equivalent_references(first: str, second: str) -> None:
    history = user_add(room(), node("twin", 0, 0))
    history = user_add(history, distance("m1", "n1", "n2", 4000))
    history, done = propose(history, AddElement(element=distance("m2", first, second, 4100), level_id="L1",
                                                **auto(history)))
    assert done.status == "rejected" and get(history, "m2") is None
    assert history.head.snapshot.conflicts[0].element_id == "m1"


def test_nearly_parallel_wall_distance_is_order_independent() -> None:
    history = room()
    for n in (node("a", 0, 6000), node("b", 4000, 6030)):
        history = user_add(history, n)
    history = user_add(history, wall("v", "a", "b"))

    def fits(one: str, two: str, value: int) -> bool:
        m = Measurement(
            id="m", existence=Meta(**meta()), kind="distance", first=WallSideRef(wall_id=one, side="left"),
            second=WallSideRef(wall_id=two, side="left"), value=Sourced[PosMm](value=value, **meta()))
        try:
            user_add(history, m)
        except OperationRejected:
            return False
        return True

    results = [(fits("w1", "v", v), fits("v", "w1", v)) for v in range(5975, 6050)]
    assert all(a == b for a, b in results)


def test_off_axis_t_node_causes_no_false_overlap() -> None:
    history = room(author="user")
    history = commit(history, DeleteElement(element_id="s1", **user(history)))
    # T-Knoten 3 mm oberhalb der Wand w1; der Raum darunter benutzt ihn, der darüber nicht
    for n in (node("t", 2000, 3), node("b1", 0, -2000), node("b2", 4000, -2000)):
        history = user_add(history, n)
    for w in (wall("x", "n1", "b1"), wall("y", "b1", "b2"), wall("z", "b2", "n2")):
        history = user_add(history, w)
    history = user_add(history, space("up", [(f"w{k}", f"n{k}", f"n{k % 4 + 1}") for k in range(1, 5)]))
    below = space("down", [("x", "n1", "b1"), ("y", "b1", "b2"), ("z", "b2", "n2"),
                           ("w1", "n2", "t"), ("w1", "t", "n1")])
    ring = tuple(s.model_copy(update={"side": "right"}) if s.wall_id == "w1" else s for s in below.boundary.value[0])
    below = below.model_copy(update={"boundary": below.boundary.model_copy(update={"value": (ring,)})})
    history = user_add(history, below)
    assert get(history, "down") is not None
