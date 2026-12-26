"""P1-003: Verschobenes auf anderer Etage, Typwechsel mit Versatz, Flächen auf ihrer Kante; dazu bekannte Grenzen."""

from typing import Any

import pytest

from immo_model import AddElement, History, OperationRejected, Point, ResolveConflict, commit, new_history, undo
from immo_model import identity
from immo_model.identity import Run, match_deletion
from immo_model.model import Sighting
from plan import from_source, jitter, plan, rotated, run, shifted, storey
from support import AT, node, opening, space, wall
from test_identity import base, calibrate, delete, door, free, ids, raised, resolve, user, without
from test_identity_review import stair

TURNED = jitter(7, 20, rotated(33, 50_000, 9000))
L_FORM = ((1000, 3500), (3600, 3500), (3600, 4100), (1600, 4100), (1600, 5900), (1000, 5900))


def area(tag: str, corners: Any, place: Any = shifted(0, 0), kind: Any = free) -> Any:
    item = kind(tag, 0, 0, 1000, 1000)
    ring = tuple(Point(x=a, y=b) for a, b in (place(*c) for c in corners))
    return from_source(item.model_copy(update={"outline": item.outline.model_copy(update={"value": ring})}), None)


def box(x: int, y: int, w: int, d: int) -> tuple[tuple[int, int], ...]:
    return (x, y), (x + w, y), (x + w, y + d), (x, y + d)


def line(kind: str, tag: str, a: tuple[int, int], b: tuple[int, int], place: Any = shifted(0, 0)) -> list[Any]:
    """Wand von a nach b oder Öffnung dieser Breite in einer beidseits 700 mm längeren Wand."""
    if kind == "wall":
        return [node(f"{tag}a", *place(*a)), node(f"{tag}b", *place(*b)), wall(tag, f"{tag}a", f"{tag}b")]
    ux, uy = (b[0] > a[0]) - (b[0] < a[0]), (b[1] > a[1]) - (b[1] < a[1])
    ends = (a[0] - 700 * ux, a[1] - 700 * uy), (b[0] + 700 * ux, b[1] + 700 * uy)
    return [node(f"{tag}a", *place(*ends[0])), node(f"{tag}b", *place(*ends[1])),
            wall(f"{tag}h", f"{tag}a", f"{tag}b"), opening(tag, f"{tag}h", 700, abs(b[0] - a[0]) + abs(b[1] - a[1]))]


def frame(place: Any = shifted(0, 0)) -> list[Any]:
    return [p for p in plan("r", place, None).values() if p.type in ("node", "wall")]


def rerun(old: list[Any], new: list[Any], place: Any = None) -> History:
    """Löscht das letzte Element von `old` und legt `new` an: allein auf L1 oder mit Grundriss `place` auf L9."""
    history, _ = run(base(), [], new_level=storey("OG", 1))
    history, _ = run(history, old)
    assert old[-1].id in ids(history)
    history = delete(history, *(p.id for p in reversed(old)))
    if place is None:
        return run(history, new)[0]
    return run(history, [*frame(place), *new], "L9", storey("L9", 2))[0]


# Verschoben bis 2 m auf einer anderen Etage, Umgebung passt nicht

@pytest.mark.parametrize("dx,dy", [(900, 800), (1900, 300), (2000, 0), (0, -700)])
@pytest.mark.parametrize("kind", [free, stair])
def test_moved_on_another_level(dx: int, dy: int, kind: Any) -> None:
    corners = box(1000, 1000, 1600, 700)
    history = rerun([area("alt", corners, kind=kind)], [area("neu", corners, shifted(dx, dy), kind)], shifted(0, 0))
    assert "neu" not in ids(history) and {"moved", "other_level"} <= set(raised(history)["neu"].reasons)
    assert raised(history).keys() == {"neu"}


def test_moved_wall_on_another_level_and_new_ones_further_away() -> None:
    old = line("wall", "alt", (4200, 4000), (5800, 4000))
    near = line("wall", "neu", (4200, 5500), (5800, 5500))
    assert "neu" in raised(rerun(old, near, shifted(0, 0)))
    for far in (line("wall", "neu", (4200, 6600), (5800, 6600)), line("wall", "neu", (5000, 4700), (5000, 6300))):
        assert "neu" in ids(rerun(old, far, shifted(0, 0)))  # zu weit; gedreht


