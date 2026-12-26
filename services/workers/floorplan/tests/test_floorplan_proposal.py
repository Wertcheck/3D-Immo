"""Vorschläge erfüllen immer die Invarianten und bleiben ohne Massstab."""

import math

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from immo_floorplan import Analysis, Opening, PlanRejected, Room, Vertex, Wall, analyze_image, analyze_pdf, to_operations
from immo_model.history import History, Proposal, accept_proposal, commit, new_history
from immo_model.invariants import violations
from immo_model.model import Building, NodeRef, Source
from immo_model.operations import AddElement, AddSource, CalibrateScale, Operation
from synth import make_sample, style_of

AT = "2027-01-10T09:00:00Z"


def history() -> History:
    start = new_history("b1", "Haus")
    return commit(start, AddSource(author="user", user_id="u1", at=AT, base_revision=start.head.id, source=Source(id="src1", kind="floorplan")))


def propose(analysis: Analysis, base: History, level_id: str = "L1") -> tuple[Operation, ...]:
    return to_operations(analysis, base.head.snapshot, level_id, "src1", at=AT, base_revision=base.head.id)


def accept(base: History, operations: tuple[Operation, ...], number: int = 1) -> tuple[History, Proposal]:
    proposal = Proposal(id=f"p{number}", base_revision=base.head.id, author="pipeline", operations=operations,
                        source_ids=("src1",), scale="uncalibrated")
    return accept_proposal(base, proposal, user_id="u1", base_revision=base.head.id)


@pytest.mark.parametrize(("style", "seed", "form"), [
    ("voll", 1000, "pdf"), ("schraeg", 9001, "raster"), ("gedreht", 12000, "raster"), ("hohl_moebliert", 7002, "pdf")])
def test_real_run_is_accepted_and_can_be_calibrated(style: str, seed: int, form: str) -> None:
    sample = make_sample(seed, style_of(style, seed), form)
    analysis = (analyze_pdf if form == "pdf" else analyze_image)(sample.data)
    base = history()
    operations = propose(analysis, base)
    assert operations == propose(analysis, base)
    after, done = accept(base, operations)
    assert done.status == "accepted", [o for o in done.outcomes if o.result != "applied"]
    level = after.head.snapshot.levels[0]
    assert violations(after.head.snapshot) == []
    assert level.scale_status.value == "uncalibrated" and level.spaces and level.openings
    assert len(level.walls) == len(analysis.walls) and len(level.spaces) == len(analysis.rooms)
    assert not level.measurements
    for element in level.items():
        assert element.existence.provenance.source_id == "src1" and element.existence.verification == "unverified"
    wall = max(level.walls, key=lambda w: w.id)
    calibrated = commit(after, CalibrateScale(
        author="user", user_id="u1", at=AT, base_revision=after.head.id, level_id="L1", measurement_id="m1",
        first=NodeRef(node_id=wall.start_node), second=NodeRef(node_id=wall.end_node), value=4000))
    assert calibrated.head.snapshot.levels[0].scale_status.value == "calibrated"


def test_rotated_plan_becomes_axis_parallel() -> None:
    sample = make_sample(12000, style_of("gedreht", 12000), "raster")
    analysis = analyze_image(sample.data)
    assert abs(analysis.rotation_deg) > 0.5
    base = history()
    nodes = {o.element.id: o.element.position.value for o in propose(analysis, base)
             if isinstance(o, AddElement) and o.element.type == "node"}
    walls = [o.element for o in propose(analysis, base) if isinstance(o, AddElement) and o.element.type == "wall"]
    for w in walls:
        a, b = nodes[w.start_node], nodes[w.end_node]
        assert min(abs(a.x - b.x), abs(a.y - b.y)) <= 1


SQUARE = Analysis(
    unit="px", width=1000, height=1000,
    vertices=tuple(Vertex(x=x, y=y) for x, y in ((100, 100), (500, 100), (500, 400), (100, 400))),
    walls=tuple(Wall(start=k, end=(k + 1) % 4, thickness=20, exterior=True, confidence=0.9) for k in range(4)),
    openings=(Opening(wall=0, kind="window", offset=100, width=80, confidence=0.9),),
    rooms=(Room(rings=((0, 1, 2, 3),), confidence=0.9),))


