"""Property-Tests: Invarianten, Schutzregeln, Hash-Determinismus, exakte Geometrie."""

from fractions import Fraction
from functools import cache
from typing import Any

from hypothesis import given
from hypothesis import strategies as st

from immo_model import (
    AddElement, Building, DeleteElement, Meta, MoveNode, OperationRejected, Point, SetAttribute,
    CalibrateScale, DeleteLevel, History, NodeRef, Proposal, ResolveConflict, SplitWall, accept_proposal, apply_operation, commit, find,
    from_json, model_hash, restore, to_canonical_json, violations,
)
from immo_model import geometry as g
from immo_model.model import is_protected
from support import AT, USER, distance, level, meta, node, opening, room, user_add, wall

IDS = ["n1", "n2", "n3", "n4", "n5", "w1", "w2", "w5", "o1", "o2", "s1", "m1"]
coord = st.integers(-500, 6000)
points = st.builds(Point, x=coord, y=coord)
ids = st.sampled_from(IDS)
nodes = st.sampled_from(IDS[:5])
walls = st.sampled_from(["w1", "w2", "w3", "w5"])

elements = st.one_of(
    st.builds(node, nodes, coord, coord),
    st.builds(wall, walls, nodes, nodes),
    st.builds(opening, st.sampled_from(["o1", "o2"]), walls, st.integers(0, 4000), st.integers(1, 1500)),
    st.builds(distance, st.just("m1"), nodes, nodes, st.integers(1, 6000)),
)
changes = st.one_of(
    st.tuples(ids, st.sampled_from(["thickness", "height", "width", "offset"]), st.integers(1, 3000)),
    st.tuples(st.just("m1"), st.just("value"), st.integers(1, 6000)),
    st.tuples(nodes, st.just("position"), points),
)


@st.composite
def steps(draw: st.DrawFn) -> tuple[str, str, Any, bool]:
    author = draw(st.sampled_from(["user", "user", "assistant", "pipeline"]))
    kind = draw(st.sampled_from(["add", "delete", "set", "move"]))
    arg: Any = draw({"add": elements, "delete": ids, "set": changes, "move": st.tuples(nodes, points)}[kind])
    return author, kind, arg, draw(st.booleans())


def build(author: str, kind: str, arg: Any, confirm: bool) -> Any:
    who: dict[str, Any] = {"author": author, "base_revision": "x", "at": AT}
    extra: dict[str, Any] = {}
    if author == "user":
        who |= {"user_id": "u1", "confirm_supersede": confirm}
    else:
        extra = {"meta": Meta(**meta("ai_estimate"))}
    if kind == "add":
        return AddElement(element=arg, level_id="L1", **who)
    if kind == "delete":
        return DeleteElement(element_id=arg, **who)
    if kind == "set":
        return SetAttribute(element_id=arg[0], field=arg[1], value=arg[2], **who, **extra)
    return MoveNode(node_id=arg[0], position=arg[1], **who, **extra)


@cache
def start() -> Building:
    """Teils geschützt (w1, o1, m-Mass), teils ungeschützt."""
    history = room()
    for element_id, field, value in (("w1", "thickness", 220), ("o1", "width", 950)):
        history = commit(history, SetAttribute(
            element_id=element_id, field=field, value=value, base_revision=history.head.id, **USER))
    return user_add(history, distance("m0", "n1", "n2", 4000)).head.snapshot


def protected_parts(building: Building) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for storey in building.levels:
        for element in storey.items():
            if is_protected(element):
                out[element.id] = element
    return out


