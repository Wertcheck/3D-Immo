"""Wiedererkennung über Läufe: gelöscht bleibt gelöscht, Neues bleibt möglich, Konflikte bleiben begrenzt."""

import random
from functools import cache
from typing import Any

import pytest

from immo_model import (
    CalibrateScale, DeleteElement, FixedElement, History, Meta, MoveNode, NodeRef, OperationRejected, Point,
    ResolveConflict, SetAttribute, Slab, Sourced, all_conflicts, commit, conflict_summary, find, from_json,
    list_conflicts, restore, to_canonical_json, undo,
)
from immo_model import tolerances as lim
from immo_model.model import Conflict, FixedKind, Mm, Outline, PosMm, SlabKind
from plan import from_source, house, jitter, plan, run, scaled, shifted, storey, turned
from support import AT, USER, meta, node, opening, stem, wall


def user(history: History, **extra: Any) -> dict[str, Any]:
    return {**USER, "base_revision": history.head.id, **extra}


def delete(history: History, *ids: str) -> History:
    for i in ids:
        history = commit(history, DeleteElement(element_id=i, **user(history)))
    return history


base = cache(house)


@cache
def without(*ids: str) -> History:
    return delete(base(), *ids)


def ids(history: History) -> set[str]:
    return {x.id for lv in history.head.snapshot.levels for x in lv.items()}


def raised(history: History) -> dict[str, Conflict]:
    return {c.element_id: c for c in history.head.snapshot.conflicts}


def resolve(history: History, element_id: str, choice: str) -> History:
    return commit(history, ResolveConflict.model_validate(
        {"conflict_id": raised(history)[element_id].id, "choice": choice, **user(history)}))


def door(i: str, host: str, offset: int, width: int = 900, source: str | None = "photo") -> Any:
    return from_source(opening(i, host, offset, width), source)


# 1-3: neue ID, kleiner und grosser Versatz auf derselben Etage

@pytest.mark.parametrize("move,certainty,reason", [
    (0, "likely", "same_place"), (400, "likely", "same_place"), (900, "uncertain", "moved"),
    (1700, "uncertain", "moved")])
@pytest.mark.parametrize("source", ["plan", "photo", None])
def test_same_door_with_new_id_and_offset(move: int, certainty: str, reason: str, source: str | None) -> None:
    history = without("o_h2_1")
    old = find(base().head.snapshot, "o_h2_1")
    assert old is not None
    offset = old[1].offset.value  # type: ignore[union-attr]
    history, done = run(history, [door("neu", "h2_1", offset + move, source=source)])
    conflict = raised(history)["neu"]
    assert "neu" not in ids(history) and done.outcomes[0].conflict_id == conflict.id
    assert (stem(conflict), conflict.certainty) == ("del:o_h2_1", certainty) and reason in conflict.reasons


def free(i: str, x: int, y: int, w: int = 1600, d: int = 700, kind: str = "kitchen", source: str = "photo") -> Any:
    outline = tuple(Point(x=a, y=b) for a, b in ((x, y), (x + w, y), (x + w, y + d), (x, y + d)))
    return from_source(FixedElement(
        id=i, existence=Meta(**meta()), kind=Sourced[FixedKind].model_validate({"value": kind, **meta()}),
        outline=Sourced[Outline](value=outline, **meta()), height=Sourced[PosMm](value=900, **meta()),
        base_height=Sourced[Mm](value=0, **meta())), source)


@pytest.mark.parametrize("x,y,locked", [(1000, 1000, True), (1300, 1000, True), (1900, 1800, True), (11_000, 7700, False)])
def test_free_standing_element(x: int, y: int, locked: bool) -> None:
    history, _ = run(base(), [free("k", 1000, 1000)])
    history, _ = run(delete(history, "k"), [free("neu", x, y)])
    assert ("neu" in raised(history)) is locked and ("neu" in ids(history)) is not locked


