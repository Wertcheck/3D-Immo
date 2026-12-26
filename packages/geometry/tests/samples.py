"""Kleine Modelle direkt aus Entitäten; jedes erfüllt die Invarianten."""

from __future__ import annotations

from math import cos, radians, sin
from typing import Any

from immo_model import (
    BoundarySegment, Building, FixedElement, Level, Meta, Node, Opening, Slab, Source, Sourced, Space, Stair, Wall,
)
from immo_model.invariants import violations

SECRET = "quelle-geheim"
META: dict[str, Any] = {"provenance": {"method": "floorplan_extraction", "created_at": "2027-01-10T09:00:00Z",
                                       "source_id": SECRET}, "confidence": 0.5}


def v(value: Any) -> dict[str, Any]:
    return {"value": value, **META}


def make(cls: Any, **fields: Any) -> Any:
    names = {k: Sourced[Any](**v(x)).model_dump() if k not in PLAIN else x for k, x in fields.items()}
    return cls.model_validate({"existence": Meta(**META).model_dump(), **names}, strict=False)


PLAIN = {"id", "start_node", "end_node", "host_wall", "from_level", "to_level", "scale_stamp", "nodes", "walls",
         "openings", "spaces", "slabs", "stairs", "fixed_elements"}


def pts(ring: Any) -> tuple[dict[str, int], ...]:
    return tuple({"x": x, "y": y} for x, y in ring)


def node(i: str, x: int, y: int) -> Node:
    return make(Node, id=i, position={"x": x, "y": y})  # type: ignore[no-any-return]


def wall(i: str, a: str, b: str, thickness: int = 200, height: int = 2500, alignment: str = "center") -> Wall:
    return make(Wall, id=i, start_node=a, end_node=b, thickness=thickness, height=height,  # type: ignore[no-any-return]
                alignment=alignment, kind="unknown")


def opening(i: str, host: str, offset: int, width: int, sill: int = 0, height: int = 2000, kind: str = "door",
            hinge: str | None = None) -> Opening:
    extra = {} if hinge is None else {"hinge": hinge}
    return make(Opening, id=i, host_wall=host, kind=kind, offset=offset, width=width,  # type: ignore[no-any-return]
                height=height, sill_height=sill, **extra)


def space(i: str, name: str, *rings: list[tuple[str, str, str, str]]) -> Space:
    """Ringe aus (Wand, Seite, von, bis)."""
    value = tuple(tuple(BoundarySegment(wall_id=w, side=s, from_node=a, to_node=b).model_dump()  # type: ignore[arg-type]
                        for w, s, a, b in ring) for ring in rings)
    return make(Space, id=i, name=name, usage="living", boundary=value)  # type: ignore[no-any-return]


def level(i: str = "L1", *items: Any, scale: str = "calibrated", index: int = 0, elevation: int = 0) -> Level:
    names: dict[Any, str] = {Node: "nodes", Wall: "walls", Opening: "openings", Space: "spaces", Slab: "slabs", Stair: "stairs",
             FixedElement: "fixed_elements"}
    held: dict[str, list[Any]] = {}
    for item in items:
        held.setdefault(names[type(item)], []).append(item)
    empty = make(Level, id=i, index=index, elevation=elevation, default_height=2500, scale_status=scale,
                 completeness="partial")
    return Level.model_validate({**dict(empty), **{k: tuple(x) for k, x in held.items()}})


def building(*levels: Level, name: str = "Haus") -> Building:
    out = Building(id="gebaeude-intern", name=name, levels=levels, sources=(Source(id=SECRET, kind="floorplan"),))
    assert violations(out) == []
    return out


def ring_walls(corners: list[tuple[int, int]], tag: str = "", **kw: Any) -> list[Any]:
    n = len(corners)
    return [*(node(f"{tag}n{k}", *p) for k, p in enumerate(corners)),
            *(wall(f"{tag}w{k}", f"{tag}n{k}", f"{tag}n{(k + 1) % n}", **kw) for k in range(n))]


def loop(n: int, tag: str = "") -> list[tuple[str, str, str, str]]:
    return [(f"{tag}w{k}", "left", f"{tag}n{k}", f"{tag}n{(k + 1) % n}") for k in range(n)]


def flat(turn: float = 0, scale: str = "calibrated", name: str = "Haus") -> Building:
    """Zwei Räume, T-Knoten, alle Öffnungsarten, Küche, Treppe, Bodenplatte."""
    c, s = cos(radians(turn)), sin(radians(turn))

    def at(x: int, y: int) -> tuple[int, int]:
        return round(c * x - s * y), round(s * x + c * y)

    corners = {"a": (0, 0), "m": (4000, 0), "b": (7000, 0), "c": (7000, 5000), "k": (4000, 5000), "d": (0, 5000)}
    boxes = {"kueche": ((200, 4300), (2600, 4300), (2600, 4880), (200, 4880)),
             "treppe": ((5800, 300), (6800, 300), (6800, 2800), (5800, 2800)),
             "platte": ((-150, -150), (7150, -150), (7150, 5150), (-150, 5150))}
    items = [
        *(node(i, *at(*p)) for i, p in corners.items()),
        wall("s1", "a", "m", 300), wall("s2", "m", "b", 300), wall("o", "b", "c", 300), wall("n2", "c", "k", 300),
        wall("n1", "k", "d", 300), wall("w", "d", "a", 300), wall("mitte", "m", "k", 115),
        opening("tuer", "mitte", 1000, 885, 0, 2010, "door", "start_left"),
        opening("fenster", "s1", 800, 1500, 900, 1200, "window"),
        opening("fenster2", "s1", 2300, 700, 600, 1900, "window"),
        opening("haustuer", "s2", 0, 1010, 0, 2100, "door", "end_right"),
        opening("durchgang", "o", 3000, 1200, 0, 2500, "passage"),
        space("wohnen", "Wohnen <b>&\"'", [("s1", "left", "a", "m"), ("mitte", "left", "m", "k"),
                                           ("n1", "left", "k", "d"), ("w", "left", "d", "a")]),
        space("diele", "Diele (Küche) \\ €", [("s2", "left", "m", "b"), ("o", "left", "b", "c"),
                                              ("n2", "left", "c", "k"), ("mitte", "right", "k", "m")]),
        make(FixedElement, id="kueche", kind="kitchen", outline=pts(at(*p) for p in boxes["kueche"]), height=900,
             base_height=0),
        make(Stair, id="treppe", from_level="L1", to_level="L2", outline=pts(at(*p) for p in boxes["treppe"])),
        make(Slab, id="platte", kind="floor", outline=pts(at(*p) for p in boxes["platte"]), thickness=200)]
    return building(level("L1", *items, scale=scale), level("L2", scale=scale, index=1, elevation=2800), name=name)
