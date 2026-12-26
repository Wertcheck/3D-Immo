"""P2-003: Vorschläge ohne Massstab. Gelöschtes kommt nie still zurück: Konflikt, Offenlegung oder Konflikt nach dem Kalibrieren."""

from typing import Any

import pytest
from hypothesis import given, settings, strategies as st

from immo_model import (
    AddElement, CalibrateScale, History, NodeRef, OperationRejected, Proposal, ResolveConflict, SetAttribute,
    all_conflicts, commit, commit_checked, dependents, find, unchecked_deletions, undo,
)
from immo_model import identity, operations
from immo_model.alignment import align
from immo_model.disclosure import open_hints
from plan import plan, rotated, run, scaled, storey
from support import AT, distance, node, opening, wall
from test_identity import base, delete, free, ids, raised, user, without
from test_identity_gaps import area, box, line
from test_identity_review import stair

WALL = ("s2_0", "s2_1", "o_h2_1", "h2_1")


def drawn(percent: int = 40, degrees: int = 0) -> Any:
    """Zeicheneinheiten statt mm, eigener Ursprung, gedreht."""
    turn, size = rotated(degrees), scaled(percent, 7000)
    return lambda x, y: size(*turn(x, y))


def upload(history: History, parts: list[Any], level_id: str = "L9", index: int = 1) -> tuple[History, Proposal]:
    return run(history, parts, level_id, storey(level_id, index, "uncalibrated"), scale="uncalibrated")


# Abläufe aus dem Security-Bericht

@pytest.mark.parametrize("degrees", [0, 30])
@pytest.mark.parametrize("kind", [free, stair])
@pytest.mark.parametrize("new", ["wall", "opening"])
def test_deleted_area_returns_as_another_type(new: str, kind: Any, degrees: int) -> None:
    history, _ = run(base(), [], new_level=storey("OG", 2))
    history, _ = run(history, [area("k", box(4200, 4000, 1600, 700), kind=kind)])
    history = delete(history, "k")
    place = drawn(40, degrees)
    parts = [*plan("r", place, "photo", size=40).values()]
    if new == "wall":
        parts += line("wall", "neu", (4200, 4000), (5800, 4000), place)
    else:
        parts += line("opening", "neu", (4200, 4000), (5800, 4000), place)
        parts[-1] = parts[-1].model_copy(update={
            "offset": parts[-1].offset.model_copy(update={"value": 280}),
            "width": parts[-1].width.model_copy(update={"value": 640})})
    history, _ = upload(history, parts)
    assert "neu" not in ids(history) and "other_type" in raised(history)["neu"].reasons
    assert raised(history)["neu"].certainty == "uncertain" and len(raised(history)) <= 4


@pytest.mark.parametrize("degrees", [0, 30])
def test_same_type_with_less_than_three_quarters_of_the_nodes(degrees: int) -> None:
    history = delete(base(), "o_h2_1")
    parts = plan("r", drawn(40, degrees), "photo", size=40)
    # drei der acht nächsten Knoten samt ihrer Wände fehlen, drei falsche liegen dazwischen
    gone = {"rn2_0", "rn1_0", "rn3_2"}
    kept = {k: p for k, p in parts.items() if p.id not in gone and not (
        p.type == "wall" and {p.start_node, p.end_node} & gone)}
    walls = {p.id for p in kept.values() if p.type == "wall"}
    new = [p for p in kept.values() if p.type in ("node", "wall") or p.type == "opening" and p.host_wall in walls]
    place = drawn(40, degrees)
    for k, (a, b) in enumerate([((7000, 4000), (7000, 5000)), ((8600, 2000), (8600, 2600))]):
        new += line("wall", f"x{k}", a, b, place)
    history, _ = upload(history, new)
    assert "ro_h2_1" not in ids(history) and "other_scale" in raised(history)["ro_h2_1"].reasons
    assert len(raised(history)) <= 3