def test_second_run_leaves_everything_else_alone() -> None:
    first, _ = accept(history(), propose(SQUARE, history()))
    before = first.head.snapshot.levels[0]
    with pytest.raises(PlanRejected, match="neue Etage"):
        propose(SQUARE, first)
    second, done = accept(first, propose(SQUARE, first, "L2"), 2)
    assert done.status == "accepted"
    assert next(x for x in second.head.snapshot.levels if x.id == "L1") == before
    levels = second.head.snapshot.levels
    assert len({x.index.value for x in levels}) == 2


def test_y_axis_points_up() -> None:
    operations = propose(SQUARE, history())
    ys = {o.element.position.value.y for o in operations if isinstance(o, AddElement) and o.element.type == "node"}
    assert ys == {9000, 6000}  # im Bild oben (100 px) liegt im Modell oben


def test_retired_ids_are_not_reused() -> None:
    base = history()
    ids = {o.element.id for o in propose(SQUARE, base) if isinstance(o, AddElement)} - {"L1"}
    building = base.head.snapshot.model_copy(update={"retired_ids": tuple(sorted(ids))})
    again = {o.element.id for o in to_operations(SQUARE, building, "L1", "src1", at=AT, base_revision="r") if isinstance(o, AddElement)}
    assert not ids & again


def test_refusals_and_empty() -> None:
    base = history()
    with pytest.raises(PlanRejected, match="Quelle"):
        to_operations(SQUARE, Building(id="b", name="x"), "L1", "src1", at=AT, base_revision="r")
    assert propose(Analysis(unit="px", width=10, height=10), base) == ()
    with pytest.raises(PlanRejected):
        to_operations(SQUARE, base.head.snapshot, "keine id!", "src1", at=AT, base_revision="r")


@st.composite
def analyses(draw: st.DrawFn) -> Analysis:
    """Beliebige, auch unsinnige Ergebnisse, wie sie ein defekter Analyseprozess liefern könnte."""
    count = draw(st.integers(2, 9))
    grid = st.integers(0, 6).map(lambda v: v * 40.0) | st.floats(-50, 300)
    number = st.integers(0, count - 1)
    pairs = draw(st.lists(st.tuples(number, number).filter(lambda p: p[0] != p[1]), min_size=1, max_size=14))
    size = st.floats(0.01, 400)
    return Analysis(
        unit=draw(st.sampled_from(["px", "pt"])), width=300, height=300, rotation_deg=draw(st.sampled_from([0.0, 2.3, -7.0])),
        vertices=tuple(Vertex(x=draw(grid), y=draw(grid)) for _ in range(count)),
        walls=tuple(Wall(start=a, end=b, thickness=draw(size), exterior=None, confidence=0.5) for a, b in pairs),
        openings=tuple(Opening(wall=draw(st.integers(0, len(pairs) - 1)), kind="door", offset=draw(st.floats(0, 300)), width=draw(size), confidence=0.5)
                       for _ in range(draw(st.integers(0, 5)))),
        rooms=tuple(Room(rings=tuple(tuple(draw(st.lists(number, min_size=3, max_size=6))) for _ in range(draw(st.integers(1, 2)))), confidence=0.5)
                    for _ in range(draw(st.integers(0, 3)))))


@settings(max_examples=300, deadline=None, database=None, suppress_health_check=[HealthCheck.too_slow])
@given(analyses())
def test_any_analysis_gives_valid_operations_or_refusal(analysis: Analysis) -> None:
    base = history()
    try:
        operations = propose(analysis, base)
    except PlanRejected:
        return
    if not operations:
        return
    after, done = accept(base, operations)
    assert done.status == "accepted", [o for o in done.outcomes if o.result != "applied"]
    assert violations(after.head.snapshot) == []


def test_json_round_trip() -> None:
    assert Analysis.model_validate_json(SQUARE.model_dump_json()) == SQUARE
    with pytest.raises(ValueError):
        Analysis.model_validate({**SQUARE.model_dump(), "walls": [{"start": 0, "end": 99, "thickness": 1, "exterior": None, "confidence": 1}]})
    assert math.isclose(sum(w.thickness for w in SQUARE.walls), 80)
