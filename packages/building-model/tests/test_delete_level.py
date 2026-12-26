"""P4-004: DeleteLevel. Eine verworfene Etage lässt sich neu übernehmen; vorher einzeln Gelöschtes bleibt geschützt."""

from typing import Any

import pytest

from immo_model import (
    AddElement, CalibrateScale, DeleteElement, DeleteLevel, History, MoveNode, NodeRef, OperationRejected,
    Point, Proposal, SetAttribute, all_conflicts, commit, element_ids, from_json, new_history, replace, restore,
    to_canonical_json, unchecked_deletions, undo, violations,
)
from immo_model import operations
from immo_model.operations import apply_operation
from plan import plan, rotated, run, scaled, shifted, storey
from support import AT, stem
from test_identity import base, delete, free, ids, raised, resolve, user, without
from test_identity_review import stair

ROOM = ("s2_0", "s2_1", "o_h2_1", "h2_1")


def drop(history: History, level_id: str = "L1", **extra: Any) -> History:
    return commit(history, DeleteLevel(level_id=level_id, **user(history, **extra)))


def back(history: History) -> History:
    return undo(history, base_revision=history.head.id, user_id="u1", at=AT)


def draft(scale: str = "uncalibrated") -> History:
    """Automatisch angelegte, unbestätigte Etage."""
    return run(new_history("b1", "Haus"), list(plan(source=None).values()), "L1", storey("L1", 0, scale), scale=scale)[0]


def again(history: History, parts: list[Any], scale: str, tag: str = "L9") -> tuple[History, Proposal]:
    return run(history, parts, tag, storey(tag, 0, scale), scale=scale)


# Verwerfen und neu übernehmen

@pytest.mark.parametrize("scale", ["calibrated", "uncalibrated"])
def test_discarded_level_is_adopted_again_without_questions(scale: str) -> None:
    history = drop(draft(scale))
    state = history.head.snapshot
    assert state.levels == () and state.deletions == () and violations(state) == []
    assert from_json(to_canonical_json(state)) == state
    history, done = again(history, list(plan("r", source=None).values()), scale)
    assert done.status == "accepted" and not raised(history) and unchecked_deletions(history, done) == ()


@pytest.mark.parametrize("scale", ["calibrated", "uncalibrated"])
@pytest.mark.parametrize("place", [shifted(0, 0), rotated(30, 9000)], ids=["gleich", "gedreht"])
def test_earlier_deletions_still_protect(scale: str, place: Any) -> None:
    history = drop(delete(draft(scale), *ROOM))
    assert len(history.head.snapshot.deletions) == len(ROOM)
    history, _ = again(history, list(plan("r", place, None).values()), scale)
    assert "rh2_1" not in ids(history) and stem(raised(history)["rh2_1"]) == "del:h2_1"
    assert {"rs2_0", "rs2_1", "ro_h2_1"}.isdisjoint(ids(history))
    # mit Massstab fehlen die bestehenden Nachbarn als Gegenprobe: mehr Rückfragen, aber nicht je Element
    assert len(raised(history)) <= (1 if scale == "uncalibrated" else 4) * len(ROOM)


def test_deleted_unit_of_a_missing_level_is_found_or_named() -> None:
    history = draft("calibrated")
    history = drop(delete(run(history, [free("k", 4200, 4000, source=None)])[0], "k"))
    drawing = scaled(40, 7000)
    parts = list(plan("r", drawing, None, size=40).values())
    # so weit anders, dass die Umgebung nicht mehr reicht
    gone = {"rn1_1", "rn2_1", "rn1_2", "rn2_2"}
    walls = {p.id for p in parts if p.type == "wall" and not {p.start_node, p.end_node} & gone}
    parts = [p for p in parts if p.type == "node" and p.id not in gone or p.id in walls]
    unit = free("neu", 1680 + 7000, 1600, 640, 280, source=None)
    history, done = again(history, [*parts, unit], "uncalibrated")
    named = {u.deletion_id: u.level_id for u in unchecked_deletions(history, done)}
    assert "neu" in raised(history) or list(named.values()) == ["L1"]


def test_marks_keep_the_last_position_before_the_level_goes() -> None:
    history = without("o_h2_1")
    history = commit(history, MoveNode(node_id="n2_1", position=Point(x=6100, y=3900), **user(history)))
    (before,), (mark,) = history.head.snapshot.deletions, drop(history, confirm_supersede=True).head.snapshot.deletions
    assert len(before.sightings) == 1 and len(mark.sightings) == 2
    assert mark.sightings[1].host[0] == Point(x=6100, y=3900)