def test_ambiguous_and_foreign_plans_are_not_forced_onto_the_old_one() -> None:
    history = delete(base(), "o_h2_1", "o_v1_1", "o_h0_0")
    other = plan("u", drawn(), "photo", size=40, xs=[0, 2500, 7600, 9900, 15_100], ys=[0, 4700, 6900, 12_000])
    history, done = upload(history, list(other.values()))
    assert len(raised(history)) <= 3
    # nichts davon ist sicher ausgeschlossen
    named = {u.deletion_id.split(":")[1] for u in unchecked_deletions(history, done)}
    assert named | {str(c.deletion_id).split(":")[1] for c in raised(history).values()} == {"o_h2_1", "o_v1_1", "o_h0_0"}


def test_deleted_unit_right_in_front_of_an_equally_long_wall() -> None:
    """Die Wand dahinter wurde nicht erkannt; was näher am Gelöschten liegt, ist nicht deren Wiedererkennung."""
    history = delete(run(base(), [free("k", 6250, 7450, 3400, 600)])[0], "k")
    parts = plan("r", drawn(), "photo", size=40)
    kept = [p for k, p in parts.items() if k not in ("h2_2", "o_h2_2", "s2_1", "s2_2")]
    front = upload(history, kept + line("wall", "neu", (6250, 7450), (9650, 7450), drawn()))[0]
    assert "neu" in raised(front)
    # die Wand selbst ist keine Rückkehr
    history, done = upload(history, list(parts.values()))
    assert not raised(history) and unchecked_deletions(history, done) == ()


# Offenlegung

def test_unrecognised_corner_of_the_plan_is_named() -> None:
    history = without("o_h2_1")
    gone = {"rn2_0", "rn3_0", "rn1_0", "rn3_1"}
    parts = [p for p in plan("r", drawn(), "photo", size=40).values() if p.id not in gone]
    walls = {p.id for p in parts if p.type == "wall" and not {p.start_node, p.end_node} & gone}
    history, done = upload(history, [p for p in parts if p.type == "node" or p.id in walls
                                     or p.type == "opening" and p.host_wall in walls])
    assert not raised(history) and named(history, done) == [("o_h2_1", "opening", "L1")]


def named(history: History, done: Proposal) -> list[tuple[str, str, str]]:
    return [(u.deletion_id.split(":")[1], u.element_type, u.level_id) for u in unchecked_deletions(history, done)]


@pytest.mark.parametrize("degrees", [0, 30])
def test_same_plan_without_the_deleted_element_names_nothing(degrees: int) -> None:
    history = without(*WALL)
    parts = plan("r", drawn(40, degrees), "photo", size=40)
    history, done = upload(history, [p for k, p in parts.items() if k not in WALL])
    assert not raised(history) and named(history, done) == []


def test_conflict_is_not_named_again() -> None:
    history, done = upload(without("o_h2_1"), list(plan("r", drawn(), "photo", size=40).values()))
    assert raised(history).keys() == {"ro_h2_1"} and named(history, done) == []


def test_unknown_surroundings_are_named() -> None:
    history = delete(run(base(), [free("k", 4200, 4000)])[0], "k")
    history, done = upload(history, line("wall", "neu", (0, 0), (900, 0)))
    assert "neu" in ids(history) and named(history, done) == [("k", "fixed_element", "L1")]


def test_only_what_could_be_meant_is_named() -> None:
    history = without("s1_1")
    history, done = upload(history, line("wall", "neu", (0, 0), (900, 0)))
    assert named(history, done) == []  # kein Raum im Lauf
    assert unchecked_deletions(*run(without("o_h2_1"), [free("n", 11_000, 7700)])) == ()  # gemeinsamer Massstab


def test_deleted_nodes_are_covered_by_their_walls() -> None:
    history, _ = run(base(), line("wall", "alt", (4200, 4000), (5800, 4000)))
    history = delete(history, "alt", "alta", "altb")
    history, done = upload(history, line("wall", "neu", (0, 0), (900, 0)))
    assert named(history, done) == [("alt", "wall", "L1")]


