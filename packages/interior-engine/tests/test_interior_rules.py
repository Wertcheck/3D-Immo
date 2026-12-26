import json
import re
from typing import Any

import pytest
from immo_interior import (
    AddFurniture, AddLight, BesideAnchor, Budget, CenterAnchor, ClearSurface, FurnitureParams, InteriorRejected,
    LockFurniture, MoveFurniture, OnAnchor, Pose, RebaseVariant, RemoveFurniture, RemoveLight, RotateFurniture,
    SetBudget, SetFurnitureParams, SetLight, SetSurface, SurfaceTarget, Variant, WallAnchor, apply, check, rebase,
    resolve, suggest,
)
from immo_interior.operations import Operation
from immo_model import Building, Level, Meta, MoveNode, Sourced, Stair, commit, from_json, model_hash, replace
from immo_model import to_canonical_json
from immo_model import Point as MPoint
from immo_model.model import Mm, Outline
from interior_support import block, door, fresh, rectangle, ring_room
from pydantic import TypeAdapter
from support import USER, meta, node, room, space, wall

U: Any = {"author": "user"}
AI: Any = {"author": "assistant"}


def add(name: str, item: str, x: int, y: int, rot: float = 0, **more: Any) -> AddFurniture:
    pose = Pose(x=x, y=y, rotation_deg=rot) if "z" not in more else Pose(x=x, y=y, z=more.pop("z"), rotation_deg=rot)
    return AddFurniture(id=name, space_id="s1", item_id=item, pose=pose, **{**U, **more})


def codes(error: pytest.ExceptionInfo[InteriorRejected]) -> set[str]:
    return {v.code for v in error.value.violations} or {error.value.code}


def rejected(variant: Variant, building: Any, *ops: Any) -> set[str]:
    with pytest.raises(InteriorRejected) as error:
        apply(variant, building, *ops)
    return codes(error)


def soft(variant: Variant, building: Any) -> set[str]:
    return {v.code for v in check(variant, building).soft}


def test_touching_is_allowed_and_one_millimetre_more_is_not() -> None:
    b = rectangle()  # Innenmass 4800 x 3800 ab (100, 100)
    v = fresh(b)
    flush = add("a", "nightstand-m", 100 + 250, 100 + 200)
    assert check(apply(v, b, flush), b).valid
    assert rejected(v, b, add("a", "nightstand-m", 349, 300)) == {"collides_wall"}
    both = apply(v, b, flush, add("b", "nightstand-m", 850, 300))
    assert check(both, b).valid
    assert rejected(v, b, flush, add("b", "nightstand-m", 849, 300)) == {"collides_object"}


def test_outside_and_too_high() -> None:
    b = rectangle()
    assert rejected(fresh(b), b, add("a", "nightstand-m", 9000, 9000)) == {"outside_room"}
    assert "too_high" in rejected(fresh(b), b, add("a", "bookshelf-l", 2000, 2000, z=700))


def test_reflex_corner_is_solid() -> None:
    b = ring_room([(0, 0), (6000, 0), (6000, 2500), (2500, 2500), (2500, 5000), (0, 5000)])
    # das Eckquadrat der Aussenecke (2400..2500) gehört zur Wand
    assert rejected(fresh(b), b, add("a", "nightstand-m", 2400 - 249, 2400 - 199)) == {"collides_wall"}
    assert check(apply(fresh(b), b, add("a", "nightstand-m", 2150, 2200)), b).valid
    assert rejected(fresh(b), b, add("a", "nightstand-m", 4500, 4000)) == {"outside_room"}


def test_fixed_elements_block_only_at_their_height() -> None:
    b = rectangle(fixed=(block("k", 100, 100, 2100, 700, "kitchen", height=900),))
    assert rejected(fresh(b), b, add("a", "sideboard-m", 1000, 500)) == {"collides_fixed"}
    hung = AddFurniture(id="w", space_id="s1", item_id="kitchen-wall-m", **U, pose=Pose(x=1000, y=275, rotation_deg=180))
    out = apply(fresh(b), b, hung)
    assert out.rooms["s1"].furniture[0].pose.z == 1400 and not soft(out, b)