@given(st.lists(steps(), min_size=1, max_size=8))
def test_operation_sequences_keep_invariants_and_protection(sequence: list[Any]) -> None:
    state = start()
    for step in sequence:
        op = build(*step)
        try:
            result = apply_operation(state, op)
        except OperationRejected:
            continue
        assert violations(result) == []
        if op.author != "user":
            for element_id, element in protected_parts(state).items():
                found = find(result, element_id)
                assert found is not None and found[1] == element
            assert result.deletions == state.deletions
            for storey in state.levels:
                for item in storey.items():  # kein vorhandener Wert wird automatisch geändert
                    found = find(result, item.id)
                    assert found is not None and found[1] == item
        state = result
    assert from_json(to_canonical_json(state)) == state


@given(st.lists(st.tuples(st.integers(0, 99), coord, coord), unique_by=lambda t: t[0], max_size=6), st.randoms())
def test_hash_is_independent_of_insertion_order(spec: list[tuple[int, int, int]], random: Any) -> None:
    def run(order: list[tuple[int, int, int]]) -> str:
        state = start()
        for i, x, y in order:
            state = apply_operation(state, build("pipeline", "add", node(f"z{i}", x + 10_000, y), False))
        return model_hash(state)

    shuffled = list(spec)
    random.shuffle(shuffled)
    assert run(spec) == run(shuffled)


small = st.integers(0, 6)
boxes = st.tuples(small, small, st.integers(1, 4), st.integers(1, 4))


def ring(box: tuple[int, int, int, int]) -> list[tuple[int, int]]:
    x, y, w, h = box
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


@given(boxes, boxes)
def test_overlap_matches_rectangle_oracle(a: Any, b: Any) -> None:
    expected = (max(a[0], b[0]) < min(a[0] + a[2], b[0] + b[2])
                and max(a[1], b[1]) < min(a[1] + a[3], b[1] + b[3]))
    assert g.regions_overlap([ring(a)], [ring(b)]) == expected


def area(ring_: list[tuple[int, int]]) -> int:
    return g.twice_area(ring_)


triangle = st.lists(st.tuples(small, small), min_size=3, max_size=3).filter(lambda t: area(t) != 0)


@given(triangle, triangle)
def test_overlap_matches_separating_axis_oracle(a: Any, b: Any) -> None:
    def separated(one: Any, two: Any) -> bool:
        for p, q in g.edges(one):
            third = next(v for v in one if v not in (p, q))
            inner = g.cross(p, q, third)
            if all(g.cross(p, q, v) * inner <= 0 for v in two):
                return True
        return False

    assert g.regions_overlap([a], [b]) == (not separated(a, b) and not separated(b, a))


@given(st.integers(-10**9, 10**9), st.integers(1, 10**9), st.integers(1, 10**18))
def test_scale_round_is_exact(value: int, numerator: int, denom2: int) -> None:
    k = abs(g.scale_round(value, numerator, denom2))
    target = Fraction((value * numerator) ** 2, denom2)
    assert Fraction(2 * k + 1, 2) ** 2 > target
    assert k == 0 or Fraction(2 * k - 1, 2) ** 2 <= target


@st.composite
def actions(draw: st.DrawFn) -> tuple[str, Any]:
    kind = draw(st.sampled_from(["user", "proposal", "proposal", "calibrate", "resolve", "restore", "drop", "split"]))
    if kind == "user":
        step = draw(steps())
        return kind, ("user", *step[1:])
    if kind == "proposal":
        batch = draw(st.lists(steps(), min_size=1, max_size=3))
        stale = draw(st.booleans())
        new_level = draw(st.sampled_from([None, None, "calibrated", "uncalibrated"]))
        return kind, ([("assistant", *s[1:]) for s in batch], stale, new_level)
    if kind == "calibrate":
        return kind, draw(st.integers(1000, 9000))
    return kind, (draw(st.integers(0, 50)), draw(st.booleans()))


