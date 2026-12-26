"""P2-004, Nachtrag: SplitWall. Teilen löscht nichts und lässt keinen Schutz verschwinden."""

from typing import Any

import pytest
from hypothesis import given, settings, strategies as st

from immo_model import (
    AddElement, CalibrateScale, History, MaterialAssignment, Measurement, Meta, NodeRef, OpeningEdgeRef,
    OperationRejected, Point, SetAttribute, Sourced, SplitWall, Wall, WallSideRef, all_conflicts, commit,
    commit_checked, find, from_json, restore, to_canonical_json, unchecked_deletions, undo, violations,
)
from immo_model import geometry as g, operations
from immo_model.invariants import Index, space_rings, wall_nodes
from immo_model.operations import apply_operation
from plan import plan, rotated, run, scaled, shifted, storey
from support import AT, distance, meta, node
from test_delete_level import draft, drop
from test_identity import base, delete, door, ids, raised, resolve, user, without


def split(history: History, wall: str = "h2_1", at: tuple[int, int] | None = (8800, 3100), node_id: str = "neu",
          **extra: Any) -> History:
    """h2_1 läuft von (6100, 3100) nach (9800, 3100); links und rechts je ein Raum."""
    return commit(history, SplitWall(
        wall_id=wall, node_id=node_id, position=None if at is None else Point(x=at[0], y=at[1]),
        new_wall_ids=(f"{wall}.a", f"{wall}.b"), **user(history, **extra)))


def get(history: History, element_id: str) -> Any:
    found = find(history.head.snapshot, element_id)
    assert found is not None, element_id
    return found[1]


def areas(history: History) -> dict[str, int]:
    out = {}
    for lv in history.head.snapshot.levels:
        for s in lv.spaces:
            rings = space_rings(Index(lv), s, wall_nodes(lv))
            assert not isinstance(rings, str), rings
            out[s.id] = sum(map(g.twice_area, rings))
    return out


def spot(history: History, opening_id: str) -> tuple[float, float]:
    """Anfang der Öffnung im Grundriss."""
    lv = history.head.snapshot.levels[0]
    o = get(history, opening_id)
    a, b = (complex(*p) for p in Index(lv).axis(Index(lv).walls[o.host_wall]))
    p = a + (b - a) / abs(b - a) * o.offset.value
    return p.real, p.imag


def test_everything_moves_to_the_halves_without_a_mark() -> None:
    before = base()
    old, door_ = get(before, "h2_1"), get(before, "o_h2_1")
    history = split(before)
    state = history.head.snapshot
    a, b = get(history, "h2_1.a"), get(history, "h2_1.b")
    assert (a.start_node, a.end_node, b.start_node, b.end_node) == (old.start_node, "neu", "neu", old.end_node)
    for half in (a, b):
        assert {**dict(half), "id": 0, "start_node": 0, "end_node": 0} == {
            **dict(old), "id": 0, "start_node": 0, "end_node": 0}
    assert state.deletions == () and state.conflicts == () and state.is_retired("h2_1") and "h2_1" not in ids(history)
    now = get(history, "o_h2_1")
    assert {**dict(now), "host_wall": 0} == {**dict(door_), "host_wall": 0} and now.host_wall == "h2_1.a"
    assert areas(history) == areas(before) and violations(state) == [] and from_json(to_canonical_json(state)) == state
    assert get(history, "s2_0").boundary.verification == get(before, "s2_0").boundary.verification


def test_opening_on_the_second_half_keeps_its_place() -> None:
    before = base()
    history = split(before, at=(6200, 3100))
    assert get(history, "o_h2_1").host_wall == "h2_1.b" and spot(history, "o_h2_1") == spot(before, "o_h2_1")


def test_undo_and_ids() -> None:
    before = base()
    history = split(before)
    back = undo(history, base_revision=history.head.id, user_id="u1", at=AT)
    assert back.head.snapshot.levels == before.head.snapshot.levels
    assert all(map(back.head.snapshot.is_retired, ("h2_1.a", "h2_1.b", "neu")))
    with pytest.raises(OperationRejected, match="Entfernte ID"):
        split(back)
    again = restore(back, history.head.id, base_revision=back.head.id, user_id="u1", at=AT)
    assert again.head.snapshot.levels == history.head.snapshot.levels