# 4, 5, 11: ganzer Grundriss erneut erkannt, anderer Ursprung, gedreht, ungenau, auf anderer Etage, andere Quelle

PLACES = {
    "gleich": shifted(0, 0), "verschoben": shifted(50_000, -20_000), "gedreht": turned(90_000, 4000),
    "ungenau": jitter(3, 60), "ungenau gedreht": jitter(5, 60, turned(90_000, 4000)),
}
VICTIMS = {"Tür": ("o_h2_1",), "Wand": ("s2_0", "s2_1", "o_h2_1", "h2_1"), "Raum": ("s1_1",)}


@pytest.mark.parametrize("victims", VICTIMS.values(), ids=VICTIMS.keys())
@pytest.mark.parametrize("place", PLACES.values(), ids=PLACES.keys())
@pytest.mark.parametrize("source", ["plan", "photo", None])
def test_whole_plan_on_a_wrong_level(victims: tuple[str, ...], place: Any, source: str | None) -> None:
    history = without(*victims)
    history, done = run(history, list(plan("r", place, source).values()), "L9", storey("L9", 1))
    victim = "r" + victims[-1]
    conflict = raised(history)[victim]
    assert victim not in ids(history) and stem(conflict) == f"del:{victims[-1]}"
    assert "other_level" in conflict.reasons
    # keine Flut: je gelöschtem Element höchstens zwei Konflikte, alles Unbeteiligte entsteht
    assert len(raised(history)) <= 2 * len(victims)
    created = sum(o.result == "applied" for o in done.outcomes)
    assert created >= len(done.outcomes) - 6 * len(victims)


@pytest.mark.parametrize("percent", [40, 250])
def test_whole_plan_without_scale(percent: int) -> None:
    history = without("o_h2_1")
    parts = plan("r", scaled(percent, 70_000), "photo", size=percent)
    history, done = run(history, list(parts.values()), "L9", storey("L9", 1, "uncalibrated"), scale="uncalibrated")
    assert "ro_h2_1" not in ids(history) and "other_scale" in raised(history)["ro_h2_1"].reasons
    assert len(raised(history)) <= 2 and sum(o.result == "applied" for o in done.outcomes) >= len(parts) - 1


# 6: Klassifikation

def test_changed_type_does_not_bypass_and_unrelated_type_does_not_block() -> None:
    history, _ = run(base(), [free("k", 1000, 1000, 1600, 200)])
    history = delete(history, "k")
    history, _ = run(history, [node("a", 1000, 1100), node("b", 2600, 1100), wall("neu", "a", "b")])
    assert "neu" not in ids(history)
    assert {"other_type", "same_place"} <= set(raised(history)["neu"].reasons)
    # Platte im Umriss eines gelöschten Raums ist regulär, keine Verwechslung
    slab = Slab(id="boden", existence=Meta(**meta()), kind=Sourced[SlabKind](value="floor", **meta()),
                outline=Sourced[Outline](value=tuple(Point(x=x, y=y) for x, y in (
                    (3700, 3100), (6100, 3100), (6100, 7300), (3700, 7300))), **meta()),
                thickness=Sourced[PosMm](value=200, **meta()))
    history, done = run(without("s1_1"), [slab])
    assert done.status == "accepted"


def test_changed_type_on_a_displaced_level() -> None:
    history = without("o_h2_1")
    place = shifted(50_000, 0)
    parts = plan("r", place, "photo")
    hole = parts.pop("o_h2_1")
    x = 6100 + hole.offset.value + 50_000
    parts["k"] = free("k", x, 3100 - 100, 900, 200)
    history, _ = run(history, list(parts.values()), "L9", storey("L9", 1))
    assert "k" not in ids(history) and {"other_type", "same_surroundings"} <= set(raised(history)["k"].reasons)


# 7: wirklich Neues

