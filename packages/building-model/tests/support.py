from typing import Any

from immo_model import (
    AddElement, AddSource, History, Level, Measurement, Meta, Node, NodeRef, Opening, Point, Provenance,
    Source, Sourced, Space, BoundarySegment, Wall, commit, new_history,
)
from immo_model.model import Alignment, Completeness, OpeningKind, PosMm, Mm, NonNegMm, Rings, ScaleStatus, WallKind

AT = "2027-01-10T09:00:00Z"
USER: dict[str, Any] = {"author": "user", "user_id": "u1", "at": AT}
CORNERS = {"n1": (0, 0), "n2": (4000, 0), "n3": (4000, 3000), "n4": (0, 3000)}


def meta(method: str = "floorplan_extraction", verification: str = "unverified") -> dict[str, Any]:
    return {
        "provenance": Provenance.model_validate({"method": method, "created_at": AT}),
        "confidence": 0.5,
        "verification": verification,
    }


def node(i: str, x: int, y: int) -> Node:
    return Node(id=i, existence=Meta(**meta()), position=Sourced[Point](value=Point(x=x, y=y), **meta()))


def wall(i: str, a: str, b: str, thickness: int = 200) -> Wall:
    return Wall(
        id=i, existence=Meta(**meta()), start_node=a, end_node=b,
        thickness=Sourced[PosMm](value=thickness, **meta()), height=Sourced[PosMm](value=2500, **meta()),
        alignment=Sourced[Alignment](value="center", **meta()), kind=Sourced[WallKind](value="unknown", **meta()),
    )


def opening(i: str, host: str, offset: int, width: int) -> Opening:
    return Opening(
        id=i, existence=Meta(**meta()), host_wall=host, kind=Sourced[OpeningKind](value="door", **meta()),
        offset=Sourced[NonNegMm](value=offset, **meta()), width=Sourced[PosMm](value=width, **meta()),
        height=Sourced[PosMm](value=2000, **meta()), sill_height=Sourced[NonNegMm](value=0, **meta()),
    )


def level(i: str = "L1", scale: str = "calibrated") -> Level:
    return Level(
        id=i, existence=Meta(**meta()), index=Sourced[int](value=0, **meta()),
        elevation=Sourced[Mm](value=0, **meta()), default_height=Sourced[PosMm](value=2500, **meta()),
        scale_status=Sourced[ScaleStatus].model_validate({"value": scale, **meta()}),
        completeness=Sourced[Completeness](value="partial", **meta()),
    )


def space(i: str, loop: list[tuple[str, str, str]]) -> Space:
    rings = (tuple(BoundarySegment.model_validate(
        {"wall_id": w, "side": "left", "from_node": a, "to_node": b}) for w, a, b in loop),)
    return Space(
        id=i, existence=Meta(**meta()), name=Sourced[str](value="Raum", **meta()),
        usage=Sourced[str](value="living", **meta()), boundary=Sourced[Rings](value=rings, **meta()),
    )


def distance(i: str, a: str, b: str, value: int) -> Measurement:
    return Measurement(
        id=i, existence=Meta(**meta()), kind="distance", first=NodeRef(node_id=a), second=NodeRef(node_id=b),
        value=Sourced[PosMm](value=value, **meta()),
    )


def user_add(history: History, element: Any, level_id: str | None = "L1") -> History:
    return commit(history, AddElement(element=element, level_id=level_id, base_revision=history.head.id, **USER))


def room(author: str = "pipeline", scale: str = "calibrated") -> History:
    """Rechteckraum; pipeline: Inhalte bleiben ungeschützt (über Vorschlag), user: geschützt."""
    from immo_model import Proposal, accept_proposal

    elements = [node(i, *xy) for i, xy in CORNERS.items()]
    walls = [wall(f"w{k}", f"n{k}", f"n{k % 4 + 1}") for k in range(1, 5)]
    rest = [*elements, *walls, opening("o1", "w1", 500, 900),
            space("s1", [(f"w{k}", f"n{k}", f"n{k % 4 + 1}") for k in range(1, 5)])]
    history = new_history("b1", "Haus")
    if author == "user":
        history = user_add(history, level(scale=scale), None)
        for element in rest:
            history = user_add(history, element)
        return history
    base = history.head.id
    common: dict[str, Any] = {"author": "pipeline", "base_revision": base, "at": AT}
    ops = [AddElement(element=level(scale=scale), **common)]
    ops += [AddElement(element=e, level_id="L1", **common) for e in rest]
    proposal = Proposal(id="p0", base_revision=base, author="pipeline", operations=tuple(ops),
                        scale="uncalibrated" if scale == "uncalibrated" else "calibrated")
    history, done = accept_proposal(history, proposal, user_id="u1", base_revision=base)
    assert done.status == "accepted", done
    return history


__all__ = ["AT", "USER", "AddSource", "Source"]


def stem(conflict: Any) -> str | None:
    """Verweis auf den Löschvermerk ohne dessen Revisionsanteil: "del:<Element-ID>"."""
    return None if conflict.deletion_id is None else str(conflict.deletion_id).rsplit(":", 1)[0]