# Rückgängig, IDs

def test_undo_and_redo() -> None:
    before = without("o_h2_1")
    gone = drop(before)
    assert gone.head.snapshot.levels == ()
    undone = back(gone)
    assert undone.head.snapshot.levels == before.head.snapshot.levels
    assert undone.head.snapshot.deletions == before.head.snapshot.deletions
    redone = back(undone)
    assert redone.head.snapshot.levels == () and redone.head.snapshot.deletions == gone.head.snapshot.deletions
    first = restore(gone, base().head.id, base_revision=gone.head.id, user_id="u1", at=AT)
    assert "o_h2_1" in ids(first) and first.head.snapshot.deletions == ()


def test_ids_stay_retired() -> None:
    before = base()
    history = drop(before)
    assert set(history.head.snapshot.retired_ids) >= element_ids(before.head.snapshot)
    history, done = run(history, list(plan().values()), new_level=storey("L1", 0))
    assert done.status == "rejected" and history.head.snapshot.levels == ()
    assert done.outcomes[0].reason == "Entfernte ID nicht wiederverwenden"


# Bestätigtes

def confirmed(history: History, kind: str) -> tuple[History, set[str]]:
    if kind == "value":
        return commit(history, SetAttribute(element_id="h0_0", field="thickness", value=240, **user(history))), {"h0_0"}
    if kind == "level":
        return commit(history, SetAttribute(element_id="L1", field="default_height", value=2600, **user(history))), {"L1"}
    return commit(history, CalibrateScale(
        level_id="L1", measurement_id="mm", first=NodeRef(node_id="n0_0"), second=NodeRef(node_id="n1_0"), value=3700,
        **user(history))), {"L1", "mm"}


@pytest.mark.parametrize("kind", ["value", "level", "scale"])
def test_confirmed_content_needs_confirmation(kind: str) -> None:
    history, named = confirmed(draft(), kind)
    with pytest.raises(OperationRejected) as error:
        drop(history)
    assert error.value.reason.startswith(f"Auf der Etage liegt Bestätigtes ({len(named)}): ")
    assert error.value.reason.endswith("; Bestätigung erforderlich") and all(i in error.value.reason for i in named)
    assert drop(history, confirm_supersede=True).head.snapshot.levels == ()


def test_only_users_and_only_existing_levels() -> None:
    history = base()
    who: dict[str, Any] = {"author": "assistant", "base_revision": history.head.id, "at": AT}
    with pytest.raises(OperationRejected, match="Nur als Nutzeraktion"):
        apply_operation(history.head.snapshot, DeleteLevel(level_id="L1", **who))
    with pytest.raises(OperationRejected, match="Etage n0_0 existiert nicht"):
        drop(history, "n0_0")
    with pytest.raises(OperationRejected, match="nur mit DeleteLevel"):
        commit(history, DeleteElement(element_id="L1", **user(history)))


def test_json_form() -> None:
    op = DeleteLevel.model_validate_json(
        '{"op":"DeleteLevel","levelId":"L1","confirmSupersede":true,"author":"user","userId":"u1",'
        f'"at":"{AT}","baseRevision":"r"}}')
    assert (op.level_id, op.confirm_supersede) == ("L1", True)


# Bezüge von aussen

def test_stairs_of_other_levels() -> None:
    history, _ = run(base(), [], new_level=storey("OG", 1))
    history, _ = run(history, [stair("t", 1000, 1000, 1000, 1700)])
    with pytest.raises(OperationRejected, match=r"Treppen anderer Etagen führen dorthin: \['t'\]"):
        drop(history, "OG")
    # die Treppe der gelöschten Etage selbst verschwindet mit ihr
    assert [x.id for x in drop(history).head.snapshot.levels] == ["OG"]
    assert [x.id for x in drop(delete(history, "t"), "OG").head.snapshot.levels] == ["L1"]