def test_exhausted_budget_names_instead_of_excluding(monkeypatch: pytest.MonkeyPatch) -> None:
    history = without("o_h2_1")
    history, done = upload(history, [p for k, p in plan("r", drawn(), "photo", size=40).items() if k != "o_h2_1"])
    assert named(history, done) == []
    monkeypatch.setattr(identity, "MAX_COMPARISONS", 100)
    assert named(history, done) == [("o_h2_1", "opening", "L1")]


def test_missing_level_or_scale_is_named() -> None:
    parts = [p for k, p in plan("r", drawn(), "photo", size=40).items() if k != "o_h2_1"]
    history, done = upload(without("o_h2_1"), parts)
    d = history.head.snapshot.deletions[0]
    stale = d.model_copy(update={"sightings": tuple(x.model_copy(update={"scale_stamp": "alt"}) for x in d.sightings)})
    broken = history.head.snapshot.model_copy(update={"deletions": (stale,)})
    assert [h.deletion for h in open_hints(broken, "L9", {p.id for p in parts}, {})] == [stale]


@pytest.mark.parametrize("extra", [False, True])
def test_two_levels_without_scale(extra: bool) -> None:
    """Auch die Etage der Löschung ist gezeichnet: Konflikt; ausgeschlossen nur, wenn gar nichts Neues dabei ist."""
    from immo_model import new_history
    first = plan("", drawn(17), None, size=17)
    history, _ = upload(new_history("b", "x"), list(first.values()), "L1", 0)
    history = delete(history, "o_h2_1")
    second = plan("r", drawn(40, 30), None, size=40)
    found, done = upload(history, list(second.values()))
    assert "ro_h2_1" in raised(found) and len(raised(found)) <= 2
    parts = [p for k, p in second.items() if k != "o_h2_1"]
    found, done = upload(history, parts + (line("wall", "neu", (4200, 5000), (5000, 5000), drawn(40, 30)) if extra else []))
    assert named(found, done) == ([("o_h2_1", "opening", "L1")] if extra else []) and "neu" not in raised(found)


# Nach dem Kalibrieren

def gauge(history: History, a: str, b: str, value: int, level_id: str = "L9", number: int = 0) -> CalibrateScale:
    return CalibrateScale(level_id=level_id, measurement_id=f"mass{level_id}{number}", first=NodeRef(node_id=a),
                          second=NodeRef(node_id=b), value=value, **user(history))


def silent(place: Any = scaled(40)) -> tuple[History, Proposal]:
    """Gelöschte Küche kommt in einem Teilplan ohne erkennbare Umgebung als Wand mit Tür zurück."""
    history = delete(run(base(), [free("k", 4200, 4000, 1600, 700)])[0], "k")
    a, b = (4200, 4350), (5800, 4350)
    new = [node("na", *place(*a)), node("nb", *place(*b)), wall("neu", "na", "nb"), opening("tuer", "neu", 200, 300)]
    return upload(history, new)


def test_calibrating_turns_a_disclosed_return_into_a_conflict() -> None:
    history, done = silent()
    assert "neu" in ids(history) and named(history, done) == [("k", "fixed_element", "L1")]
    history, missed = commit_checked(history, gauge(history, "na", "nb", 1600))
    conflict = raised(history)["neu"]
    assert missed == () and conflict.status == "open" and conflict.deletion_id
    assert conflict.existing_element is not None and conflict.proposed_element is None
    # nichts verschwindet von selbst
    assert {"neu", "tuer", "na", "nb"} <= ids(history) and dependents(history.head.snapshot, "neu") == ("tuer",)
    level = next(x for x in history.head.snapshot.levels if x.id == "L9")
    assert level.scale_status.value == "calibrated"


def decide(history: History, element_id: str, choice: str, **extra: Any) -> History:
    return commit(history, ResolveConflict.model_validate(
        {"conflict_id": raised(history)[element_id].id, "choice": choice, **user(history), **extra}))