def test_existing_node_and_t_joint() -> None:
    history = commit(base(), AddElement(element=node("t", 8800, 3103), level_id="L1", **user(base())))
    # nahe der Achse: der Knoten bleibt, wo er ist
    history = split(history, at=None, node_id="t")
    assert get(history, "t").position.value == Point(x=8800, y=3103) and get(history, "h2_1.a").end_node == "t"
    history = split(history, "h2_1.b", (9300, 3102), "zwei")
    assert violations(history.head.snapshot) == [] and len(get(history, "s2_0").boundary.value[0]) == 6


@pytest.mark.parametrize("change,reason", [
    ({"at": (7000, 3100)}, "Öffnung o_h2_1 liegt über der Teilungsstelle"),
    ({"at": (8800, 3110)}, "nicht auf der Wandachse"), ({"at": (9900, 3100)}, "nicht auf der Wandachse"),
    ({"at": (6100, 3100)}, "ist ein Ende der Wand"), ({"at": None, "node_id": "n2_1"}, "ist ein Ende der Wand"),
    ({"at": None, "node_id": "fehlt"}, "gibt es auf dieser Etage nicht"), ({"node_id": "n0_0"}, "ID n0_0 ist vergeben"),
    ({"node_id": "h2_1.a"}, "verschiedene IDs"), ({"wall": "s2_0"}, "s2_0 ist keine Wand"),
    ({"wall": "fehlt"}, "existiert nicht")])
def test_rejections(change: dict[str, Any], reason: str) -> None:
    with pytest.raises(OperationRejected, match=reason):
        split(base(), **change)


def test_only_users_and_json_form() -> None:
    raw = ('{"op":"SplitWall","wallId":"h2_1","nodeId":"neu","position":{"x":8800,"y":3100},"newWallIds":["a","b"],'
           f'"author":"AUTHOR","userId":"u1","at":"{AT}","baseRevision":"r"}}')
    state = base().head.snapshot
    assert apply_operation(state, SplitWall.model_validate_json(raw.replace("AUTHOR", "user"))).levels
    with pytest.raises(OperationRejected, match="Nur als Nutzeraktion"):
        apply_operation(state, SplitWall.model_validate_json(raw.replace("AUTHOR", "assistant")))


def material(i: str, space: str | None, side: Any) -> MaterialAssignment:
    return MaterialAssignment(id=i, existence=Meta(**meta()), wall_id="h2_1", side=side, space_id=space,
                              material_ref=Sourced[str](value="paint:red", **meta()))


def test_materials_cover_both_halves() -> None:
    history = base()
    for m in (material("m1", "s2_1", "left"), material("m2", None, "right")):
        history = commit(history, AddElement(element=m, level_id="L1", **user(history)))
    history = split(history)
    found = {m.id: (m.wall_id, m.side, m.space_id) for m in history.head.snapshot.levels[0].materials}
    assert found == {"m1": ("h2_1.a", "left", "s2_1"), "h2_1.b:m1": ("h2_1.b", "left", "s2_1"),
                     "m2": ("h2_1.a", "right", None), "h2_1.b:m2": ("h2_1.b", "right", None)}


def measured(i: str, first: Any, second: Any, value: int) -> Measurement:
    return distance(i, "x", "y", value).model_copy(update={"first": first, "second": second})