def test_open_conflicts_of_the_level_are_settled_without_a_decision(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(operations, "MAX_CONFLICTS", 1)
    history = without("o_h2_1", "o_v1_1")
    history, _ = run(history, list(plan("r").values()), "L9", storey("L9", 1))
    before = all_conflicts(history)
    assert len(history.head.snapshot.conflicts) == 1 and len(before) >= 2  # Rest ist ausgelagert
    marks = history.head.snapshot.deletions
    history = drop(history, "L9")
    after = all_conflicts(history)
    assert after.keys() == before.keys()
    assert {(c.status, c.resolution) for c in after.values()} == {("resolved", None)}
    assert history.head.snapshot.deletions == marks
    # die Frage kommt beim nächsten Lauf wieder
    again_, _ = run(history, list(plan("q").values()), "L8", storey("L8", 1))
    assert {"qo_h2_1", "qo_v1_1"}.isdisjoint(ids(again_))
    assert sum(c.status == "open" for c in all_conflicts(again_).values()) >= 2
    assert all_conflicts(back(history)) == before


def test_decided_conflicts_and_those_of_other_levels_stay() -> None:
    history = without("o_h2_1")
    history, _ = run(history, list(plan("r").values()), "L9", storey("L9", 1))
    history = resolve(history, "ro_h2_1", "keep_existing")
    decided = all_conflicts(history)
    assert all_conflicts(drop(history, "L9")) == decided
    open_, _ = run(without("o_h2_1"), list(plan("r").values()), "L9", storey("L9", 1))
    assert all_conflicts(drop(open_)) == all_conflicts(open_)


# Alte Vorschläge

def test_old_proposals() -> None:
    history = base()
    old = history.head.id
    dropped = drop(history)
    result, done = run(dropped, [free("k", 1000, 1000)], base=old)
    assert done.outcomes[0].reason == "Etage existiert nicht" and result.head.snapshot == dropped.head.snapshot
    # vor dem Neukalibrieren entstanden: der Massstab gilt auch dann nicht mehr, wenn die Etage inzwischen fehlt
    history = commit(history, CalibrateScale(
        level_id="L1", measurement_id="mm", first=NodeRef(node_id="n0_0"), second=NodeRef(node_id="n1_0"), value=7400,
        **user(history)))
    history = drop(history, confirm_supersede=True)
    result, done = run(history, [free("k", 1000, 1000)], "L9", storey("L9", 1), base=old)
    assert done.outcomes[0].result == "scale_blocked" and result.head.snapshot.levels == ()
    assert run(history, [free("k", 1000, 1000)], "L9", storey("L9", 1))[1].status == "accepted"


def test_batch_with_a_new_level() -> None:
    history = base()
    history = commit(history, DeleteLevel(level_id="L1", **user(history)),
                     AddElement(element=storey("L2", 0), **user(history)))
    assert [x.id for x in history.head.snapshot.levels] == ["L2"]


# P2-004: viele Verwerfungen

def test_many_discards_neither_block_deleting_nor_free_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    from immo_model import tolerances as lim
    monkeypatch.setattr(lim, "MAX_RETIRED_IDS", 100)
    history, seen = new_history("b1", "Haus"), set[str]()
    for k in range(4):
        parts = list(plan(f"r{k}", source=None).values())
        history, done = run(history, parts, f"L{k}", storey(f"L{k}", 0))
        assert done.status == "accepted"
        seen |= element_ids(history.head.snapshot)
        history = drop(history, f"L{k}")
    state = history.head.snapshot
    assert len(seen) > 300 and state.retired_hashes and len(state.retired_ids) <= 100
    assert all(map(state.is_retired, seen)) and not state.is_retired("neu")
    assert from_json(to_canonical_json(state)) == state
    history, done = run(history, list(plan("r0", source=None).values()), "L0", storey("L0", 0))
    assert done.status == "rejected" and history.head.snapshot == state
    # auch Undo hebt die Sperre nicht auf
    assert all(map(back(history).head.snapshot.is_retired, seen))


def test_superseded_measurement_of_a_removed_element_survives_packing(monkeypatch: pytest.MonkeyPatch) -> None:
    from immo_model import tolerances as lim
    from support import distance
    history = commit(base(), AddElement(level_id="L1", element=distance("m", "n0_0", "n1_0", 3700), **user(base())))
    monkeypatch.setattr(lim, "MAX_RETIRED_IDS", 0)
    history = delete(history, "s0_0", "o_h0_0", "o_v0_0", "h0_0", "v0_0")
    history = commit(history, DeleteElement(element_id="n0_0", **user(history, confirm_supersede=True)))
    state = history.head.snapshot
    assert state.retired_ids == () and violations(state) == [] and violations(replace(state, deletions=())) == []


def test_marks_are_frozen_with_one_index(monkeypatch: pytest.MonkeyPatch) -> None:
    from immo_model import identity
    built: list[str] = []
    monkeypatch.setattr(identity, "Index", lambda level: built.append(level.id) or operations.Index(level))
    drop(without("o_h2_1", "o_v1_1", "o_h0_0"))
    assert built == ["L1"]