def test_stairs_block_on_both_storeys_and_elevation_is_added() -> None:
    lower = rectangle().levels[0]
    m = meta()
    flight = Stair(id="t", existence=Meta(**m), from_level="L1", to_level="L2", outline=Sourced[Outline](
        value=tuple(MPoint(x=x, y=y) for x, y in ((100, 100), (1100, 100), (1100, 3000), (100, 3000))), **m))
    text = replace(lower, stairs=(flight,)).model_dump_json(by_alias=True)
    upper = Level.model_validate_json(re.sub(r'"(n\d|w\d|s1)"', r'"u-\1"', lower.model_dump_json(by_alias=True)))
    upper = replace(upper, id="L2", elevation=Sourced[Mm](value=2800, **m))
    b = Building(id="b1", name="Haus", levels=(Level.model_validate_json(text), upper))
    assert rejected(fresh(b), b, add("a", "stool-m", 800, 2000)) == {"collides_stair"}
    op = add("a", "stool-m", 800, 2000)
    assert rejected(fresh(b), b, op.model_copy(update={"space_id": "u-s1"})) == {"collides_stair"}
    free = add("a", "stool-m", 3000, 2000).model_copy(update={"space_id": "u-s1"})
    assert resolve(apply(fresh(b), b, free), b).objects[0]["z"] == 2800


@pytest.mark.parametrize(("hinge", "x", "blocked"), [
    ("start_left", 1030, True), ("start_left", 1870, False), ("end_left", 1870, True), ("end_left", 1030, False),
    ("start_right", 1030, False), (None, 1030, True), (None, 1870, True)])
def test_door_swing_follows_hinge(hinge: str | None, x: int, blocked: bool) -> None:
    """Tür 1000-1900 in w0; der Raum liegt links. Kleiner Hocker nahe der freien Ecke des Schwenkquadrats."""
    b = rectangle(5000, 4000, door("o", "w0", 1000, hinge=hinge))
    op = add("a", "stool-bar", x, 970, params=FurnitureParams(width=360, depth=360))
    if blocked:
        assert rejected(fresh(b), b, op) == {"door_swing"}
    else:
        assert "opening_blocked" in soft(apply(fresh(b), b, op), b)


def test_window_opening_access_and_mounting_warn() -> None:
    b = rectangle(5000, 4000, door("f", "w0", 1000, 1200, kind="window", sill=900, height=1200))
    low, high = add("a", "tv-board-s", 1600, 300, 180), add("a", "bookshelf-l", 1600, 250, 180)
    assert not soft(apply(fresh(b), b, low), b)
    assert soft(apply(fresh(b), b, high), b) == {"window_blocked"}
    close = apply(fresh(b), b, add("a", "wardrobe-s", 3000, 400, 180), add("b", "dresser-s", 3000, 1200, 180))
    assert "access_blocked" in soft(close, b)
    assert soft(apply(fresh(b), b, add("a", "picture-m", 2500, 2000)), b) == {"not_mounted"}