def test_wall_turned_on_its_own_middle() -> None:
    history, _ = run(base(), line("wall", "alt", (4200, 4000), (5800, 4000)))
    history = delete(history, "alt", "altb", "alta")
    other = [p for p in plan("r", xs=[0, 2700, 7900, 13_100], ys=[0, 5200, 7100]).values()
             if p.type in ("node", "wall")]

    def found(a: tuple[int, int], b: tuple[int, int]) -> Any:
        return raised(run(history, [*other, *line("wall", "neu", a, b)], "L9", storey("L9", 2))[0]).get("neu")

    for ends in (((5000, 3200), (5000, 4800)), ((4435, 3435), (5565, 4565))):
        assert "moved" in found(*ends).reasons
    # andere Länge oder andere Mitte: neu
    assert found((5000, 3000), (5000, 5000)) is None and found((5000, 3800), (5000, 5400)) is None


def test_door_moved_along_the_same_wall_on_another_level() -> None:
    def door_at(tag: str, offset: int) -> list[Any]:
        return [node(f"{tag}a", 1000, 5000), node(f"{tag}b", 6000, 5000), wall(f"{tag}h", f"{tag}a", f"{tag}b"),
                opening(tag, f"{tag}h", offset, 900)]

    history = delete(run(base(), door_at("alt", 200))[0], "alt")
    other = [p for p in plan("r", xs=[0, 2700, 7900, 13_100], ys=[0, 5900, 8800]).values() if p.type in ("node", "wall")]
    history, _ = run(history, [*other, *door_at("neu", 3600)], "L9", storey("L9", 2))
    assert {"moved", "same_host"} <= set(raised(history)["neu"].reasons)


def test_other_levels_need_three_quarters_to_outvote_a_moved_one() -> None:
    def seen(level_id: str, count: int) -> Sighting:
        return sighting(length=900).model_copy(update={
            "level_id": level_id, "around": tuple(Point(x=k, y=0) for k in range(count))})

    assert [identity._to_outvote(seen("L9", n), seen("L1", 8)) for n in (2, 3, 4, 8, 12)] == [None, 2, 3, 6, 6]
    assert identity._to_outvote(seen("L1", 8), seen("L1", 8)) is None


def test_limit_moved_on_another_level_needs_a_proven_scale() -> None:
    corners = box(1000, 1000, 1600, 700)
    (old,) = delete(run(base(), [area("k", corners)])[0], "k").head.snapshot.deletions[0].sightings
    level = storey("L9", 2)
    parts = [*frame(), area("neu", corners, shifted(1000, 0))]
    used = Run(contexts=[{"L9": parts}])
    new = identity.observe(level, used.index(level), parts[-1]).model_copy(update={
        "around": tuple(Point(x=x, y=y) for x, y in ((90_000, 0), (90_000, 700), (95_000, 9000), (99_000, 100)))})

    def found(sure: bool) -> Any:
        return identity._compare(new, old, used, comparable=True, same_host=False, anchored=False, sure=sure)

    assert found(True)[1] == ("moved", "same_shape") and found(False) is None


def test_shifted_rerun_of_equal_neighbours_locks_only_the_deleted_one() -> None:
    # drei gleiche Küchenzeilen im Abstand von 1,2 m, die mittlere gelöscht, alles 1 m versetzt erkannt
    history, _ = run(base(), [free(f"k{i}", 4000, 3400 + 1200 * i, 1600, 600, source="plan") for i in range(3)])
    history = delete(history, "k1")
    parts = [*frame(shifted(800, 600)),
             *(free(f"n{i}", 4800, 4000 + 1200 * i, 1600, 600, source="plan") for i in range(3))]
    history, _ = run(history, parts, "L9", storey("L9", 1))
    assert raised(history).keys() == {"n1"}


# Typwechsel mit Versatz