def test_new_elements_of_the_same_type_are_created() -> None:
    history = without("o_h2_1")
    xs, ys = [0, 5200, 8300, 14_100], [0, 4700, 6900, 11_300]
    history, done = run(history, list(plan("u", shifted(0, 0), "plan", xs=xs, ys=ys).values()), "L2", storey("L2", 1))
    # fremder Grundriss, gleiche Normtüren: höchstens vereinzelte, als unsicher markierte Rückfragen
    assert len(raised(history)) <= 1 and all(c.certainty == "uncertain" for c in raised(history).values())
    assert sum(o.result != "applied" for o in done.outcomes) <= 1
    # auch auf derselben Etage: andere Wand, gleiche Normbreite
    history = delete(history, "o_h0_3")
    history, done = run(history, [door("neu", "v4_0", 1500, 850)])
    assert done.status == "rejected"  # überlappt die bestehende Tür: Invariante, kein Löschschutz
    history = delete(history, "o_v4_0")
    history, _ = run(history, [door("breit", "v4_0", 300, 2500)])
    assert raised(history)["breit"].certainty == "uncertain"  # gleiche Stelle, andere Form: Nutzer entscheidet
    history, done = run(history, [from_source(node("z1", 20_000, 0), "photo"), from_source(node("z2", 23_300, 900), "photo"),
                                  wall("zw", "z1", "z2"), door("zo", "zw", 700)])
    assert done.status == "accepted"


# 8, 9: ähnlich gelegen, mehrdeutig

def row(tag: str, place: Any, hosts: str, skip: int | None = None) -> list[Any]:
    """Fensterreihe gleicher Fenster in einer langen Wand."""
    parts = [node(f"{tag}p", *place(0, 20_000)), node(f"{tag}q", *place(9100, 20_000)),
             wall(hosts, f"{tag}p", f"{tag}q")]
    parts += [opening(f"{tag}f{k}", hosts, 400 + 1500 * k, 900) for k in range(5) if k != skip]
    return [from_source(p, "plan") for p in parts]


def test_row_of_equal_windows_locks_only_the_deleted_one() -> None:
    history, _ = run(base(), row("", shifted(0, 0), "lang"))
    history = delete(history, "f2")
    again = [door(f"x{k}", "lang", 420 + 1500 * k) for k in range(5)]
    history, _ = run(history, again)
    assert set(raised(history)) == {"x2"}
    place = shifted(40_000, 3000)
    parts = [*plan("r", place).values(), *row("r", place, "rlang")]
    history, _ = run(history, parts, "L9", storey("L9", 1))
    assert set(raised(history)) == {"x2", "rf2"} and {"rf0", "rf1", "rf3", "rf4"} <= ids(history)


def test_ambiguous_candidate_names_one_mark_and_neighbours_both_locked() -> None:
    history, _ = run(base(), row("", shifted(0, 0), "lang"))
    history = delete(history, "f2", "f3")
    history, _ = run(history, [door("mitte", "lang", 400 + 1500 * 2 + 750)])
    assert raised(history)["mitte"].certainty == "uncertain" and len(raised(history)) == 1
    history = resolve(history, "mitte", "keep_existing")
    history, _ = run(history, [door("a", "lang", 3400), door("b", "lang", 4900)])
    assert {stem(raised(history)[i]) for i in "ab"} == {"del:f2", "del:f3"}


# geteilte und zusammengeführte Wände

def test_split_and_merged_walls() -> None:
    history = without("s2_0", "s2_1", "o_h2_1", "h2_1")
    parts = [node("m", 7900, 3100), wall("t1", "n2_1", "m"), wall("t2", "m", "n3_1")]
    split, _ = run(history, parts)
    assert {"t1", "t2"} <= set(raised(split)) and not {"t1", "t2"} & ids(split)
    history = without("s1_0", "s1_1", "s2_0", "s2_1", "o_h2_1", "o_h1_1", "h2_1", "h1_1")
    merged, _ = run(history, [wall("lang", "n1_1", "n3_1")])
    assert "lang" in raised(merged)
    crossing, done = run(without("s2_0", "s2_1", "o_h2_1", "h2_1"),
                         [node("k", 6100, 2000), wall("quer", "n2_1", "k")])
    assert "quer" in ids(crossing)  # berührt nur den Endpunkt der gelöschten Wand