def _act(history: History, number: int, kind: str, arg: Any) -> History:
    head, state = history.head.id, history.head.snapshot
    who: dict[str, Any] = {**USER, "base_revision": head}
    if kind == "user":
        return commit(history, build(*arg).model_copy(update={"base_revision": head}))
    if kind == "calibrate":
        return commit(history, CalibrateScale(
            level_id="L1", measurement_id=f"cal{number}", first=NodeRef(node_id="n1"),
            second=NodeRef(node_id="n2"), value=arg, **who))
    if kind == "restore":
        target = history.revisions[arg[0] % len(history.revisions)].id
        return restore(history, target, base_revision=head, user_id="u1", at=AT)
    if kind == "split":
        level_walls = [(lv, w) for lv in state.levels for w in lv.walls]
        if not level_walls:
            return history
        lv, w = level_walls[arg[0] % len(level_walls)]
        ends = [next(n for n in lv.nodes if n.id == i).position.value for i in (w.start_node, w.end_node)]
        third = Point(x=(2 * ends[0].x + ends[1].x) // 3, y=(2 * ends[0].y + ends[1].y) // 3)
        result = commit(history, SplitWall(wall_id=w.id, node_id=f"k{number}", position=third, confirm_supersede=arg[1],
                                           new_wall_ids=(f"{number}a", f"{number}b"), **who))
        assert len(result.head.snapshot.deletions) == len(state.deletions)
        assert sum(c.status == "open" for c in result.head.snapshot.conflicts) >= sum(
            c.status == "open" for c in state.conflicts)
        return result
    if kind == "drop":
        if not state.levels:
            return history
        level_id = state.levels[arg[0] % len(state.levels)].id
        after = commit(history, DeleteLevel(level_id=level_id, confirm_supersede=arg[1], **who)).head.snapshot
        assert {d.id for d in after.deletions} == {d.id for d in state.deletions}
        assert not any(c.status == "open" and c.level_id == level_id for c in after.conflicts)
        return commit(history, DeleteLevel(level_id=level_id, confirm_supersede=arg[1], **who))
    if kind == "resolve":
        open_ = [c for c in state.conflicts if c.status == "open"]
        if not open_:
            return history
        choice = "take_proposed" if arg[1] else "keep_existing"
        return commit(history, ResolveConflict.model_validate(
            {"conflict_id": open_[arg[0] % len(open_)].id, "choice": choice, "confirm_supersede": True, **who}))
    batch, stale, new_level = arg
    base = history.revisions[-2].id if stale else head
    ops = [build(*s) for s in batch]
    if new_level:
        extra = level(f"X{number}", new_level)
        ops.append(AddElement(element=extra, author="assistant", base_revision=base, at=AT))
    proposal = Proposal(id=f"p{number}", base_revision=base, author="assistant", operations=tuple(ops),
                        scale="calibrated")
    result, _ = accept_proposal(history, proposal, user_id="u1", base_revision=head)
    after = result.head.snapshot
    for lv in state.levels:  # ein Vorschlag ändert oder entfernt nichts Vorhandenes
        for item in lv.items():
            found = find(after, item.id)
            assert found is not None and found[1] == item
    assert after.deletions == state.deletions
    assert {x.id for x in state.levels} <= {x.id for x in after.levels}
    if state.levels:  # parallele Etagen entstehen nie automatisch
        assert len(after.levels) == len(state.levels)
    return result


@given(st.lists(actions(), min_size=2, max_size=7))
def test_histories_keep_invariants(sequence: list[Any]) -> None:
    history = _initial()
    seen: dict[str, str] = {}
    for number, (kind, arg) in enumerate(sequence):
        try:
            history = _act(history, number, kind, arg)
        except OperationRejected as error:
            assert error.reason
            continue
        state = history.head.snapshot
        assert violations(state) == []
        assert from_json(to_canonical_json(state)) == state
        for lv in state.levels:
            for item in (lv, *lv.items()):
                assert seen.setdefault(item.id, item.type) == item.type


@cache
def _initial() -> History:
    history = room()
    history = commit(history, SetAttribute(
        element_id="w1", field="thickness", value=220, base_revision=history.head.id, **USER))
    return user_add(history, distance("m0", "n1", "n2", 4000))