@pytest.mark.parametrize("place", [None, shifted(0, 0)], ids=["L1", "L9"])
@pytest.mark.parametrize("move", [(0, 900), (900, 800), (1900, -300)])
@pytest.mark.parametrize("kind", ["wall", "opening"])
@pytest.mark.parametrize("back", [False, True])
def test_type_change_with_an_offset(place: Any, move: tuple[int, int], kind: str, back: bool) -> None:
    at = shifted(*move)
    corners, ends = box(1500, 4500, 900, 600), ((1500, 4800), (2400, 4800))
    if back:
        history = rerun(line(kind, "alt", *ends), [area("neu", corners, at)], place)
    else:
        history = rerun([area("alt", corners)], line(kind, "neu", *ends, at), place)
    assert "neu" not in ids(history) and {"other_type", "moved"} <= set(raised(history)["neu"].reasons)


def test_type_change_far_away_or_of_another_length_is_new() -> None:
    old = [area("alt", box(1500, 4000, 1600, 700))]
    for a, b in (((1500, 6900), (3100, 6900)), ((1500, 4350), (1800, 4350)), ((1500, 4000), (3900, 4000))):
        assert "neu" in ids(rerun(old, line("wall", "neu", a, b)))


# Fläche auf ihrer Kante

@pytest.mark.parametrize("place", [None, shifted(0, 0), TURNED, jitter(2, 20, rotated(200, -40_000, 0))],
                         ids=["L1", "L9", "gedreht 33", "gedreht 200"])
@pytest.mark.parametrize("w,d", [(900, 600), (1600, 700), (1200, 2000), (2400, 600)])
@pytest.mark.parametrize("side", [0, 1, 2, 3])
@pytest.mark.parametrize("kind", ["wall", "opening"])
def test_area_returns_on_one_of_its_edges(place: Any, w: int, d: int, side: int, kind: str) -> None:
    corners = box(1000, 4500, w, d)
    new = line(kind, "neu", corners[side], corners[(side + 1) % 4], place or shifted(0, 0))
    history = rerun([area("alt", corners, kind=(free, stair)[side % 2])], new, place)
    assert "neu" not in ids(history) and "other_type" in raised(history)["neu"].reasons


@pytest.mark.parametrize("place", [None, TURNED], ids=["L1", "gedreht"])
def test_wall_returns_as_an_area_beside_it(place: Any) -> None:
    corners = box(4200, 4000, 1600, 1400)
    history = rerun(line("wall", "alt", *corners[:2]), [area("neu", corners, place or shifted(0, 0))], place)
    assert "neu" not in ids(history) and "on_edge" in raised(history)["neu"].reasons


@pytest.mark.parametrize("place", [None, TURNED], ids=["L1", "gedreht"])
@pytest.mark.parametrize("side", range(6))
def test_all_outer_edges_of_an_l_form_count(place: Any, side: int) -> None:
    new = line("wall", "neu", L_FORM[side], L_FORM[(side + 1) % 6], place or shifted(0, 0))
    # Zwischenpunkte teilen eine Kante nicht
    ring = (*L_FORM[:1], (2300, 3510), *L_FORM[1:])
    assert "neu" in raised(rerun([area("alt", ring)], new, place))


@pytest.mark.parametrize("side", range(8))
def test_all_edges_of_a_u_form_count(side: int) -> None:
    ring = ((1000, 3500), (4000, 3500), (4000, 5900), (3200, 5900), (3200, 4200), (1900, 4200), (1900, 5500), (1000, 5500))
    assert "neu" in raised(rerun([area("alt", ring)], line("wall", "neu", ring[side], ring[(side + 1) % 8])))


def test_two_areas_sharing_only_an_edge_are_different() -> None:
    old, new = area("alt", box(1000, 4500, 1600, 700)), area("neu", box(1000, 4500, 1600, 2400), kind=stair)
    assert "neu" in ids(rerun([old], [new]))


def test_longest_edge_of_an_l_form_is_a_fitting_length() -> None:
    # Schenkel gleich lang: 2000 ist kürzer als die Seite des flächengleichen Rechtecks
    ring = ((1000, 3500), (3000, 3500), (3000, 4100), (1600, 4100), (1600, 5500), (1000, 5500))
    history = rerun([area("alt", ring)], line("wall", "neu", (1000, 4500), (3000, 4500)))
    assert {"other_type", "same_place"} <= set(raised(history)["neu"].reasons)
    assert "on_edge" not in raised(history)["neu"].reasons