# 10, 11: Kalibrierung

def calibrate(history: History, mid: str, value: int) -> History:
    return commit(history, CalibrateScale(level_id="L1", measurement_id=mid, first=NodeRef(node_id="n0_0"),
                                          second=NodeRef(node_id="n1_0"), value=value, **user(history)))


@pytest.mark.parametrize("factor", [2, 1])
def test_calibration_keeps_the_identity(factor: int) -> None:
    history = calibrate(without("o_h2_1"), "c", 3700 * factor)
    parts = plan("r", scaled(100 * factor, 40_000), "photo", size=100 * factor)
    history, _ = run(history, list(parts.values()), "L9", storey("L9", 1))
    assert set(raised(history)) == {"ro_h2_1"}


def test_run_in_the_old_scale_after_calibration() -> None:
    """Der Lauf ist nach eigener Angabe kalibriert, steht aber im früheren Massstab."""
    history = calibrate(without("o_h2_1"), "c", 7400)
    back = undo(history, base_revision=history.head.id, user_id="u1", at=AT)
    parts = list(plan("r", shifted(40_000, 0), "photo").values())
    back, _ = run(back, parts, "L9", storey("L9", 1))
    assert set(raised(back)) == {"ro_h2_1"}


def test_restore_across_a_calibration_keeps_all_sightings_and_no_type_lock() -> None:
    before = base()
    history = delete(calibrate(before, "c", 7400), "o_h2_1")
    history = restore(history, before.revisions[1].id, base_revision=history.head.id, user_id="u1", at=AT)
    (mark,) = history.head.snapshot.deletions  # Löschung bleibt, obwohl die Zielrevision sie nicht kennt
    assert mark.element_id == "o_h2_1" and history.head.snapshot.levels == ()
    xs, ys = [0, 5200, 8300, 14_100], [0, 4700, 6900, 11_300]
    other, done = run(history, list(plan("u", xs=xs, ys=ys).values()), "L2", storey("L2", 1))
    assert raised(other) == {} and done.status == "accepted"
    again, _ = run(history, list(plan("r", shifted(9000, 0)).values()), "L9", storey("L9", 0))
    assert set(raised(again)) == {"ro_h2_1"}


# 12: Zurücksetzen

def test_restore_keeps_positions_learned_after_the_target() -> None:
    history = without("o_h2_1")
    target = history.head.id
    for i, x in (("n2_1", 6100), ("n3_1", 9800)):
        history = commit(history, MoveNode(node_id=i, position=Point(x=x, y=4300), **user(history)))
    history = restore(history, target, base_revision=history.head.id, user_id="u1", at=AT)
    (mark,) = history.head.snapshot.deletions
    assert {p.y for s in mark.sightings for p in s.geometry} == {3100, 4300}
    for _ in range(4):
        history = undo(history, base_revision=history.head.id, user_id="u1", at=AT)
    assert len(history.head.snapshot.deletions) == 1 and len(history.head.snapshot.deletions[0].sightings) == 2


def test_restore_drops_the_mark_only_for_the_element_that_is_back() -> None:
    history = without("o_h2_1")
    history, _ = run(history, [door("o_h2_1", "v0_1", 2900)])
    history = resolve(history, "o_h2_1", "take_proposed")
    history = delete(history, "o_h2_1")  # dieselbe ID, zweite Stelle
    target = base().head.id
    history = restore(history, target, base_revision=history.head.id, user_id="u1", at=AT)
    assert "o_h2_1" in ids(history)
    (mark,) = history.head.snapshot.deletions
    assert mark.sightings[0].geometry[0].x == 0  # der Vermerk an v0_1 bleibt


