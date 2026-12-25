"""Übrige Elementarten, Räume mit Loch, T-Stoss, Bezüge von Massen."""

from typing import Any

import pytest

from immo_model import (
    BoundarySegment, CalibrateScale, DeleteElement, FixedElement, History, MaterialAssignment, Measurement, Meta, MoveNode,
    NodeRef, OpeningEdgeRef, OperationRejected, Point, ResolveConflict, Rings, SetAttribute, Slab, Sourced, Stair,
    SurfaceRef, WallSideRef, apply_operation, commit, from_json, to_canonical_json,
)
from immo_model.model import FixedKind, Mm, Outline, PosMm, SlabKind
from support import AT, USER, level, meta, node, room, space, user_add, wall

SQUARE = tuple(Point(x=x, y=y) for x, y in ((0, 0), (1000, 0), (1000, 1000), (0, 1000)))


def outline(points: Any = SQUARE) -> Sourced[Outline]:
    return Sourced[Outline](value=points, **meta())


def loop(history: History, prefix: str, corners: list[tuple[int, int]]) -> History:
    for i, (x, y) in enumerate(corners):
        history = user_add(history, node(f"{prefix}n{i}", x, y))
    for i in range(len(corners)):
        history = user_add(history, wall(f"{prefix}w{i}", f"{prefix}n{i}", f"{prefix}n{(i + 1) % len(corners)}"))
    return history


def ring(prefix: str, clockwise: bool = False) -> tuple[BoundarySegment, ...]:
    order = [0, 3, 2, 1] if clockwise else [0, 1, 2, 3]
    out = []
    for i, start in enumerate(order):
        end = order[(i + 1) % 4]
        out.append(BoundarySegment(
            wall_id=f"{prefix}w{end if clockwise else start}", side="right" if clockwise else "left",
            from_node=f"{prefix}n{start}", to_node=f"{prefix}n{end}"))
    return tuple(out)


def test_all_element_kinds_round_trip() -> None:
    history = room(author="user")
    history = user_add(history, level("L2"), None)
    history = user_add(history, Slab(id="sl", existence=Meta(**meta()), outline=outline(),
                                     kind=Sourced[SlabKind](value="floor", **meta()),
                                     thickness=Sourced[PosMm](value=200, **meta())))
    history = user_add(history, Stair(id="st", existence=Meta(**meta()), from_level="L1", to_level="L2",
                                      outline=outline()))
    history = user_add(history, FixedElement(
        id="fx", existence=Meta(**meta()), kind=Sourced[FixedKind](value="column", **meta()), outline=outline(),
        height=Sourced[PosMm](value=2500, **meta()), base_height=Sourced[Mm](value=0, **meta())))
    history = user_add(history, MaterialAssignment(
        id="mat", existence=Meta(**meta()), wall_id="w1", side="left", space_id="s1",
        material_ref=Sourced[str](value="paint:white", **meta())))
    state = history.head.snapshot
    assert from_json(to_canonical_json(state)) == state


def test_space_with_hole_island_and_overlap() -> None:
    history = room(author="user")
    history = loop(history, "i", [(1000, 1000), (2000, 1000), (2000, 2000), (1000, 2000)])
    island = space("s2", [(f"iw{i}", f"in{i}", f"in{(i + 1) % 4}") for i in range(4)])
    with pytest.raises(OperationRejected, match="überlappt"):
        user_add(history, island)
    boundary = history.head.snapshot.levels[0].spaces[0].boundary.value
    holed: Rings = (boundary[0], ring("i", clockwise=True))
    history = commit(history, SetAttribute(element_id="s1", field="boundary", value=holed, **USER,
                                           base_revision=history.head.id))
    history = user_add(history, island)
    state = history.head.snapshot
    assert from_json(to_canonical_json(state)) == state


def test_t_junction_splits_boundary_without_splitting_wall() -> None:
    history = room(author="user")
    history = commit(history, DeleteElement(element_id="s1", **USER, base_revision=history.head.id))
    history = user_add(history, node("t1", 2000, 0))
    history = user_add(history, node("t2", 2000, 3000))
    history = user_add(history, wall("mid", "t1", "t2"))
    left = space("a", [("w1", "n1", "t1"), ("mid", "t1", "t2"), ("w3", "t2", "n4"), ("w4", "n4", "n1")])
    history = user_add(history, left)
    right = space("b", [("w1", "t1", "n2"), ("w2", "n2", "n3"), ("w3", "n3", "t2"), ("mid", "t2", "t1")])
    ring_ = tuple(s.model_copy(update={"side": "right"}) if s.wall_id == "mid" else s
                  for s in right.boundary.value[0])
    right = right.model_copy(update={"boundary": Sourced[Rings](value=(ring_,), **meta())})
    history = user_add(history, right)
    assert len(history.head.snapshot.levels[0].spaces) == 2


def measure(i: str, first: Any, second: Any, value: int, kind: str = "distance") -> Measurement:
    return Measurement.model_validate({
        "id": i, "existence": Meta(**meta()), "kind": kind, "first": first, "second": second,
        "value": Sourced[PosMm](value=value, **meta())})


@pytest.mark.parametrize("first,second,value,kind", [
    (WallSideRef(wall_id="w1", side="left"), WallSideRef(wall_id="w3", side="left"), 2800, "distance"),
    (WallSideRef(wall_id="w1", side="right"), WallSideRef(wall_id="w3", side="right"), 3200, "distance"),
    (WallSideRef(wall_id="w1", side="left"), NodeRef(node_id="n4"), 2900, "distance"),
    (OpeningEdgeRef(opening_id="o1", edge="end"), NodeRef(node_id="n2"), 2600, "distance"),
    (OpeningEdgeRef(opening_id="o1", edge="start"), OpeningEdgeRef(opening_id="o1", edge="end"), 900, "distance"),
    (SurfaceRef(surface="floor"), SurfaceRef(surface="ceiling"), 2500, "height"),
    (SurfaceRef(surface="floor"), OpeningEdgeRef(opening_id="o1", edge="top"), 2000, "height"),
])
def test_measurement_references(first: Any, second: Any, value: int, kind: str) -> None:
    history = room(author="user")
    user_add(history, measure("m", first, second, value, kind))
    with pytest.raises(OperationRejected, match="Mass verletzt"):
        user_add(history, measure("m", first, second, value + 11, kind))


def test_calibration_is_not_blocked_but_outdates_open_conflicts() -> None:
    history = room(scale="uncalibrated")
    base = history.head.id
    op = MoveNode(node_id="n1", position=Point(x=-5, y=0), meta=Meta(**meta()), author="pipeline",
                  base_revision=base, at=AT)
    conflicted = apply_operation(history.head.snapshot, op)
    assert conflicted.conflicts
    after = apply_operation(conflicted, CalibrateScale(
        level_id="L1", measurement_id="m", first=NodeRef(node_id="n1"), second=NodeRef(node_id="n2"),
        value=8000, base_revision=base, **USER))
    assert after.conflicts == conflicted.conflicts
    choice: dict[str, Any] = {"conflict_id": after.conflicts[0].id, "base_revision": base, **USER}
    with pytest.raises(OperationRejected, match="Massstab"):
        apply_operation(after, ResolveConflict(choice="take_proposed", **choice))
    assert apply_operation(after, ResolveConflict(choice="keep_existing", **choice)).conflicts[0].status == "resolved"