def test_measurements() -> None:
    history = base()
    face = measured("flaeche", WallSideRef(wall_id="h2_1", side="right"), WallSideRef(wall_id="h2_0", side="left"), 2900)
    kante = measured("kante", OpeningEdgeRef(opening_id="o_h2_1", edge="start"), NodeRef(node_id="n2_1"),
                     get(history, "o_h2_1").offset.value)
    for m in (face, kante):
        history = commit(history, AddElement(element=m, level_id="L1", **user(history)))
    after = split(history)
    assert get(after, "flaeche").first.wall_id in ("h2_1.a", "h2_1.b") and get(after, "flaeche").status == "active"
    assert get(after, "kante") == get(history, "kante")
    # liegt die Tür danach auf dem anderen Teil, hat das Mass zur alten Ecke keine Wand mehr: nur mit Bestätigung
    with pytest.raises(OperationRejected) as error:
        split(history, at=(6200, 3100))
    assert [v.invariant for v in error.value.violations] == [7]
    after = split(history, at=(6200, 3100), confirm_supersede=True)
    assert (get(after, "kante").status, get(after, "flaeche").status) == ("superseded", "active")


# Löschsperre

def test_earlier_marks_follow_the_wall() -> None:
    history = split(without("o_h2_1"))
    (mark,) = history.head.snapshot.deletions
    assert mark.placement is not None and mark.placement.walls == ("h2_1.a",)
    offset = get(base(), "o_h2_1").offset.value
    history, _ = run(history, [door("d", "h2_1.a", offset + 800)])
    assert "d" in raised(history) and "same_host" in raised(history)["d"].reasons
    # über der Teilung: die Lage steht fest im Vermerk
    history = split(without("o_h2_1"), at=(7000, 3100))
    assert history.head.snapshot.deletions[0].placement.walls == ("h2_1",)  # type: ignore[union-attr]
    history, _ = run(history, [door("d", "h2_1.b", 0)])
    assert "d" in raised(history)


@pytest.mark.parametrize("both", [False, True])
@pytest.mark.parametrize("scale", ["calibrated", "uncalibrated"])
@pytest.mark.parametrize("place", [shifted(0, 0), shifted(50_000, 0), rotated(30, 9000)], ids=["gleich", "versetzt", "gedreht"])
def test_deleting_after_splitting_protects_like_deleting(place: Any, scale: str, both: bool) -> None:
    history = split(delete(base(), "s2_0", "s2_1", "o_h2_1"), at=(8100, 3100))
    history = delete(history, "h2_1.a", *(["h2_1.b"] if both else []))
    size = scaled(40) if scale == "uncalibrated" else shifted(0, 0)
    parts = plan("r", lambda x, y: size(*place(x, y)), None, size=40 if scale == "uncalibrated" else 100)
    history, done = run(history, [p for k, p in parts.items() if not k.startswith(("s", "o_h2_1"))], "L9",
                        storey("L9", 1, scale), scale=scale)
    named = {u.deletion_id.split(":")[1]: u.candidates for u in unchecked_deletions(history, done)}
    assert "rh2_1" in raised(history) or named.get("h2_1.a") == ("rh2_1",)


@pytest.mark.parametrize("scale", ["calibrated", "uncalibrated"])
@pytest.mark.parametrize("left", [100, 300, 370])
@pytest.mark.parametrize("cut", [False, True], ids=["ganz", "Ausschnitt"])
@pytest.mark.parametrize("place", [shifted(0, 0), shifted(50_000, 700), rotated(30, 9000), rotated(200, 0, 4000)],
                         ids=["gleich", "versetzt", "gedreht", "kopfüber"])
def test_short_rest_is_not_hidden_by_the_long_half(place: Any, cut: bool, left: int, scale: str) -> None:
    """Security N-1: die ganze Wand gleicht der verbliebenen Hälfte, überdeckt aber auch die gelöschte Stelle."""
    whole = delete(base(), "s2_0", "s2_1", "o_h2_1")
    history = delete(split(whole, at=(9800 - left, 3100)), "h2_1.b")
    percent = 100 if scale == "calibrated" else 40
    size = scaled(percent)
    parts = plan("r", lambda x, y: size(*place(x, y)), None, size=percent)
    del parts["o_h2_1"]
    if cut:
        nodes = {p.id for k, p in parts.items() if k[0] == "n" and k[1] != "0"}
        walls = {p.id for p in parts.values() if p.type == "wall" and {p.start_node, p.end_node} <= nodes}
        parts = {k: p for k, p in parts.items() if p.id in nodes | walls or getattr(p, "host_wall", "") in walls}
    new = [p for k, p in parts.items() if k[0] != "s"]
    history, done = run(history, new, "L9", storey("L9", 1, scale), scale=scale)

    def named(hints: Any) -> bool:
        return "rh2_1" in raised(history) or any(
            u.deletion_id.split(":")[1] == "h2_1.b" and (not u.candidates or "rh2_1" in u.candidates) for u in hints)
    assert named(unchecked_deletions(history, done))
    if scale == "uncalibrated":
        history, hints = commit_checked(history, CalibrateScale(
            level_id="L9", measurement_id="mm", first=NodeRef(node_id="rn1_0"), second=NodeRef(node_id="rn4_0"),
            value=9200, **user(history)))
        assert named(hints)