def test_stays_deleted_removes_it_with_what_depends_on_it() -> None:
    history, _ = silent()
    history = commit(history, gauge(history, "na", "nb", 1600))
    before = history.head.snapshot.deletions
    history = decide(history, "neu", "take_proposed")
    assert not {"neu", "tuer"} & ids(history) and {"na", "nb"} <= ids(history)
    assert {"neu", "tuer"} <= set(history.head.snapshot.retired_ids)
    # derselbe Vermerk, um die Fundstelle reicher
    after = history.head.snapshot.deletions
    assert [d.id for d in after] == [d.id for d in before] and len(after[0].sightings) == 2
    assert raised(history)["neu"].status == "resolved"
    history = undo(history, base_revision=history.head.id, user_id="u1", at=AT)
    assert {"neu", "tuer"} <= ids(history) and raised(history)["neu"].status == "open"


def test_kept_return_is_confirmed_and_not_asked_again() -> None:
    history, _ = silent()
    history = commit(history, gauge(history, "na", "nb", 1600))
    history = decide(history, "neu", "keep_existing")
    found = find(history.head.snapshot, "neu")
    assert found is not None and found[1].existence.verification == "user_confirmed"
    history = commit(history, gauge(history, "na", "nb", 1610, number=1))
    assert [c.element_id for c in all_conflicts(history).values() if c.status == "open"] == []


def test_open_question_is_not_repeated_after_calibrating_again() -> None:
    history, _ = silent()
    history = commit(history, gauge(history, "na", "nb", 1600))
    history = commit(history, gauge(history, "na", "nb", 1610, number=1))
    assert len(all_conflicts(history)) == 1
    # auch dann noch auflösbar, obwohl sich die Masse geändert haben
    assert "neu" not in ids(decide(history, "neu", "take_proposed"))


def test_confirmed_parts_are_neither_questioned_nor_removed() -> None:
    history, _ = silent()
    confirmed = commit(history, SetAttribute(element_id="tuer", field="width", value=310, **user(history)))
    calibrated = commit(confirmed, gauge(confirmed, "na", "nb", 1600))
    with pytest.raises(OperationRejected, match="Bestätigtes"):
        decide(calibrated, "neu", "take_proposed")
    door = find(calibrated.head.snapshot, "tuer")
    assert door is not None
    own = door[1].existence.model_copy(update={"verification": "user_confirmed"})
    mark = lambda e: e.model_copy(update={"existence": own}) if e.id == "neu" else e  # noqa: E731
    state = history.head.snapshot
    levels = tuple(x.model_copy(update={"walls": tuple(map(mark, x.walls))}) for x in state.levels)
    done = operations.apply_operation(state.model_copy(update={"levels": levels}), gauge(history, "na", "nb", 1600))
    assert not done.conflicts


def test_confirmed_measurement_on_the_removed_part_needs_confirmation() -> None:
    history, _ = silent()
    history = commit(history, gauge(history, "na", "nb", 1600))
    history = commit(history, AddElement(level_id="L9", element=distance("m", "na", "nb", 1600).model_copy(update={
        "first": operations.OpeningEdgeRef(opening_id="tuer", edge="start"),
        "second": operations.OpeningEdgeRef(opening_id="tuer", edge="end"),
        "value": distance("m", "na", "nb", 750).value}), **user(history)))
    with pytest.raises(OperationRejected, match="Bestätigtes Mass"):
        decide(history, "neu", "take_proposed")
    history = decide(history, "neu", "take_proposed", confirm_supersede=True)
    found = find(history.head.snapshot, "m")
    assert found is not None and getattr(found[1], "status") == "superseded"


def test_already_removed_element_can_still_be_settled() -> None:
    history, _ = silent()
    history = commit(history, gauge(history, "na", "nb", 1600))
    history = delete(history, "tuer", "neu")
    history = decide(history, "neu", "take_proposed")
    assert raised(history)["neu"].status == "resolved"


def later(parts: list[Any]) -> list[Any]:
    """Aus einem späteren Lauf."""
    def move(e: Any) -> Any:
        origin = e.existence.provenance.model_copy(update={"created_at": AT.replace("Z", ".5Z")})
        return e.model_copy(update={"existence": e.existence.model_copy(update={"provenance": origin})})
    return [move(e) for e in parts]