def test_edges_follow_a_calibration() -> None:
    history, _ = run(base(), [free("k", 1000, 4500, 1600, 700)])
    history = calibrate(delete(history, "k"), "c", 7400)
    (mark,) = history.head.snapshot.deletions
    assert mark.sightings[0].edges[:2] == (Point(x=2000, y=9000), Point(x=5200, y=9000))
    history, _ = run(history, line("wall", "neu", (2000, 9000), (5200, 9000)))
    assert "on_edge" in raised(history)["neu"].reasons


@pytest.mark.parametrize("place", [shifted(0, 0), shifted(0, -600), TURNED])
def test_walls_and_doors_beside_a_deleted_kitchen_are_created(place: Any) -> None:
    # Küche so lang wie die bestehende Wand h0_0, an der sie stand
    history, _ = run(base(), [free("k", 100, 100, 3500, 1300, source="plan")])
    history = delete(history, "k")
    parts = [p for p in plan("r", place).values() if p.type != "space"]
    history, done = run(history, [*parts, area("rk", box(100, 100, 3500, 1300), place)], "L9", storey("L9", 1))
    assert raised(history).keys() == {"rk"}


@pytest.mark.parametrize("place", [None, shifted(0, 0), TURNED], ids=["L1", "L9", "gedreht"])
def test_line_across_an_edge_is_new(place: Any) -> None:
    # so lang wie die kurze Kante und auf deren Mitte, aber quer dazu
    new = line("wall", "neu", (3050, 4850), (3750, 4850), place or shifted(0, 0))
    assert "neu" in ids(rerun([area("alt", box(1000, 4500, 2400, 700))], new, place))


def test_complete_surroundings_on_an_edge_cannot_be_outvoted() -> None:
    corners = box(0, 0, 5000, 4000)
    history, _ = run(new_history("b", "x"), [node(f"n{k}", *p) for k, p in enumerate(corners)],
                     new_level=storey("L1", 0))
    history, _ = run(history, [area("k", box(1000, 700, 1600, 600))])
    (old,) = delete(history, "k").head.snapshot.deletions[0].sightings
    parts = [*(node(f"m{k}", *TURNED(*p)) for k, p in enumerate(corners)),
             *line("wall", "neu", (1000, 700), (2600, 700), TURNED)]
    used, empty = Run(contexts=[{"L1": parts}]), storey("L1", 0)
    found = identity._compare_types(identity.observe(empty, used.index(empty), parts[-1]), old, used, True)
    assert found is not None and "on_edge" in found[1] and found[2] == identity.AROUND_COMPARED


def test_edge_comparisons_count_towards_the_budget() -> None:
    history, _ = run(base(), [area("k", box(1000, 4500, 900, 600))])
    state = delete(history, "k").head.snapshot
    parts = line("wall", "neu", (20_000, 0), (22_000, 0))
    used = Run(contexts=[{"L1": parts}], base=state)
    assert match_deletion(state, state.levels[0], parts[-1], used) is None
    assert used.compared == identity.COMPARE_COST + 8


# Länge beim Typwechsel: Bereich zwischen langer Seite und Durchmesser

def sighting(corners: Any = None, length: int = 0) -> Sighting:
    if corners is None:
        return Sighting(element_type="wall", level_id="L1", geometry=(Point(x=0, y=0), Point(x=length, y=0)))
    points = tuple(Point(x=x, y=y) for x, y in corners)
    center, form = identity._shape(identity._hull(points))
    return Sighting(element_type="stair", level_id="L1", geometry=identity._box(points), center=center, form=form)


@pytest.mark.parametrize("length,fits", [(700, False), (820, True), (900, True), (1100, True), (1270, True), (1380, True),
                                         (1500, False)])
@pytest.mark.parametrize("w,d", [(900, 900), (930, 890)])
def test_length_range_of_an_almost_square_area(length: int, fits: bool, w: int, d: int) -> None:
    """Auch für Vermerke ohne gespeicherte Kanten; 930 x 890 verrauscht wie erkannt."""
    noise = ((0, 0), (w, 25), (w - 30, d), (-20, d - 15)) if w != d else box(0, 0, w, d)
    a, b = sighting(noise), sighting(length=length)
    assert identity._similar_long(a, b) is identity._similar_long(b, a) is fits