def test_conflicts_survive_a_restore() -> None:
    history = without("o_h2_1")
    target = history.head.id
    history, _ = run(history, [door("neu", "h2_1", 500)])
    cid = raised(history)["neu"].id
    history = restore(history, target, base_revision=history.head.id, user_id="u1", at=AT)
    assert raised(history) == {} and [c.id for c in list_conflicts(history, status="open")] == [cid]
    history = commit(history, ResolveConflict(conflict_id=cid, choice="keep_existing", **user(history)))
    assert list_conflicts(history, status="open") == ()


# 13, 14: wiederholt und gleichzeitig

def test_repeated_runs_do_not_repeat_the_question() -> None:
    history = without("o_h2_1")
    for k in range(6):
        history, done = run(history, [door(f"neu{k}", "h2_1", 900 + 20 * (k % 3))])
        assert done.outcomes[0].result == ("conflict" if k == 0 else "known_conflict")
        if k == 2:
            history = resolve(history, "neu0", "keep_existing")
    assert len(all_conflicts(history)) == 1 and not any(i.startswith("neu") for i in ids(history))


def test_rejected_position_becomes_part_of_the_identity() -> None:
    """Zwei kleine Wanderungen: die zweite ist nur über die gelernte Sichtung noch als dieselbe Stelle erkennbar."""
    history, _ = run(base(), [free("k", 1000, 1000)])
    history = delete(history, "k")
    history, _ = run(history, [free("a", 2600, 1500)])
    history = resolve(history, "a", "keep_existing")
    history, _ = run(history, [free("b", 4300, 1700)])
    assert stem(raised(history)["b"]) == "del:k" and len(history.head.snapshot.deletions[0].sightings) == 2


def test_two_runs_and_a_deletion_in_between() -> None:
    history = base()
    start = history.head.id
    history = delete(history, "o_h2_1")
    for tag, index in (("a", 1), ("b", 2)):  # beide auf dem Stand vor der Löschung gerechnet
        history, _ = run(history, list(plan(tag, shifted(30_000 * index, 0), "photo").values()), f"X{index}",
                         storey(f"X{index}", index), base=start)
    assert not {"ao_h2_1", "bo_h2_1"} & ids(history) and {"ao_h2_1", "bo_h2_1"} <= set(raised(history))
    with pytest.raises(OperationRejected, match="Basisrevision"):
        commit(history, DeleteElement(element_id="o_h1_1", base_revision=start, **USER))


# 15, 17: Wiederherstellung und manuelle Werte

def test_explicit_restore_then_repeat_then_delete_again() -> None:
    history = without("o_h2_1")
    history, _ = run(history, [door("neu", "h2_1", 500)])
    history = resolve(history, "neu", "take_proposed")
    operation = history.head.operations[0]
    assert "neu" in ids(history) and (operation.author, operation.user_id) == ("user", "u1")
    history, done = run(history, [door("neu2", "h2_1", 500)])  # erneuter Lauf erzeugt kein Doppel
    assert done.outcomes[0].result == "known_conflict"
    history = delete(history, "neu")
    history, done = run(history, [door("neu3", "h2_1", 500)])
    assert done.outcomes[0].result == "conflict" and "neu3" not in ids(history)


def test_manual_changes_survive() -> None:
    history = without("o_h2_1")
    history = commit(history, SetAttribute(element_id="h2_1", field="thickness", value=333, **user(history)))
    before = history.head.snapshot
    history, _ = run(history, list(plan("r", shifted(50_000, 0)).values()), "L9", storey("L9", 1))
    after = history.head.snapshot
    assert after.levels[0] == before.levels[0] and after.deletions == before.deletions


# 16: Konfliktgrenze

