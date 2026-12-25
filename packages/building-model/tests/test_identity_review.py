"""Regressionen aus Architektur- und Security-Prüfung zu P1-002."""

import json
from typing import Any

import pytest

from immo_model import (
    AddElement, DeleteElement, History, Meta, MoveNode, NodeRef, OperationRejected, Point, Proposal, ResolveConflict,
    SetAttribute, Slab, Sourced, Stair, accept_proposal, all_conflicts, commit, list_conflicts, new_history, restore,
    undo,
)
from immo_model import tolerances as lim
from immo_model.model import BoundarySegment, Outline, PosMm, SlabKind, WallSideRef
from plan import from_source, jitter, plan, rotated, run, shifted, storey, turned
from support import AT, USER, distance, meta, node, opening, stem, wall
from test_identity import base, calibrate, delete, door, free, ids, many, raised, resolve, user, without


def slab(i: str, x: int, w: int, d: int) -> Slab:
    ring = tuple(Point(x=a, y=b) for a, b in ((x, 0), (x + w, 0), (x + w, d), (x, d)))
    return Slab(id=i, existence=Meta(**meta()), kind=Sourced[SlabKind](value="floor", **meta()),
                outline=Sourced[Outline](value=ring, **meta()), thickness=Sourced[PosMm](value=200, **meta()))


# Hoch: gleiche Etage, anderer Ursprung

@pytest.mark.parametrize("victims", [("o_h2_1",), ("s2_0", "s2_1", "o_h2_1", "h2_1")], ids=["Tür", "Wand"])
@pytest.mark.parametrize("place", [shifted(0, 620), shifted(300, -3000), shifted(50_000, -20_000),
                                   turned(90_000, 4000), jitter(4, 50, shifted(20_000, 0))])
@pytest.mark.parametrize("batches", [1, 2])
def test_displaced_rerun_on_the_same_level(victims: tuple[str, ...], place: Any, batches: int) -> None:
    history = without(*victims)
    parts = [p for p in plan("r", place, "photo").values() if p.type != "space"]
    split = [parts] if batches == 1 else [[p for p in parts if p.type != "opening"],
                                          [p for p in parts if p.type == "opening"]]
    for batch in split:
        history, _ = run(history, batch)
    victim = "r" + victims[-1]
    assert victim not in ids(history) and "r" + victims[0] not in ids(history)
    found = raised(history)
    assert found[victim].deletion_id and len(found) <= 3 * len(victims)
    assert sum(i.startswith("ro_") for i in ids(history)) >= 20


# Hoch: keine Sperre allein über den Typ

def test_slab_without_surroundings_is_not_a_type_lock() -> None:
    history, _ = run(base(), [slab("boden", 0, 12_900, 9000)])
    history = delete(history, "boden")
    history, _ = run(history, [slab("gleich", 40_000, 6450, 4500), slab("anders", 40_000, 3000, 9000)], "L9",
                     storey("L9", 1, "uncalibrated"), scale="uncalibrated")
    assert "gleich" in raised(history) and "anders" in ids(history)


# Massstab

def test_run_that_ignores_a_new_calibration() -> None:
    history = calibrate(without("o_h2_1"), "c", 7400)
    history, _ = run(history, list(plan("r", shifted(60_000, 0), "photo").values()), "L9", storey("L9", 1))
    assert "ro_h2_1" not in ids(history) and len(raised(history)) <= 3


def test_new_level_from_a_proposal_older_than_the_calibration_is_blocked() -> None:
    history = without("o_h2_1")
    old = history.head.id
    history = calibrate(history, "c", 7400)
    history, done = run(history, [node("z", 0, 0)], "L9", storey("L9", 1), base=old)
    assert [o.result for o in done.outcomes][0] == "scale_blocked" and "z" not in ids(history)


# Nicht Übernommenes darf nur sperren, nie freigeben