@pytest.mark.parametrize("scale", ["calibrated", "uncalibrated"])
def test_same_plan_without_the_rest_gives_no_hint(scale: str) -> None:
    whole = delete(base(), "s2_0", "s2_1", "o_h2_1")
    history = delete(split(whole, at=(9500, 3100)), "h2_1.b")
    percent = 100 if scale == "calibrated" else 40
    size = scaled(percent, 7000)
    parts = plan("r", size, None, size=percent)
    del parts["o_h2_1"]
    parts["neu"] = node("rneu", *size(9500, 3100))
    parts["h2_1"] = parts["h2_1"].model_copy(update={"end_node": "rneu"})
    order = sorted((p for k, p in parts.items() if k[0] != "s"), key=lambda p: ("node", "wall", "opening").index(p.type))
    history, done = run(history, order, "L9", storey("L9", 1, scale), scale=scale)
    assert "rh2_1" not in raised(history) and all(
        "rh2_1" not in u.candidates for u in unchecked_deletions(history, done))


def test_open_question_about_the_wall_goes_to_both_halves() -> None:
    """Die Wand ist womöglich etwas Gelöschtes: Teilen darf die Frage nicht erledigen."""
    history = without("s2_0", "s2_1", "o_h2_1", "h2_1")
    drawing = [node("p", 0, 0), node("q", 3700, 0), Wall.model_validate({**dict(get(base(), "h2_1")), "id": "w",
               "start_node": "p", "end_node": "q"})]
    history, _ = run(history, drawing, "L9", storey("L9", 1, "uncalibrated"), scale="uncalibrated")
    if "w" not in ids(history):
        pytest.skip("schon bei der Übernahme erkannt")
    level = history.head.snapshot.levels[1]
    mark = next(d for d in history.head.snapshot.deletions if d.element_id == "h2_1")
    state = operations._conflict(history.head.snapshot, operations.Run(), kind="existence", element_id="w",
                                 element_type="wall", level_id="L9", existing_element=level.walls[0],
                                 deletion_id=mark.id, certainty="uncertain", reasons=("moved",))
    op = SplitWall(wall_id="w", node_id="m", position=Point(x=1500, y=0), new_wall_ids=("w1", "w2"), **user(history))
    after = apply_operation(state, op)
    assert {(c.element_id, c.existing_element and c.existing_element.id, c.deletion_id, c.status) for c in after.conflicts
            } == {("w1", "w1", mark.id, "open"), ("w2", "w2", mark.id, "open")}
    for c in after.conflicts:
        after = apply_operation(after, operations.ResolveConflict(conflict_id=c.id, choice="take_proposed", **user(history)))
    assert not after.levels[1].walls and all(map(after.is_retired, ("w", "w1", "w2")))