def test_scale_of_the_deleted_side_may_come_later() -> None:
    """Zuerst wird die neue Etage kalibriert, dann die, auf der gelöscht wurde."""
    from immo_model import new_history
    history, _ = upload(new_history("b", "x"), line("wall", "alt", (0, 0), (640, 0)) + [node("fern", 0, 900)], "L1", 0)
    history = delete(history, "alt")
    history, done = upload(history, later([area("neu", box(3000, 0, 320, 120)), node("c", 3000, 0), node("d", 3320, 0)]))
    assert "neu" in ids(history) and named(history, done) == [("alt", "wall", "L1")]
    history = commit(history, gauge(history, "c", "d", 1600))
    assert not raised(history)
    history = commit(history, gauge(history, "alta", "altb", 1600, "L1"))
    assert "neu" not in raised(history)  # 15 m entfernt: neu
    history, _ = upload(new_history("b", "x"), line("wall", "alt", (0, 0), (640, 0)), "L1", 0)
    history = delete(history, "alt")
    history, _ = upload(history, later([area("neu", box(0, 0, 320, 120)), node("c", 0, 0), node("d", 320, 0)]))
    history = commit(history, gauge(history, "c", "d", 1600))
    history = commit(history, gauge(history, "alta", "altb", 1600, "L1"))
    assert "neu" in raised(history) and raised(history)["neu"].level_id == "L9"


def test_deleting_on_the_uncalibrated_level_does_not_question_its_neighbours() -> None:
    parts = [p for k, p in plan("r", drawn(), "photo", size=40).items() if k != "o_h2_1"]
    history, _ = upload(without("o_h2_1"), parts)
    history = delete(history, "ro_v1_1", "ro_h0_0")
    history = commit(history, gauge(history, "rn0_0", "rn4_0", 12_900))
    assert not raised(history)


def test_older_elements_of_other_levels_are_not_a_return() -> None:
    assert identity._instant(AT) < identity._instant(AT.replace("Z", ".25Z")) < identity._instant(AT.replace("Z", ".3Z"))


def test_unrelated_new_elements_survive_calibration() -> None:
    parts = [p for k, p in plan("r", drawn(), "photo", size=40).items() if k != "o_h2_1"]
    parts += line("wall", "neu", (10_500, 8000), (12_100, 8000), drawn())
    history, _ = upload(without("o_h2_1"), parts)
    history = commit(history, gauge(history, "rn0_0", "rn4_0", 12_900))
    assert "neu" in ids(history) and not raised(history)


def test_calibration_always_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    history, _ = silent()
    monkeypatch.setattr(operations, "RECHECK_COMPARISONS", 10)
    done, missed = commit_checked(history, gauge(history, "na", "nb", 1600))
    assert [(u.element_type, u.level_id) for u in missed] == [("fixed_element", "L1")] and not raised(done)
    monkeypatch.undo()
    # voller Konfliktspeicher: vollständig in die Revision
    monkeypatch.setattr(operations, "MAX_CONFLICTS", 0)
    done = commit(history, gauge(history, "na", "nb", 1600))
    assert operations.apply_operation(history.head.snapshot, gauge(history, "na", "nb", 1600)).levels
    assert not done.head.snapshot.conflicts and [c.element_id for c in done.head.conflicts] == ["neu"]
    monkeypatch.undo()
    (conflict,) = all_conflicts(done).values()
    done = commit(done, ResolveConflict(conflict_id=conflict.id, choice="take_proposed", **user(done)))
    assert "neu" not in ids(done)


def test_wall_with_its_nodes_is_questioned_as_a_whole() -> None:
    history, _ = run(base(), line("wall", "alt", (4200, 4000), (5800, 4000)))
    history = delete(history, "alt", "alta", "altb")
    history, _ = upload(history, line("wall", "neu", (4200, 4000), (5800, 4000), scaled(40)))
    assert "neu" in ids(history)
    history = commit(history, gauge(history, "neua", "neub", 1600))
    assert raised(history).keys() == {"neu", "neua", "neub"}
    # ein Knoten nimmt die Wand mit; die übrigen Fragen bleiben beantwortbar
    for i in ("neua", "neu", "neub"):
        history = decide(history, i, "take_proposed", confirm_supersede=True)
    assert not {"neu", "neua", "neub"} & ids(history)