def test_length_range_of_two_areas() -> None:
    # Bereiche 1600..1746 und 1800..1803: knapp nebeneinander, in beiden Richtungen passend
    a, b, c = sighting(box(0, 0, 1600, 700)), sighting(box(0, 0, 1800, 100)), sighting(box(0, 0, 2400, 100))
    assert identity._similar_long(a, b) and identity._similar_long(b, a)
    assert not identity._similar_long(a, c) and not identity._similar_long(c, a)


# Entfernte IDs und zurückgenommene Annahmen

def back(history: History) -> History:
    return undo(history, base_revision=history.head.id, user_id="u1", at=AT)


def take(history: History, conflict_id: str) -> History:
    return commit(history, ResolveConflict(conflict_id=conflict_id, choice="take_proposed", **user(history)))


def test_only_the_accepted_conflict_brings_its_id_back() -> None:
    history, first = run(without("o_h2_1"), [door("neu", "h2_1", 500)])
    history, second = run(history, [door("neu", "h2_1", 1500)])
    one, two = first.outcomes[0].conflict_id, second.outcomes[0].conflict_id
    assert one and two and one != two
    history = back(take(history, one))
    with pytest.raises(OperationRejected, match="vergeben"):
        take(history, two)
    assert "neu" in ids(take(history, one))


def test_a_rejected_find_does_not_reserve_the_id() -> None:
    history, done = run(without("o_h2_1"), [door("neu", "h2_1", 500)])
    cid = done.outcomes[0].conflict_id
    assert cid
    history = back(resolve(history, "neu", "keep_existing"))
    history = back(commit(history, AddElement(element=node("neu", 40_000, 0), level_id="L1", **user(history))))
    with pytest.raises(OperationRejected, match="vergeben"):
        take(history, cid)


def test_deleted_id_is_not_reused_for_another_type() -> None:
    history, done = run(without("o_h2_1"), [node("o_h2_1", 40_000, 0)])
    assert done.outcomes[0].result == "rejected" and "Entfernte ID" in str(done.outcomes[0].reason)


def test_corners_of_a_large_room_count_towards_the_budget() -> None:
    ring = [*((x, 0) for x in range(0, 20_000, 1000)), *((x, 5000 + x % 2000) for x in range(20_000, 0, -1000))]
    count = len(ring)
    parts = [*(node(f"n{k}", *p) for k, p in enumerate(ring)),
             *(wall(f"w{k}", f"n{k}", f"n{(k + 1) % count}") for k in range(count)),
             space("s", [(f"w{k}", f"n{k}", f"n{(k + 1) % count}") for k in range(count)])]
    history, done = run(new_history("b", "x"), parts, new_level=storey("L1", 0))
    assert done.status == "accepted"
    state = delete(history, "s").head.snapshot
    small = [*(node(f"m{k}", *p) for k, p in enumerate(box(50_000, 0, 3000, 2000))),
             *(wall(f"v{k}", f"m{k}", f"m{(k + 1) % 4}") for k in range(4)),
             space("neu", [(f"v{k}", f"m{k}", f"m{(k + 1) % 4}") for k in range(4)])]
    used = Run(contexts=[{"L1": small}], base=state)
    match_deletion(state, state.levels[0], small[-1], used)
    assert used.compared >= 2 * identity.COMPARE_COST + count * count // 50


# Bekannte Grenzen (README). Wird einer dieser Tests rot, ist die Grenze gefallen und das README anzupassen.

def test_limit_mirrored_plan_is_not_recognised() -> None:
    history = without("o_h2_1")
    parts = [p for p in plan("r", lambda x, y: (50_000 - x, y)).values() if p.type != "space"]
    history, _ = run(history, parts, "L9", storey("L9", 1))
    assert "ro_h2_1" in ids(history)


def test_limit_split_wall_in_a_displaced_run_is_not_recognised() -> None:
    history = without("s2_0", "s2_1", "o_h2_1", "h2_1")
    parts = [p for p in frame(TURNED) if p.id != "rh2_1"]
    parts += [node("m", *TURNED(7900, 3100)), wall("t1", "rn2_1", "m"), wall("t2", "m", "rn3_1")]
    history, _ = run(history, parts, "L9", storey("L9", 1))
    assert {"t1", "t2"} <= ids(history)