def test_conflicts_about_parts_stay_answerable(monkeypatch: pytest.MonkeyPatch) -> None:
    def propose(history: History, element_id: str, field: str, value: Any) -> History:
        op = SetAttribute(element_id=element_id, field=field, value=value, meta=Meta(**meta()), author="pipeline",
                          base_revision=history.head.id, at=AT)
        from immo_model import Proposal, accept_proposal
        return accept_proposal(history, Proposal(id="p", base_revision=history.head.id, author="pipeline",
                                                 operations=(op,), scale="calibrated"),
                               user_id="u1", base_revision=history.head.id)[0]
    start = get(base(), "o_h2_1").offset.value
    for limit in (1000, 0):  # im Stand und ausgelagert
        monkeypatch.setattr(operations, "MAX_CONFLICTS", limit)
        history = propose(propose(base(), "o_h2_1", "offset", start + 300), "h2_1", "thickness", 300)
        assert len(all_conflicts(history)) == 2 and len(history.head.snapshot.conflicts) == min(limit, 2)
        history = split(history, at=(6200, 3100))
        open_ = {c.element_id: c for c in all_conflicts(history).values() if c.status == "open"}
        assert open_.keys() == {"o_h2_1", "h2_1.a", "h2_1.b"}
        monkeypatch.undo()
        for c in open_.values():
            history = commit(history, operations.ResolveConflict(conflict_id=c.id, choice="take_proposed", **user(history)))
        assert get(history, "o_h2_1").offset.value == start - 100 + 300
        assert {get(history, f"h2_1.{x}").thickness.value for x in "ab"} == {300}


def test_refound_door_can_still_be_accepted() -> None:
    offset = get(base(), "o_h2_1").offset.value
    history, _ = run(without("o_h2_1"), [door("d", "h2_1", offset)])
    history = resolve(split(history, at=(6200, 3100)), "d", "take_proposed")
    assert spot(history, "d") == spot(base(), "o_h2_1") and get(history, "d").host_wall == "h2_1.b"


def test_splitting_leaves_no_hints() -> None:
    history = split(split(draft("calibrated")), "v1_1", (3700, 6000), "n")
    assert history.head.snapshot.deletions == ()
    history = drop(history, confirm_supersede=True)
    history, done = run(history, list(plan("r", source=None).values()), "L9", storey("L9", 0))
    assert done.status == "accepted" and not raised(history) and unchecked_deletions(history, done) == ()


@settings(max_examples=150)
@given(st.integers(0, 359), st.integers(1, 99), st.integers(-6, 6), st.integers(0, 2))
def test_any_wall_at_any_place(degrees: int, percent: int, beside: int, times: int) -> None:
    """Gedrehter Plan: Rundung verschiebt höchstens um 2 mm, sonst Abweisung mit Grund."""
    from immo_model import new_history
    history, done = run(new_history("b", "x"), list(plan("", rotated(degrees), None).values()), new_level=storey("L1", 0))
    if done.status != "accepted":
        return
    for wall in ("h2_1", "h2_1.a", "v2_1")[:times + 1]:
        if find(history.head.snapshot, wall) is None:
            continue
        lv = history.head.snapshot.levels[0]
        a, b = (complex(*p) for p in Index(lv).axis(Index(lv).walls[wall]))
        p = a + (b - a) * percent / 100 + (b - a) / abs(b - a) * 1j * beside
        before, sizes = {o.id: spot(history, o.id) for o in lv.openings}, areas(history)
        try:
            history = split(history, wall, (round(p.real), round(p.imag)), f"k{wall}")
        except OperationRejected as error:
            assert ("Öffnung" in error.reason or "nicht auf der Wandachse" in error.reason and (
                        abs(beside) >= 5 or abs(b - a) < 200)
                    or "ist ein Ende" in error.reason and abs(b - a) < 100), error.reason
            continue
        assert violations(history.head.snapshot) == [] and history.head.snapshot.deletions == ()
        assert all(abs(complex(*spot(history, i)) - complex(*at)) <= 2 for i, at in before.items())
        assert all(abs(size - sizes[i]) <= 2 * 2 * 20_000 for i, size in areas(history).items())


def test_calibrating_after_splitting() -> None:
    history = split(draft())
    history, hints = commit_checked(history, CalibrateScale(
        level_id="L1", measurement_id="mm", first=NodeRef(node_id="n0_0"), second=NodeRef(node_id="n1_0"), value=3700,
        **user(history)))
    assert hints == ()