def test_passage_between_doors() -> None:
    b = rectangle(6000, 2100, door("d1", "w3", 600, hinge="start_right"), door("d2", "w1", 600, hinge="start_right"))
    for depth, narrow in ((1200, False), (1320, True)):  # lichte Tiefe 1900: Rest 700 oder 580
        op = add("a", "kitchen-island-m", 3000, 100 + depth // 2, 90, params=FurnitureParams(width=depth))
        found = check(apply(fresh(b), b, op), b).soft
        assert any(v.code == "passage_narrow" and v.element_ids == ("d1", "d2") for v in found) == narrow


def test_stools_and_rugs_do_not_block_the_way() -> None:
    b = rectangle(6000, 2100, door("d1", "w3", 600, hinge="start_right"), door("d2", "w1", 600, hinge="start_right"))
    v = apply(fresh(b), b, add("r", "rug-m", 3000, 1030), add("t", "coffee-table-s", 3000, 500))
    assert check(v, b).valid and "passage_narrow" not in soft(v, b)


def test_budget_warns_but_does_not_block() -> None:
    b = rectangle()
    v = apply(fresh(b), b, SetBudget(budget=Budget(limit=600), **U), add("a", "sofa-m", 2000, 2000))
    report = check(v, b)
    assert report.valid and report.budget.status == "tight" and soft(v, b) >= {"budget"}
    over = apply(v, b, SetBudget(budget=Budget(limit=100), **U))
    assert check(over, b).budget.status == "over"
    assert check(apply(v, b, SetBudget(budget=None, **U)), b).budget.status == "none"


def test_uncalibrated_locks_placement_and_budget_but_not_surfaces() -> None:
    b = rectangle(scale="uncalibrated")
    v = fresh(b)
    assert rejected(v, b, add("a", "sofa-m", 2000, 2000)) == {"not_calibrated"}
    assert rejected(v, b, SetBudget(budget=Budget(limit=5000), **U)) == {"not_calibrated"}
    assert rejected(v, b, AddLight(id="l", space_id="s1", item_id="ceiling-lamp-m", anchor=CenterAnchor(), **U)) == {
        "not_calibrated"}
    with pytest.raises(InteriorRejected, match="not_calibrated"):
        suggest(v, b, "s1", "Wohnzimmer")
    out = apply(v, b, SetSurface(space_id="s1", target=SurfaceTarget(surface="floor"), material_id="oak", **U))
    assert check(out, b).budget.status == "locked" and resolve(out, b).surfaces


def test_locked_is_untouchable_for_assistant() -> None:
    b = rectangle()
    v = apply(fresh(b), b, add("a", "sofa-m", 2000, 2000), LockFurniture(id="a", locked=True, **U))
    before = v.rooms["s1"].furniture
    attempts: list[Any] = [
        RemoveFurniture(id="a", **AI), MoveFurniture(id="a", pose=Pose(x=2100, y=2000), **AI),
        RotateFurniture(id="a", rotation_deg=90, **AI), SetFurnitureParams(id="a", params=FurnitureParams(), **AI)]
    for op in attempts:
        assert rejected(v, b, op) == {"locked"}
    for op in (LockFurniture(id="a", locked=False, **AI), SetBudget(budget=None, **AI),
               RebaseVariant(building_revision_id="r", **AI)):
        assert rejected(v, b, op) == {"forbidden"}
    assert v.rooms["s1"].furniture == before
    assert apply(v, b, MoveFurniture(id="a", pose=Pose(x=2100, y=2000), **U)).rooms["s1"].furniture[0].locked


def test_operations_are_atomic_and_versioned() -> None:
    b = rectangle()
    v = apply(fresh(b), b, add("a", "sofa-m", 2000, 2000))
    assert v.revision == 1
    assert rejected(v, b, RemoveFurniture(id="a", **U), add("b", "sofa-m", 0, 0)) == {"collides_wall", "outside_room"}
    assert [f.id for f in v.rooms["s1"].furniture] == ["a"]
    # Tausch zweier Plätze: nur der Endstand zählt
    two = apply(v, b, add("b", "sofa-m", 2000, 3300))
    swapped = apply(two, b, MoveFurniture(id="a", pose=Pose(x=2000, y=3300), **U),
                    MoveFurniture(id="b", pose=Pose(x=2000, y=2000), **U))
    assert check(swapped, b).valid
    assert rejected(v, b, add("a", "stool-m", 4000, 1000)) == {"invalid"}
    assert apply(v, b, RemoveFurniture(id="a", **U)).rooms == {}


def test_params_items_and_lights_are_checked() -> None:
    b = rectangle()
    v = fresh(b)
    assert rejected(v, b, add("a", "sofa-m", 2000, 2000, params=FurnitureParams(width=9000))) == {"invalid_params"}
    assert rejected(v, b, add("a", "sofa-m", 2000, 2000, params=FurnitureParams(material_id="tile_white"))) == {
        "unknown_material"}
    assert rejected(v, b, add("a", "nix", 2000, 2000)) == {"unknown_item"}
    assert rejected(v, b, add("a", "ceiling-lamp-m", 2000, 2000)) == {"unknown_item"}
    lit = apply(v, b, AddLight(id="l", space_id="s1", item_id="ceiling-lamp-m", anchor=CenterAnchor(), **U))
    lamp = lit.rooms["s1"].lights[0]
    assert lamp.pose.z == 2500 - 120 and lamp.lumens == 2800
    assert apply(lit, b, SetLight(id="l", kelvin=4000, **U)).rooms["s1"].lights[0].kelvin == 4000
    assert rejected(lit, b, SetLight(id="l", lumens=20_000, **U)) == {"invalid_params"}
    assert apply(lit, b, RemoveLight(id="l", **U)).rooms == {}


def test_surfaces() -> None:
    b = rectangle()
    left = SurfaceTarget(surface="wall", wall_id="w0", side="left")
    v = apply(fresh(b), b, SetSurface(space_id="s1", target=left, material_id="sage", **U))
    v = apply(v, b, SetSurface(space_id="s1", target=left, material_id="navy", **U))
    assert [s["materialId"] for s in resolve(v, b).surfaces] == ["navy"]
    other = SurfaceTarget(surface="wall", wall_id="w0", side="right")
    assert rejected(v, b, SetSurface(space_id="s1", target=other, material_id="sage", **U)) == {"unknown_surface"}
    assert rejected(v, b, SetSurface(space_id="s1", target=left, material_id="oak", **U)) == {"unknown_material"}
    assert apply(v, b, ClearSurface(space_id="s1", target=left, **U)).rooms == {}


def test_anchors() -> None:
    b = rectangle()
    ops: list[Any] = [
        AddFurniture(id="sofa", space_id="s1", item_id="sofa-m", anchor=WallAnchor(wall_id="w0"), **U),
        AddFurniture(id="table", space_id="s1", item_id="coffee-table-m", **U,
                     anchor=BesideAnchor(target="sofa", side="front", gap=400)),
        AddFurniture(id="rug", space_id="s1", item_id="rug-m", anchor=OnAnchor(target="table"), **U),
        AddFurniture(id="tv", space_id="s1", item_id="tv-m", anchor=WallAnchor(opposite_to="sofa"), **U),
        AddFurniture(id="left", space_id="s1", item_id="side-table-s", anchor=BesideAnchor(target="sofa", side="left"), **U),
        AddLight(id="lamp", space_id="s1", item_id="table-lamp-s", anchor=OnAnchor(target="left"), **U)]
    v = apply(fresh(b), b, *ops)
    at = {o.id: o.pose for _, o in v.objects()}
    assert (at["sofa"].x, at["sofa"].y, at["sofa"].rotation_deg) == (2500, 550, 180)
    assert (at["table"].x, at["table"].y) == (2500, 1000 + 400 + 275) and at["rug"].x == 2500
    assert (at["tv"].x, at["tv"].y, at["tv"].z, at["tv"].rotation_deg) == (2500, 3860, 900, 0)
    # Betrachter vor dem Sofa blickt nach -Y: links ist +X
    assert at["left"].x == 2500 + 950 + 200 and at["lamp"].z == 500
    assert check(v, b).valid
    assert rejected(v, b, AddFurniture(id="x", space_id="s1", item_id="stool-m", anchor=OnAnchor(target="nix"), **U)) == {
        "unknown_object"}
    assert rejected(v, b, AddFurniture(id="x", space_id="s1", item_id="sofa-m", **U,
                                       anchor=WallAnchor(wall_id="w0", side="right"))) == {"no_space"}


def test_building_change_needs_rebase_and_keeps_everything() -> None:
    history = room()
    b = history.head.snapshot
    v = apply(fresh(b), b, add("a", "bookshelf-l", 3000, 2750), add("b", "stool-m", 700, 2000),
              SetSurface(space_id="s1", target=SurfaceTarget(surface="wall", wall_id="w3", side="left"),
                         material_id="sage", **U))
    moved = history
    for n, x in (("n3", 4000), ("n4", 0)):
        moved = commit(moved, MoveNode(node_id=n, position=MPoint(x=x, y=2500), base_revision=moved.head.id, **USER))
    new = moved.head.snapshot
    assert check(v, new).stale and not check(v, new).valid
    assert rejected(v, new, RemoveFurniture(id="b", **U)) == {"stale_building"}
    r = rebase(v, new, moved.head.id)
    assert (r.building_revision_id, r.building_hash) == (moved.head.id, model_hash(new))
    assert r.rooms == v.rooms
    report = check(r, new)
    assert not report.stale and {i for x in report.hard for i in x.instance_ids} == {"a"}
    assert [i.valid for i in resolve(r, new).instances] == [False, True]
    # Unbeteiligtes bleibt bearbeitbar, das Ungültige nur in eine gültige Lage
    apply(r, new, MoveFurniture(id="b", pose=Pose(x=800, y=2000), **U))
    assert rejected(r, new, MoveFurniture(id="a", pose=Pose(x=3000, y=2740), **U))
    assert check(apply(r, new, MoveFurniture(id="a", pose=Pose(x=3000, y=2250), **U)), new).valid


def test_orphans_are_reported_not_deleted() -> None:
    b = rectangle()
    v = apply(fresh(b), b, add("a", "stool-m", 2000, 2000),
              SetSurface(space_id="s1", target=SurfaceTarget(surface="wall", wall_id="w3", side="left"),
                         material_id="sage", **U))
    empty = b.model_copy(update={"levels": (b.levels[0].model_copy(update={"spaces": ()}),)})
    r = rebase(v, empty, "rev_2")
    report = check(r, empty)
    assert not report.valid and [o.kind for o in report.orphans] == ["space"]
    assert resolve(r, empty).omitted == ("a",) and r.rooms == v.rooms
    assert apply(r, empty, RemoveFurniture(id="a", **U)).rooms["s1"].furniture == ()


def test_json_and_immutability() -> None:
    b = rectangle()
    v = apply(fresh(b), b, add("a", "sofa-m", 2000, 2000, 90), SetBudget(budget=Budget(limit=900), **U))
    text = v.model_dump_json(by_alias=True)
    assert '"buildingRevisionId"' in text and '"rooms":{"s1":' in text
    assert Variant.model_validate_json(text) == v
    with pytest.raises(TypeError):
        v.rooms["s2"] = v.rooms["s1"]  # type: ignore[index]
    parsed = TypeAdapter(Operation).validate_json(
        '{"type":"AddFurniture","author":"user","id":"x","spaceId":"s1","itemId":"sofa-m","anchor":{"at":"center"}}')
    assert check(apply(fresh(b), b, parsed), b).valid


def test_resolve_matches_object_box() -> None:
    b = rectangle()
    v = apply(fresh(b), b, add("a", "sofa-m", 2000, 2000, 90, params=FurnitureParams(material_id="linen")),
              AddLight(id="l", space_id="s1", item_id="ceiling-lamp-m", anchor=CenterAnchor(), **U))
    out = resolve(v, b)
    assert out.objects[0] == {"x": 2000, "y": 2000, "z": 0, "width": 1900, "depth": 900, "height": 850,
                              "rotation_deg": 90.0, "color": (0xD8, 0xCD, 0xB9), "shape": "sofa"}
    assert [i.id for i in out.instances] == ["a", "l"] and out.lights[0]["kelvin"] == 2700


def test_changed_params_are_checked_against_rules() -> None:
    b = rectangle()
    v = apply(fresh(b), b, add("a", "nightstand-m", 350, 300))
    assert rejected(v, b, SetFurnitureParams(id="a", params=FurnitureParams(width=502), **U)) == {"collides_wall"}
    assert check(apply(v, b, SetFurnitureParams(id="a", params=FurnitureParams(width=480), **U)), b).valid


def test_room_height_is_exact() -> None:
    b = rectangle()
    assert check(apply(fresh(b), b, add("a", "stool-m", 2000, 2000, z=2050)), b).valid
    assert rejected(fresh(b), b, add("a", "stool-m", 2000, 2000, z=2051)) == {"too_high"}


@pytest.mark.parametrize(("hinge", "hit"), [("start_right", 1030), ("end_right", 1870)])
def test_door_swing_when_room_is_right_of_the_wall(hinge: str, hit: int) -> None:
    """Wie oben, aber w0 läuft entgegen dem Umlauf; der Raum liegt rechts der Wand, Öffnung bei x 1000-1900."""
    level = rectangle(5000, 4000, door("o", "w0", 3100, hinge=hinge)).levels[0]
    data = json.loads(level.model_dump_json(by_alias=True))
    data["walls"][0].update(startNode="n1", endNode="n0")
    data["spaces"][0]["boundary"]["value"][0][0]["side"] = "right"
    b = Building(id="b1", name="Haus", levels=(Level.model_validate_json(json.dumps(data)),))
    assert from_json(to_canonical_json(b)) == b
    # start liegt jetzt bei x = 1900
    hit, free = 2900 - hit, hit
    small = FurnitureParams(width=360, depth=360)
    assert rejected(fresh(b), b, add("a", "stool-bar", hit, 970, params=small)) == {"door_swing"}
    assert check(apply(fresh(b), b, add("a", "stool-bar", free, 970, params=small)), b).valid


def test_light_output_is_limited_when_adding() -> None:
    b = rectangle()
    lamp = AddLight(id="l", space_id="s1", item_id="ceiling-lamp-m", anchor=CenterAnchor(), lumens=5600, **U)
    assert check(apply(fresh(b), b, lamp), b).valid
    assert rejected(fresh(b), b, lamp.model_copy(update={"lumens": 5601})) == {"invalid_params"}


def test_hole_in_room_is_outside() -> None:
    """Innenhof 2000 x 2000 mitten im Raum."""
    inner = [(2000, 2000), (2000, 4000), (4000, 4000), (4000, 2000)]
    base = rectangle(6000, 6000).levels[0]
    ring = [(f"h{i}", f"m{i}", f"m{(i + 1) % 4}") for i in range(4)]
    outer = base.spaces[0].boundary
    boundary = outer.model_copy(update={"value": (*outer.value, *space("x", ring).boundary.value)})
    b = Building(id="b1", name="Haus", levels=(replace(
        base, nodes=(*base.nodes, *(node(f"m{i}", *p) for i, p in enumerate(inner))),
        walls=(*base.walls, *(wall(*r) for r in ring)),
        spaces=(base.spaces[0].model_copy(update={"boundary": boundary}),)),))
    assert from_json(to_canonical_json(b)) == b
    assert rejected(fresh(b), b, add("a", "stool-m", 3000, 3000)) == {"outside_room"}
    assert rejected(fresh(b), b, add("a", "stool-m", 1700, 3000)) == {"collides_wall"}
    assert rejected(fresh(b), b, add("a", "stool-m", 1800, 3000)) == {"collides_wall", "outside_room"}  # über der Achse
    assert check(apply(fresh(b), b, add("a", "stool-m", 1600, 3000)), b).valid
    done = apply(fresh(b), b, *suggest(fresh(b), b, "s1", "Wohnzimmer").operations)
    assert check(done, b).valid and len(done.rooms["s1"].furniture) > 3


def test_rebase_only_first_and_only_by_user() -> None:
    b = rectangle()
    late: Any = {"building_revision_id": "r"}
    first = add("a", "stool-m", 2000, 2000)
    assert rejected(fresh(b), b, first, RebaseVariant(**late, **AI)) == {"forbidden"}
    assert rejected(fresh(b), b, first, RebaseVariant(**late, **U)) == {"invalid_operation"}


def test_chairs_fit_under_tables() -> None:
    """Tisch 1400 x 800 x 750 um (2500, 2000): Kante bei y 1600, Beine 80, Platte ab 690. Stuhl 450 x 520, Lehne 60."""
    b = rectangle()
    table = add("t", "dining-table-m", 2500, 2000)

    def with_chair(y: int, x: int = 2500, rot: float = 180, item: str = "dining-chair-m", **more: Any) -> set[str]:
        try:
            v = apply(fresh(b), b, table, add("c", item, x, y, rot, **more))
        except InteriorRejected as error:
            return {x.code for x in error.violations}
        assert check(v, b).valid
        return set()

    hit = {"collides_object"}
    assert with_chair(1600 + 200) == set()  # Lehne steht genau an der Kante
    assert with_chair(1600 + 201) == hit  # Lehne ragt durch die Platte
    assert with_chair(1600 + 200, rot=0) == hit  # verkehrt herum
    assert with_chair(1800, x=1800 + 80 + 225) == set() and with_chair(1800, x=1800 + 79 + 225) == hit  # Bein
    assert with_chair(2000, item="stool-m") == set() and with_chair(2000, item="stool-bar") == hit
    assert with_chair(2000, item="nightstand-m", rot=0) == hit  # nur Sitze
    assert with_chair(1600 + 200, z=231) == hit and with_chair(1600 + 200, z=230) == set()
    low = add("t", "kids-table-s", 2500, 2000)  # Platte ab 450, Sitz 460
    assert rejected(fresh(b), b, low, add("c", "dining-chair-m", 2500, 1800, 180)) == hit
    # Bezug auf die geänderte Höhe: Bürostuhl mit Armlehnen 650 passt nicht mehr
    desk = add("d", "desk-l", 2500, 2000, params=FurnitureParams(height=689))
    chair = add("c", "office-chair-m", 2500, 1625, 180)
    assert rejected(fresh(b), b, desk, chair) == hit
    assert check(apply(fresh(b), b, add("d", "desk-l", 2500, 2000), chair), b).valid


def test_two_chairs_under_one_table_still_collide() -> None:
    b = rectangle()
    ops = [add("t", "dining-table-m", 2500, 2000), add("c", "dining-chair-m", 2500, 1800, 180),
           add("e", "dining-chair-m", 2500, 2200)]
    assert rejected(fresh(b), b, *ops) == {"collides_object"}