# Zufallssuche über den ganzen Weg

@settings(max_examples=80)
@given(st.sampled_from([17, 40, 170]), st.integers(0, 359), st.sets(st.integers(0, 19), max_size=9),
       st.sampled_from(["o_h2_1", "h2_1", "k:wall", "k:opening", "k:fixed_element"]), st.integers(0, 3), st.booleans())
def test_nothing_deleted_returns_silently(percent: int, degrees: int, lost: set[int], what: str, side: int,
                                          doors: bool) -> None:
    corners = box(4200, 4000, 1600, 700)
    history, _ = run(base(), [free("k", 4200, 4000)])
    victim, _, kind = what.partition(":")
    history = delete(history, *(WALL if victim == "h2_1" else (victim,)))
    place = drawn(percent, degrees)
    parts = plan("r", place, None, size=percent)
    nodes = [p.id for p in parts.values() if p.type == "node"]
    gone = {nodes[k] for k in lost} - {"rn2_1", "rn3_1"}
    walls = {p.id for p in parts.values() if p.type == "wall" and not {p.start_node, p.end_node} & gone}
    new = [p for p in parts.values() if p.type == "node" and p.id not in gone or p.id in walls
           or p.type == "opening" and p.host_wall in walls and (doors or p.id == "ro_h2_1")]
    neu = "r" + victim
    if victim == "k":
        neu = "neu"
        a, b = corners[side], corners[(side + 1) % 4]
        if kind == "fixed_element":
            new.append(area("neu", corners, place))
        else:
            found = line(kind, "neu", a, b, place)
            if kind == "opening":
                found[-1] = found[-1].model_copy(update={
                    "offset": found[-1].offset.model_copy(update={"value": 7 * percent}),
                    "width": found[-1].width.model_copy(update={"value": found[-1].width.value * percent // 100})})
            new += found
    history, done = upload(history, new)
    if neu not in ids(history):
        return
    marks = {u.deletion_id for u in unchecked_deletions(history, done)}
    mine = next(d.id for d in history.head.snapshot.deletions if d.element_id == victim)
    if mine not in marks:
        history = commit(history, gauge(history, "rn2_1", "rn3_1", 3700))
        assert neu in raised(history)


@settings(max_examples=100)
@given(st.sampled_from([17, 40, 170]), st.integers(0, 359), st.sets(st.integers(0, 19), max_size=4),
       st.sampled_from(["wall", "opening", "fixed_element"]), st.integers(40, 200), st.integers(-2000, 2000),
       st.integers(-2000, 2000), st.booleans(), st.booleans())
def test_nothing_returns_silently_with_another_length_or_place(
        percent: int, degrees: int, lost: set[int], kind: str, length: int, dx: int, dy: int, upright: bool,
        first: bool) -> None:
    """Längenfaktor 0,4 bis 2, Versatz bis 2 m je Achse; vor und nach dem Kalibrieren."""
    history = delete(run(base(), [free("k", 4200, 4000)])[0], "k")
    place = drawn(percent, degrees)
    parts = plan("r", place, None, size=percent)
    nodes = [p.id for p in parts.values() if p.type == "node"]
    gone = {nodes[k] for k in lost} - {"rn2_1", "rn3_1"}
    walls = {p.id for p in parts.values() if p.type == "wall" and not {p.start_node, p.end_node} & gone}
    new = [p for p in parts.values() if p.type == "node" and p.id not in gone or p.id in walls
           or p.type == "opening" and p.host_wall in walls]
    x, y, size = 5000 + dx, 4350 + dy, 16 * length
    if kind == "fixed_element":
        new.append(area("neu", box(x - size // 2, y - 350, size, 700), place))
    else:
        half = size // 2 + (300 if kind == "opening" else 0)
        a, b = ((x, y - half), (x, y + half)) if upright else ((x - half, y), (x + half, y))
        found = line(kind, "neu", a, b, place)
        if kind == "opening":
            found[-1] = found[-1].model_copy(update={
                "offset": found[-1].offset.model_copy(update={"value": 3 * percent}),
                "width": found[-1].width.model_copy(update={"value": size * percent // 100 - 2})})
        new += found
    history, done = upload(history, new)
    if "neu" not in ids(history):
        return
    if first:
        hints = unchecked_deletions(history, done)
    else:
        history, hints = commit_checked(history, gauge(history, "rn2_1", "rn3_1", 3700))
    # ein Hinweis ohne Fundstellen sagt: die Stelle liess sich nicht bestimmen
    assert "neu" in raised(history) or [u for u in hints if u.element_type == "fixed_element"
                                        and (not u.candidates or "neu" in u.candidates)]


# Ausrichtung

def test_alignment_recovers_turn_scale_and_shift() -> None:
    grid = [complex(x, y) for x in (0, 3700, 6100, 8800) for y in (0, 3100, 7300)]
    lines = [(a, b) for a in grid for b in grid if (a.real == b.real) != (a.imag == b.imag)]
    turn, shift = 0.2 + 0.35j, 900 - 40j
    spent: list[int] = []
    found = align(grid, lines, [turn * p + shift for p in grid], [(turn * a + shift, turn * b + shift) for a, b in lines],
                  spent.append)
    (fit,) = found.fits
    assert all(abs(fit(turn * p + shift) - p) < 1 for p in grid) and len(fit.covered) == 12 and sum(spent) > 0
    assert not found.sure  # ohne Öffnungen reicht es für einen Konflikt, nicht für einen Ausschluss
    # Öffnungen an anderen Stellen derselben Wände: ein anderer Plan
    walls = [x for x in lines if abs(x[0] - x[1]) < 4300 and x[0].real <= x[1].real and x[0].imag <= x[1].imag]
    doors = [a + (b - a) * 0.3 for a, b in walls]
    for part, fits in ((0.3, 1), (0.6, 0)):
        moved = [(turn * (a + (b - a) * part) + shift, (turn * a + shift, turn * b + shift)) for a, b in walls]
        found = align(grid, lines, [turn * p + shift for p in grid], [(turn * a + shift, turn * b + shift) for a, b in lines],
                      spent.append, reference_openings=doors, openings=moved)
        assert (len(found.fits), found.sure) == (fits, fits == 1)
    # gespiegelt: nicht gesucht
    assert not align(grid, lines, [p.conjugate() for p in grid],
                     [(a.conjugate(), b.conjugate()) for a, b in lines], spent.append).fits


def test_symmetric_plan_without_openings_is_not_aligned() -> None:
    square = [complex(x, y) for x in (0, 4000, 8000) for y in (0, 4000, 8000)]
    lines = [(a, b) for a in square for b in square if abs(a - b) == 4000]
    assert not align(square, lines, square, lines, lambda _: None).fits


# P2-004: anders lang oder anderer Typ an derselben oder benachbarter Stelle (R-1), Konflikt am falschen Element (R-2)

def returning(kind: str, length: int, dx: int = 0, dy: int = 0) -> tuple[History, Proposal]:
    """Gelöschter Einbau 1600 x 700; derselbe Plan zeigt dort eine Strecke anderer Länge oder einen anderen Einbau."""
    history = delete(run(base(), [free("k", 4200, 4000)])[0], "k")
    x, y = 4200 + dx, 4000 + dy
    parts = list(plan("r", drawn(), "photo", size=40).values())
    if kind == "wall":
        parts += line("wall", "neu", (x, y + 350), (x + length, y + 350), drawn())
    else:
        parts.append(area("neu", box(x, y, length, 700), drawn()))
    return upload(history, parts)


@pytest.mark.parametrize("kind,length,dx,dy", [
    ("wall", 1300, 0, 0), ("wall", 2000, 0, 0), ("wall", 700, 900, 0), ("wall", 3000, -1000, 1200),
    ("fixed_element", 1000, 1500, 0), ("fixed_element", 2400, 1200, 300)])
def test_other_length_is_named_with_the_find(kind: str, length: int, dx: int, dy: int) -> None:
    history, done = returning(kind, length, dx, dy)
    assert "neu" in ids(history) and not raised(history)
    (hint,) = unchecked_deletions(history, done)
    assert (hint.element_type, hint.level_id, hint.candidates) == ("fixed_element", "L1", ("neu",))
    # auch nach dem Kalibrieren noch ungeklärt
    history, (hint,) = commit_checked(history, gauge(history, "rn2_1", "rn3_1", 3700))
    assert not raised(history) and hint.candidates == ("neu",)


def test_conflict_on_another_element_does_not_hide_the_find() -> None:
    history = delete(run(base(), [free("k", 4200, 4000)])[0], "k")
    parts = list(plan("r", drawn(), "photo", size=40).values())
    parts += [area("falsch", box(4200, 4900, 1600, 700), drawn()),
              *line("wall", "neu", (4200, 4350), (5500, 4350), drawn())]
    history, done = upload(history, parts)
    assert raised(history).keys() == {"falsch"} and "neu" in ids(history)
    assert [u.candidates for u in unchecked_deletions(history, done)] == [("neu",)]
    _, missed = commit_checked(history, gauge(history, "rn2_1", "rn3_1", 3700))
    assert [u.candidates for u in missed] == [("neu",)]


def test_alignment_counts_what_it_does(monkeypatch: pytest.MonkeyPatch) -> None:
    """R-4: jede Punktsuche zählt, und nach verbrauchtem Budget wird nichts mehr vorbereitet."""
    from immo_model import alignment
    history = without("o_h2_1", "o_v1_1", "o_h0_0")
    history, _ = upload(history, list(plan("r", drawn(), "photo", size=40).values()))
    state = history.head.snapshot
    calls: list[int] = []
    near, frame = alignment.Grid.near, identity._frame
    monkeypatch.setattr(alignment.Grid, "near", lambda self, p: calls.append(1) or near(self, p))
    used = identity.Run()
    used.frame(state, state.levels[1], state.levels[0])
    assert used.compared >= len(calls) > 1000
    built: list[int] = []
    monkeypatch.setattr(identity, "_frame", lambda *a: built.append(1) or frame(*a))
    hints = open_hints(state, "L9", {x.id for x in state.levels[1].items()}, {}, limit=100)
    assert len(hints) == 3 and len(built) == 1


@pytest.mark.parametrize("degrees", [0, 30])
@pytest.mark.parametrize("scale", ["calibrated", "uncalibrated"])
@pytest.mark.parametrize("strip,row", [((3000, 400), (3000, 600)), ((3000, 100), (3000, 600)), ((300, 600), (3000, 600))])
def test_deleted_strip_is_not_hidden_by_the_row_beside_it(strip: Any, row: Any, scale: str, degrees: int) -> None:
    """Security N-1, Flächen: Zeile und Streifen kommen als eine Fläche mit fast gleichem Durchmesser zurück."""
    (sw, sh), (rw, rh) = strip, row
    beside = (6300 + rw, 3500) if sh == rh else (6300, 3500 + rh)
    history, _ = run(base(), [area("row", box(6300, 3500, rw, rh), kind=free),
                              area("strip", box(*beside, sw, sh), kind=free)])
    history = delete(history, "strip")
    percent = 100 if scale == "calibrated" else 40
    place = drawn(percent, degrees)
    parts = [*plan("r", place, "photo", size=percent).values()]
    both = box(6300, 3500, rw + sw, rh) if sh == rh else box(6300, 3500, rw, rh + sh)
    parts.append(area("neu", [place(*p) for p in both], kind=free))
    history, done = run(history, parts, "L9", storey("L9", 1, scale), scale=scale)
    assert "neu" in raised(history) or any("neu" in u.candidates for u in unchecked_deletions(history, done))