def many(history: History, count: int, tag: str = "c", first: int = 0) -> tuple[History, Any]:
    from immo_model import accept_proposal, Proposal
    ops = tuple(SetAttribute(element_id="h0_0", field="thickness", value=300 + first + k, meta=Meta(**meta()),
                             author="pipeline", base_revision=history.head.id, at=AT) for k in range(count))
    return accept_proposal(history, Proposal(id=tag, base_revision=history.head.id, author="pipeline", operations=ops,
                                             scale="calibrated"), user_id="u1", base_revision=history.head.id)


def test_more_than_a_thousand_conflicts_are_kept_findable_and_do_not_open_the_lock() -> None:
    history, done = many(without("o_h2_1"), 1500)
    assert all(o.result == "conflict" for o in done.outcomes)
    assert len(history.head.snapshot.conflicts) == lim.MAX_CONFLICTS and len(history.head.conflicts) == 500
    # Sperre und neuer Konflikt funktionieren weiter; Unbeteiligtes entsteht weiter
    history, done = run(history, [door("neu", "h2_1", 500), from_source(node("frei", 30_000, 0), "photo")])
    assert [o.result for o in done.outcomes] == ["conflict", "applied"] and "neu" not in ids(history)
    pages, after = [], ""
    while page := list_conflicts(history, status="open", after=after, limit=200):
        pages.append(page)
        after = page[-1].id
    found = [c for page in pages for c in page]
    assert len(found) == len({c.id for c in found}) == 1501 and len(pages) == 8
    assert sum(conflict_summary(history).values()) == 1501
    # ausgelagerter Konflikt ist wie jeder andere auflösbar, ohne einen anderen zu verlieren
    cid = done.outcomes[0].conflict_id
    assert cid not in {c.id for c in history.head.snapshot.conflicts}
    history = commit(history, ResolveConflict(conflict_id=cid, choice="take_proposed", **user(history)))
    assert "neu" in ids(history) and len(list_conflicts(history, status="open", limit=5000)) == 1500
    assert from_json(to_canonical_json(history.head.snapshot)) == history.head.snapshot
    assert History.model_validate_json(history.model_dump_json(by_alias=True)) == history
    # der Nutzer kann weiter löschen und bearbeiten
    history = delete(history, "neu")
    history, _ = many(history, 1500, "d", 0)
    assert len(all_conflicts(history)) == 1501  # Wiederholung erzeugt keine neuen


def test_no_conflict_explosion_when_much_was_deleted() -> None:
    gone = [f"o_{k}" for k in ("h0_0", "h1_0", "h2_0", "h3_0", "h0_1", "h1_1", "h2_1", "h3_1", "v0_0", "v1_0", "v2_0")]
    history = without(*gone)
    for k in range(4):
        parts = list(plan(f"r{k}", jitter(k, 50, turned(40_000 * (k + 1), 0)), "photo").values())
        history, _ = run(history, parts, f"R{k}", storey(f"R{k}", k + 1))
    found = all_conflicts(history)
    assert not {f"r{k}{i}" for k in range(4) for i in gone} & ids(history)
    assert len(found) <= 4 * 2 * len(gone)


@pytest.mark.parametrize("seed", range(12))
def test_random_reruns_never_revive_and_never_flood(seed: int) -> None:
    rnd = random.Random(seed)
    victims = rnd.sample([k for k in plan() if k.startswith("o_")], 3)
    history = without(*victims)
    place = jitter(seed, rnd.choice([0, 30, 80]), rnd.choice([shifted, turned])(rnd.randint(-80_000, 80_000), rnd.randint(-80_000, 80_000)))
    history, _ = run(history, list(plan("r", place, rnd.choice(["plan", "photo", None])).values()), "L9",
                     storey("L9", rnd.choice([-2, 1, 5])))
    assert not {"r" + v for v in victims} & ids(history)
    assert len(raised(history)) <= 6 and all(c.deletion_id and c.reasons for c in raised(history).values())
