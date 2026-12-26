"""Dreiecksnetze einer Etage in mm, Z oben."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from immo_model import Building, Level, Point
from immo_model.geometry import XY, twice_area

from .common import get_level
from .polygon import triangulate
from .spaces import inner_region
from .walls import Footprint, footprints, wall_faces

PartName = Literal["wall_left", "wall_right", "wall_edge", "floor", "ceiling", "fixed", "stair", "opening"]
Vec = tuple[float, float, float]
Triangle = tuple[Vec, Vec, Vec]

#: Treppen nur als flache Platte: Laufrichtung und Stufen stehen nicht im Modell
STAIR_MM = 20
#: Raumflächen liegen knapp vor einer Platte derselben Art, damit sie nicht flimmern
SURFACE_GAP_MM = 1


@dataclass(frozen=True)
class Part:
    """Teilfläche eines Elements, Dreiecke von aussen gegen den Uhrzeigersinn. Laibungen (`opening`) tragen die ID
    der Öffnung; eine Wand ist zusammen mit den Laibungen ihrer Öffnungen geschlossen."""

    element_id: str
    part: PartName
    triangles: tuple[Triangle, ...]


@dataclass(frozen=True)
class LevelMesh:
    level_id: str
    parts: tuple[Part, ...]
    clipped_openings: tuple[str, ...] = ()
    """Öffnungen, die im Netz schmaler sind als im Modell oder fehlen, weil sie in eine Wandecke reichen."""
    spaces_without_area: tuple[str, ...] = ()
    """Räume, deren Innenfläche sich nicht bilden liess; ihnen fehlen Boden und Decke."""


def _flat(triangles: Iterable[tuple[XY, XY, XY]], z: float, up: bool) -> tuple[Triangle, ...]:
    return tuple(((float(a[0]), float(a[1]), z), (float(b[0]), float(b[1]), z), (float(c[0]), float(c[1]), z))
                 for a, b, c in ((t if up else t[::-1]) for t in triangles))


def prism(outline: Iterable[Point], low: float, high: float) -> tuple[Triangle, ...]:
    """Geschlossener Körper über einem einfachen Umriss."""
    ring = [p.xy for p in outline]
    if twice_area(ring) < 0:
        ring.reverse()
    faces = triangulate([ring])
    out = [*_flat(faces, low, False), *_flat(faces, high, True)]
    for a, b in zip(ring, (*ring[1:], ring[0])):
        p, q = (float(a[0]), float(a[1])), (float(b[0]), float(b[1]))
        out += [((*p, low), (*q, low), (*q, high)), ((*p, low), (*q, high), (*p, high))]
    return tuple(out)


def _wall_parts(walls: list[Footprint], base: float) -> Iterable[Part]:
    for f in walls:
        found: dict[tuple[str, PartName], list[Triangle]] = {}
        for opening, name, tri in wall_faces(f):
            a, b, c = ((*f.world(p), z + base) for p, z in tri)
            key: tuple[str, PartName]
            if name == "wall_left":
                key = (f.wall.id, "wall_left")
            elif name == "wall_right":
                key = (f.wall.id, "wall_right")
            elif opening is None:
                key = (f.wall.id, "wall_edge")
            else:
                key = (opening.id, "opening")
            found.setdefault(key, []).append((a, b, c))
        for (element_id, part), triangles in sorted(found.items()):
            yield Part(element_id, part, tuple(triangles))


def _parts(level: Level, walls: list[Footprint]) -> Iterable[Part]:
    base = float(level.elevation.value)
    top = base + level.default_height.value
    yield from _wall_parts(walls, base)
    kinds = set()
    for slab in level.slabs:
        kinds.add(slab.kind.value)
        t = slab.thickness.value
        low, high = (base - t, base) if slab.kind.value == "floor" else (top, top + t)
        yield Part(slab.id, slab.kind.value, prism(slab.outline.value, low, high))
    for space in level.spaces:
        faces = triangulate(inner_region(level, space))
        if faces:
            yield Part(space.id, "floor", _flat(faces, base + SURFACE_GAP_MM * ("floor" in kinds), True))
            yield Part(space.id, "ceiling", _flat(faces, top - SURFACE_GAP_MM * ("ceiling" in kinds), False))
    for item in level.fixed_elements:
        low = base + item.base_height.value
        yield Part(item.id, "fixed", prism(item.outline.value, low, low + item.height.value))
    for stair in level.stairs:
        yield Part(stair.id, "stair", prism(stair.outline.value, base, base + STAIR_MM))


def level_mesh(building: Building, level_id: str) -> LevelMesh:
    """Wände mit Öffnungen, Böden, Decken und feste Elemente in Gebäudekoordinaten (mit Höhe der Etage).

    Böden und Decken je Raum sind einseitige Flächen innerhalb der Wände, Platten geschlossene Körper. Nur für ein Modell
    ohne verletzte Invarianten. Ohne Massstab stehen Grundrissmasse in Zeicheneinheiten, Höhen in mm.
    """
    level = get_level(building, level_id)
    walls = footprints(level)
    parts = tuple(_parts(level, walls))
    floors = {p.element_id for p in parts if p.part == "floor"}
    return LevelMesh(level.id, parts, tuple(sorted(o.id for f in walls for o in f.clipped)),
                     tuple(s.id for s in level.spaces if s.id not in floors))
