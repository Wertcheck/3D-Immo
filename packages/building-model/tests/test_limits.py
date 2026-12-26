"""Je harter Obergrenze ein Test: abgewiesen, bevor Geometrie geprüft wird."""

from typing import Any

import pytest
from pydantic import ValidationError

from immo_model import (
    BoundarySegment, Building, Conflict, Deletion, OperationRejected, Placement, Point, Proposal, Source,
    apply_operation, commit, replace, violations,
)
from immo_model import tolerances as lim
from immo_model.model import Outline, Rings, Slab, SlabKind, PosMm, Sourced, Meta
from immo_model.operations import AddElement, SetAttribute
from support import AT, USER, distance, level, meta, node, opening, room, space, wall

SEG = BoundarySegment(wall_id="w", side="left", from_node="a", to_node="b")


def numbered(factory: Any, count: int) -> tuple[Any, ...]:
    return tuple(factory(f"e{i}") for i in range(count))


def slab(i: str, points: int = 3) -> Slab:
    return Slab(id=i, existence=Meta(**meta()), kind=Sourced[SlabKind](value="floor", **meta()),
                outline=Sourced[Outline](value=tuple(Point(x=k, y=k * k) for k in range(points)), **meta()),
                thickness=Sourced[PosMm](value=1, **meta()))


@pytest.mark.parametrize("field,limit,factory", [
    ("nodes", lim.MAX_NODES_PER_LEVEL, lambda i: node(i, 0, 0)),
    ("walls", lim.MAX_WALLS_PER_LEVEL, lambda i: wall(i, "a", "b")),
    ("openings", lim.MAX_OPENINGS_PER_LEVEL, lambda i: opening(i, "w", 0, 1)),
    ("spaces", lim.MAX_SPACES_PER_LEVEL, lambda i: space(i, [("w", "a", "b")])),
    ("slabs", lim.MAX_SLABS_PER_LEVEL, slab),
    ("measurements", lim.MAX_MEASUREMENTS_PER_LEVEL, lambda i: distance(i, "a", "b", 1)),
])
def test_elements_per_level(field: str, limit: int, factory: Any) -> None:
    replace(level(), **{field: numbered(factory, limit)})
    with pytest.raises(ValidationError, match="at most"):
        replace(level(), **{field: numbered(factory, limit + 1)})


def test_levels_and_total_elements() -> None:
    with pytest.raises(ValidationError, match="at most"):
        Building(id="b", name="x", levels=numbered(level, lim.MAX_LEVELS + 1))
    full = replace(level("A"), nodes=numbered(lambda i: node(i, 0, 0), 1000),
                   walls=numbered(lambda i: wall(i, "a", "b"), 1000))
    with pytest.raises(ValidationError, match="Zu viele Elemente"):
        Building(id="b", name="x", levels=tuple(replace(full, id=f"L{i}") for i in range(3)))


def test_ring_outline_and_ring_count() -> None:
    for value in ((tuple([SEG] * (lim.MAX_RING_POINTS + 1)),), tuple([(SEG,)] * (lim.MAX_RINGS + 1))):
        with pytest.raises(ValidationError, match="at most"):
            Sourced[Rings](value=value, **meta())
    with pytest.raises(ValidationError, match="at most"):
        slab("s", lim.MAX_RING_POINTS + 1)