@pytest.mark.parametrize("how", ["abgewählt", "abgewiesen"])
def test_bait_that_is_not_taken_over_does_not_free(how: str) -> None:
    history = without("o_h2_1")
    parts = plan("r", shifted(50_000, 0), "photo")
    target = parts["o_h2_1"]
    x, y = 56_100 + target.offset.value + 450, 3100
    bait = [node(f"k{i}", x + 260 + 90 * (i % 4), y + 260 + 90 * (i // 4)) for i in range(16)]
    if how == "abgewiesen":
        bait = [from_source(b, "unbekannt") for b in bait]
    who: dict[str, Any] = {"author": "pipeline", "base_revision": history.head.id, "at": AT}
    ops = (AddElement(element=storey("L9", 1), **who),
           *(AddElement(element=p, level_id="L9", **who) for p in (*bait, *parts.values())))
    chosen = tuple(k for k in range(len(ops)) if how == "abgewiesen" or not 1 <= k <= 16)
    history, _ = accept_proposal(history, Proposal(id="p", base_revision=history.head.id, author="pipeline",
                                                   operations=ops, scale="calibrated"),
                                 user_id="u1", base_revision=history.head.id, selected=chosen)
    assert "ro_h2_1" not in ids(history)


def test_unresolvable_helper_wall_does_not_free_a_node() -> None:
    history = without("s2_0", "s2_1", "o_h2_1", "h2_1", "s1_0", "s1_1", "o_h1_1", "h1_1", "o_v2_0", "v2_0", "o_v2_1",
                      "v2_1", "n2_1")
    history, _ = run(history, [from_source(node("k", 6100, 3100), "photo"), wall("hilf", "k", "gibtsnicht")])
    assert "k" not in ids(history)


# Sichtungen

def test_full_mark_still_keeps_the_latest_position() -> None:
    history = without("o_h2_1", "s2_0", "s2_1")
    for k in range(lim.MAX_SIGHTINGS + 2):
        history, _ = run(history, [door(f"x{k}", "h2_1", 0 + 270 * k)])
        history = resolve(history, f"x{k}", "keep_existing")
    for i, x in (("n2_1", 6100), ("n3_1", 9800)):
        history = commit(history, MoveNode(node_id=i, position=Point(x=x, y=5000), **user(history)))
    history = delete(history, "h2_1")
    mark = next(d for d in history.head.snapshot.deletions if d.element_id == "o_h2_1")
    assert len(mark.sightings) == lim.MAX_SIGHTINGS
    assert mark.sightings[0].geometry[0].y == 3100 and mark.sightings[-1].geometry[0].y == 5000


def test_deleting_the_rest_of_a_room_adds_no_partial_sighting() -> None:
    history = without("s0_0", "o_h0_0", "h0_0", "o_v0_0", "v0_0", "n0_0")
    mark = next(d for d in history.head.snapshot.deletions if d.element_id == "s0_0")
    assert len(mark.sightings) == 1


# Vermerk-IDs

def test_mark_ids_are_never_reused() -> None:
    history = without("o_h2_1")
    history, _ = run(history, [door("neu", "h2_1", 500)])
    history = resolve(history, "neu", "keep_existing")
    first = history.head.snapshot.deletions[0].id
    history = restore(history, base().head.id, base_revision=history.head.id, user_id="u1", at=AT)
    history = delete(history, "o_h2_1")
    assert history.head.snapshot.deletions[0].id != first
    history, done = run(history, [door("neu2", "h2_1", 500)])
    assert done.outcomes[0].result == "conflict"


# Konflikte

def test_oversized_proposals_are_refused_and_every_stored_conflict_is_resolvable() -> None:
    history = base()
    seg = BoundarySegment(wall_id="h0_0", side="left", from_node="n0_0", to_node="n1_0")
    who: dict[str, Any] = {"author": "pipeline", "base_revision": history.head.id, "at": AT}
    big = SetAttribute(element_id="s0_0", field="boundary", value=((seg,) * 200,) * 4, meta=Meta(**meta()), **who)
    history, done = accept_proposal(history, Proposal(id="p", base_revision=history.head.id, author="pipeline",
                                                      operations=(big,), scale="calibrated"),
                                    user_id="u1", base_revision=history.head.id)
    assert done.outcomes[0].result == "rejected" and all_conflicts(history) == {}
    with pytest.raises(ValueError, match="Punkte"):
        Proposal(id="p", base_revision="x", author="pipeline", operations=(big,) * 20, scale="calibrated")


def test_undone_rejection_is_open_again() -> None:
    history = without("o_h2_1")
    start = history.head.id
    history, _ = run(history, [door("neu", "h2_1", 500)])
    history = resolve(history, "neu", "keep_existing")
    history = restore(history, start, base_revision=history.head.id, user_id="u1", at=AT)
    (conflict,) = list_conflicts(history, status="open")
    history = commit(history, ResolveConflict(conflict_id=conflict.id, choice="take_proposed", **user(history)))
    assert "neu" in ids(history)
    for _ in range(2):
        history = undo(history, base_revision=history.head.id, user_id="u1", at=AT)
    assert list_conflicts(history, status="open") == ()


def test_resolved_conflicts_make_room_and_are_not_asked_again() -> None:
    history, _ = many(base(), lim.MAX_CONFLICTS)
    cid = min(c.id for c in history.head.snapshot.conflicts)
    history = commit(history, ResolveConflict(conflict_id=cid, choice="keep_existing", **user(history)))
    history, _ = many(history, 1, "e", 5000)
    assert len(history.head.snapshot.conflicts) == lim.MAX_CONFLICTS
    assert [c.id for c in history.head.conflicts] == [cid]
    history, done = many(history, lim.MAX_CONFLICTS)
    assert {o.result for o in done.outcomes} == {"known_conflict"}
    assert len(list_conflicts(history, status="resolved")) == 1


def test_sighting_of_another_type_keeps_its_type() -> None:
    history, _ = run(base(), [free("k", 1000, 1000, 1600, 200)])
    history = delete(history, "k")
    parts = [node("a", 1000, 1100), node("b", 2600, 1100), wall("neu", "a", "b")]
    history, _ = run(history, parts)
    history = resolve(history, "neu", "keep_existing")
    assert [s.element_type for s in history.head.snapshot.deletions[0].sightings] == ["fixed_element", "wall"]


def test_comparison_budget_locks_instead_of_freeing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("immo_model.identity.MAX_COMPARISONS", 0)
    parts = plan("r", shifted(50_000, 0), "photo")
    history, done = run(without("o_h2_1"), list(parts.values()), "L9", storey("L9", 1))
    door_outcome = done.outcomes[1 + list(parts).index("o_h2_1")]
    assert door_outcome.result == "rejected" and "Vergleich" in str(door_outcome.reason)
    assert "ro_h2_1" not in ids(history) and "rn2_1" in ids(history)


def test_symmetric_room_does_not_ask_about_the_opposite_wall() -> None:
    history, _ = run(new_history("b", "x"), [
        *(node(i, x, y) for i, x, y in (("a", 0, 0), ("b", 4000, 0), ("c", 4000, 3000), ("d", 0, 3000))),
        wall("unten", "a", "b"), wall("oben", "c", "d"), opening("tuer", "unten", 2000, 900)], new_level=storey("L1", 0))
    history, done = run(delete(history, "tuer"), [opening("neu", "oben", 2000, 900)])
    assert done.status == "accepted" and "neu" in ids(history)


# QA: schiefe Drehung, kleine Grundrisse, Platten und Räume

ANGLES = (3, 7, 30, 45, 135, 200, 291)


def outline_slab(i: str, place: Any, corners: tuple[tuple[int, int], ...]) -> Slab:
    ring = tuple(Point(x=a, y=b) for a, b in (place(x, y) for x, y in corners))
    return Slab(id=i, existence=Meta(**meta()), kind=Sourced[SlabKind](value="floor", **meta()),
                outline=Sourced[Outline](value=ring, **meta()), thickness=Sourced[PosMm](value=200, **meta()))


SHAPES = {"Rechteck": ((0, 0), (12_900, 0), (12_900, 9000), (0, 9000)),
          "L-Form": ((0, 0), (12_900, 0), (12_900, 3100), (6100, 3100), (6100, 9000), (0, 9000)),
          # hier sind mehrere kleinste Rechtecke gleich gross
          "Dreieck": ((0, 0), (6000, 0), (0, 4000)), "spitzes Dreieck": ((0, 0), (6000, 0), (2500, 5000)),
          "Raute": ((0, 0), (6000, 500), (6500, 6500), (500, 6000))}


@pytest.mark.parametrize("degrees", ANGLES)
@pytest.mark.parametrize("shape", SHAPES.values(), ids=SHAPES.keys())
@pytest.mark.parametrize("target,scale", [("L1", 100), ("L9", 100), ("L9", 40)])
def test_slab_returns_at_an_angle(degrees: int, shape: Any, target: str, scale: int) -> None:
    status = "calibrated" if scale == 100 else "uncalibrated"
    history, _ = run(base(), [outline_slab("boden", shifted(0, 0), shape)])
    history = delete(history, "boden")
    place = jitter(degrees, 30 * scale // 100, rotated(degrees, 50_000, 9000))
    small = tuple((x * scale // 100, y * scale // 100) for x, y in shape)
    history, _ = run(history, [outline_slab("neu", place, small)], target,
                     None if target == "L1" else storey("L9", 1, status), scale=status)
    assert "neu" not in ids(history) and stem(raised(history)["neu"]) == "del:boden"


@pytest.mark.parametrize("degrees", ANGLES)
@pytest.mark.parametrize("xs,ys", [([0, 5200], [0, 3900]), ([0, 3700, 6100], [0, 3100]),
                                   ([0, 3700, 6100, 9800, 12_900], [0, 3100, 7300, 9000])])
@pytest.mark.parametrize("target", ["L1", "L9"])
@pytest.mark.parametrize("victim", ["s0_0", "o_h0_0", "h0_0"])
def test_small_and_large_plans_return_at_an_angle(degrees: int, xs: list[int], ys: list[int], target: str,
                                                  victim: str) -> None:
    history, done = run(new_history("b", "x"), list(plan(xs=xs, ys=ys, source=None).values()),
                        new_level=storey("L1", 0))
    assert done.status == "accepted"
    history = delete(history, *(("s0_0", "o_h0_0", "h0_0") if victim == "h0_0" else (victim,)))
    parts = plan("r", jitter(degrees, 20, rotated(degrees, 50_000, 9000)), None, xs=xs, ys=ys)
    history, _ = run(history, list(parts.values()), target, None if target == "L1" else storey("L9", 1))
    assert "r" + victim not in ids(history) and "r" + victim in raised(history)


def test_accepting_again_after_undo() -> None:
    history, _ = run(without("o_h2_1"), [door("neu", "h2_1", 500)])
    cid = raised(history)["neu"].id
    for _ in range(2):
        history = commit(history, ResolveConflict(conflict_id=cid, choice="take_proposed", **user(history)))
        assert "neu" in ids(history)
        history = undo(history, base_revision=history.head.id, user_id="u1", at=AT)
        assert "neu" not in ids(history) and len(list_conflicts(history, status="open")) == 1


def test_every_comparison_counts_towards_the_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    # Türen anderer Breite an anderer Wand: billig verworfen, aber nicht kostenlos
    monkeypatch.setattr("immo_model.identity.MAX_COMPARISONS", 50)
    history = delete(base(), "o_h2_1", "o_h1_1", "o_h0_0", "o_h3_1", "o_h0_1")
    history, done = run(history, [door("neu", "v0_1", 100, 200)])
    assert done.outcomes[0].result == "rejected" and "neu" not in ids(history)


@pytest.mark.parametrize("degrees", range(0, 360, 24))
@pytest.mark.parametrize("target", ["L1", "L9"])
def test_warped_rooms_return_at_an_angle(degrees: int, target: str) -> None:
    def warp(x: int, y: int) -> tuple[int, int]:
        return x + (x * 7 + y * 13) % 1301 - 650, y + (x * 11 + y * 5) % 1201 - 600

    turn = rotated(degrees, 50_000, 9000)
    history, done = run(new_history("b", "x"), [p for p in plan(place=warp, source=None).values()
                                                if p.type != "opening"], new_level=storey("L1", 0))
    assert done.status == "accepted"
    history = delete(history, "s1_1", "s0_0")
    parts = [p for p in plan("r", lambda x, y: turn(*warp(x, y)), None).values() if p.type != "opening"]
    history, _ = run(history, parts, target, None if target == "L1" else storey("L9", 1))
    assert {"rs1_1", "rs0_0"} <= raised(history).keys() and not {"rs1_1", "rs0_0"} & ids(history)


def test_a_complete_match_is_not_outvoted_by_a_place_with_more_nodes() -> None:
    # Ein-Raum-Grundriss: der Vermerk kennt vier Knoten; der erste Lauf legt weitere vier darüber
    corners = (("a", 546, 158), ("b", 4224, 427), ("c", 4709, 5269), ("d", -9, 5856))

    def parts(tag: str, degrees: int, jit: int) -> list[Any]:
        place = jitter(degrees, jit, rotated(degrees))
        nodes = [node(tag + i, *place(x, y)) for i, x, y in corners]
        sides = [(tag + p[0], tag + q[0]) for p, q in zip(corners, (*corners[1:], corners[0]))]
        return [*nodes, *(wall(f"{tag}w{k}", p, q) for k, (p, q) in enumerate(sides)),
                *(opening(f"{tag}o{k}", f"{tag}w{k}", 410 + 110 * k, 900) for k in range(4))]

    for first in range(0, 360, 20):
        history, _ = run(new_history("b", "x"), parts("", 0, 1), new_level=storey("L1", 0))
        history = delete(history, "o3")
        for tag, degrees in (("p", first), ("q", first + 47)):
            history, _ = run(history, parts(tag, degrees, 20))
        assert not {"po3", "qo3"} & ids(history), first


@pytest.mark.parametrize("degrees", ANGLES)
def test_measurement_to_a_wall_returns_at_an_angle(degrees: int) -> None:
    def parts(tag: str, place: Any) -> list[Any]:
        return [node(f"{tag}a", *place(0, 0)), node(f"{tag}b", *place(5000, 0)), node(f"{tag}c", *place(1500, 2400)),
                wall(f"{tag}w", f"{tag}a", f"{tag}b"),
                distance(f"{tag}m", f"{tag}a", f"{tag}c", 2400).model_copy(update={
                    "first": NodeRef(node_id=f"{tag}c"), "second": WallSideRef(wall_id=f"{tag}w", side="left")})]

    history, _ = run(new_history("b", "x"), parts("", shifted(0, 0)), new_level=storey("L1", 0, "uncalibrated"),
                     scale="uncalibrated")
    history = delete(history, "m")
    history, _ = run(history, parts("r", rotated(degrees, 50_000, 9000)), "L9", storey("L9", 1, "uncalibrated"),
                     scale="uncalibrated")
    assert "rm" in raised(history)


def test_huge_outline_stays_deletable() -> None:
    far = 9_999_000
    history, _ = run(base(), [outline_slab("riese", shifted(0, 0), ((-far, -far), (far, -far), (far, far)))])
    assert "riese" not in ids(delete(history, "riese"))


def test_retired_id_is_not_reused_for_another_element() -> None:
    history, _ = run(without("o_h2_1"), [door("x", "h2_1", 500)])
    cid, before = raised(history)["x"].id, history.head.id
    history = commit(history, AddElement(element=node("x", 40_000, 0), level_id="L1", **user(history)))
    history = restore(history, before, base_revision=history.head.id, user_id="u1", at=AT)
    with pytest.raises(OperationRejected, match="vergeben"):
        commit(history, ResolveConflict(conflict_id=cid, choice="take_proposed", **user(history)))


# Typwechsel zwischen Strecke und Fläche, auch bei gedrungenen Elementen

def stair(i: str, x: int, y: int, w: int, d: int) -> Stair:
    ring = tuple(Point(x=a, y=b) for a, b in ((x, y), (x + w, y), (x + w, y + d), (x, y + d)))
    return Stair(id=i, existence=Meta(**meta()), from_level="L1", to_level="OG",
                 outline=Sourced[Outline](value=ring, **meta()))


@pytest.mark.parametrize("w,d", [(300, 300), (900, 200), (900, 600), (1200, 600), (900, 900), (1600, 700), (3000, 1000)])
@pytest.mark.parametrize("kind", [free, stair])
@pytest.mark.parametrize("back", [False, True])
@pytest.mark.parametrize("degrees", [None, 0, 33])
def test_type_change_of_compact_elements(w: int, d: int, kind: Any, back: bool, degrees: int | None) -> None:
    place = shifted(0, 0) if degrees is None else rotated(degrees, 50_000, 9000)
    x, y = 1000, 1000

    def area(tag: str, at: Any) -> list[Any]:
        ring = tuple(Point(x=a, y=b) for a, b in (
            at(*q) for q in ((x, y), (x + w, y), (x + w, y + d), (x, y + d))))
        item = kind(tag, x, y, w, d)
        return [item.model_copy(update={"outline": item.outline.model_copy(update={"value": ring})})]

    def line(tag: str, at: Any) -> list[Any]:
        return [node(f"{tag}a", *at(x, y + d // 2)), node(f"{tag}b", *at(x + w, y + d // 2)),
                wall(tag, f"{tag}a", f"{tag}b")]

    old, new = (line, area) if back else (area, line)
    history, _ = run(base(), [], new_level=storey("OG", 1))
    history, _ = run(history, old("alt", shifted(0, 0)))
    assert "alt" in ids(history)
    history = delete(history, "alt", *(("alta", "altb") if back else ()))
    # versetzt erkennt der Lauf den Grundriss mit; auf derselben Stelle genügt das Element
    context = [] if degrees is None else [p for p in plan("r", place, None).values() if p.type in ("node", "wall")]
    history, _ = run(history, [*context, *new("neu", place)], "L1" if degrees is None else "L9",
                     None if degrees is None else storey("L9", 2))
    assert "neu" not in ids(history) and "other_type" in raised(history)["neu"].reasons


def test_type_change_needs_a_similar_length() -> None:
    history, _ = run(base(), [free("k", 1000, 1000, 900, 600)])
    history = delete(history, "k")
    history, _ = run(history, [node("a", 200, 1300), node("b", 2700, 1300), wall("neu", "a", "b")])
    assert "neu" in ids(history)


@pytest.mark.parametrize("move,reason", [(499, "same_place"), (500, "same_place"), (501, "moved")])
def test_exact_limit_of_the_same_place(move: int, reason: str) -> None:
    history, _ = run(base(), [free("k", 1000, 1000, 900, 600)])
    history, _ = run(delete(history, "k"), [free("neu", 1000 + move, 1000, 900, 600)])
    conflict = raised(history)["neu"]
    assert reason in conflict.reasons


def test_id_of_an_undone_acceptance_stays_reserved() -> None:
    history, _ = run(without("o_h2_1"), [door("neu", "h2_1", 500)])
    history = resolve(history, "neu", "take_proposed")
    history = undo(history, base_revision=history.head.id, user_id="u1", at=AT)
    history, done = run(history, [node("neu", 40_000, 0)])
    assert done.outcomes[0].result == "rejected"
    assert "neu" in ids(resolve(history, "neu", "take_proposed"))