def test_points_per_level_and_building() -> None:
    count = lim.MAX_LEVEL_POINTS // lim.MAX_RING_POINTS
    full = replace(level(), slabs=numbered(lambda i: slab(i, lim.MAX_RING_POINTS), count))
    over = replace(full, slabs=(*full.slabs, slab("x")))
    with pytest.raises(ValidationError, match="in einer Etage"):
        Building(id="b", name="x", levels=(over,))
    many = tuple(replace(full, id=f"L{i}") for i in range(lim.MAX_BUILDING_POINTS // lim.MAX_LEVEL_POINTS + 1))
    with pytest.raises(ValidationError, match="im Gebäude"):
        Building(id="b", name="x", levels=many)
    state = room().head.snapshot
    for i in range(count - 1):
        state = apply_operation(state, AddElement(element=slab(f"sl{i}", 200), level_id="L1",
                                                  base_revision="x", **USER))
    with pytest.raises(OperationRejected, match="in einer Etage"):
        apply_operation(state, AddElement(element=slab("last", 200), level_id="L1", base_revision="x", **USER))


def test_derived_points_and_wall_joints_are_bounded() -> None:
    history = room(author="user")
    state = history.head.snapshot
    nodes = tuple(node(f"j{i}", 10 + i, 0) for i in range(lim.MAX_WALL_JOINTS + 1))
    lv = state.levels[0]
    ring = tuple(BoundarySegment(wall_id="w1", side="left", from_node=a.id, to_node=b.id)
                 for a, b in zip(nodes, (*nodes[1:], nodes[0])))
    many = space("many", [("w1", "j0", "j1")])
    many = replace(many, boundary=replace(many.boundary, value=(ring,)))
    found = violations(replace(state, levels=(replace(lv, nodes=(*lv.nodes, *nodes), spaces=(many,)),)))
    assert any("Knoten an einer Wand" in v.message for v in found)


@pytest.mark.parametrize("field,value", [
    ("name", "x" * (lim.MAX_TEXT + 1)), ("name", lim.MAX_MM + 1),
])
def test_attribute_values_are_bounded(field: str, value: Any) -> None:
    with pytest.raises(ValidationError):
        SetAttribute(element_id="s1", field=field, value=value, base_revision="x", **USER)


def test_text_coordinate_index_and_timestamp() -> None:
    with pytest.raises(ValidationError, match="at most"):
        Building(id="b", name="x" * (lim.MAX_TEXT + 1))
    Point(x=lim.MAX_MM, y=-lim.MAX_MM)
    with pytest.raises(ValidationError):
        Point(x=lim.MAX_MM + 1, y=0)
    with pytest.raises(ValidationError):
        Sourced[Point].model_validate({"value": Point(x=0, y=0), **meta(), "provenance": {
            "method": "manual", "created_at": "2027-01-10T09:00:00." + "1" * 100 + "Z"}})
    with pytest.raises(ValidationError):
        replace(level(), index={"value": 10**30, **meta()})


@pytest.mark.parametrize("author", ["user", "pipeline"])
def test_measurement_tolerance_is_bounded_for_all_authors(author: str) -> None:
    # Schemagrenze, gilt unabhängig vom Autor
    good = distance("m", "n1", "n2", 4000)
    replace(good, tolerance=lim.MAX_TOLERANCE_MM)
    with pytest.raises(ValidationError):
        replace(good, tolerance=lim.MAX_TOLERANCE_MM + 1)


def test_operations_per_proposal_and_commit() -> None:
    history = room()
    op = AddElement(element=node("z", 1, 1), level_id="L1", author="pipeline",
                    base_revision=history.head.id, at=AT)
    many = (op,) * (lim.MAX_PROPOSAL_OPERATIONS + 1)
    with pytest.raises(ValidationError, match="at most"):
        Proposal(id="p", base_revision=history.head.id, author="pipeline", operations=many, scale="calibrated")
    with pytest.raises(OperationRejected, match="zu viele"):
        commit(history, *many)


def test_bookkeeping_collections_are_bounded() -> None:
    sources = numbered(lambda i: Source(id=i, kind="photo"), lim.MAX_SOURCES + 1)
    conflicts = numbered(lambda i: Conflict(id=i, kind="value", element_id="x", element_type="wall"),
                         lim.MAX_CONFLICTS + 1)
    deletion = Deletion(id="d", element_id="x", element_type="node", level_id="L1",
                        placement=Placement(nodes=tuple(f"n{i}" for i in range(lim.MAX_LEVEL_POINTS))),
                        provenance=meta()["provenance"], user_id="u", deleted_at=AT)
    for changes, message in [
        ({"sources": sources}, "at most"), ({"conflicts": conflicts}, "at most"),
        ({"retired_hashes": "AAAA"}, "Prüfsumme"),
        ({"retired_ids": tuple(f"r{i}" for i in range(lim.MAX_RETIRED_IDS + 1))}, "at most"),
        ({"deletions": tuple(replace(deletion, id=f"d{i}") for i in range(lim.MAX_DELETION_POINTS // lim.MAX_LEVEL_POINTS + 1))}, "Löschvermerken"),
    ]:
        with pytest.raises(ValidationError, match=message):
            Building.model_validate({"id": "b", "name": "x", **changes})
