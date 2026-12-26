"""Innenfläche von Räumen."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from math import hypot

from immo_model import Building, Level, Space
from immo_model.geometry import XY, Region, is_simple, rings_touch, strictly_inside, twice_area
from immo_model.invariants import Index

from .common import SPIKE, Line, NotCalibrated, XYf, crossing, faces, get_space, is_calibrated, is_step, spike_tip, step

#: Sinus, unter dem spitz zusammenlaufende Wände keinen brauchbaren Schnittpunkt haben (rund 0,5 Grad)
PARALLEL = 0.01


@dataclass(frozen=True)
class _Side:
    """Raumseitige Wandfläche in Umlaufrichtung, der Raum liegt links. `back`: Versatz zur anderen Wandfläche,
    `joint`: Knoten auf der Achse am Anfang, `alone`: dort enden genau diese und die vorige Wand."""

    x: float
    y: float
    ux: float
    uy: float
    back: float
    joint: XY
    alone: bool

    def foot(self, p: XY) -> XYf:
        along = (p[0] - self.x) * self.ux + (p[1] - self.y) * self.uy
        return self.x + along * self.ux, self.y + along * self.uy

    def line(self, sign: int, offset: float = 0.0) -> Line:
        return (self.x + self.uy * offset, self.y - self.ux * offset), (sign * self.ux, sign * self.uy)


def _corner(a: _Side, b: _Side) -> list[XYf] | None:
    """Übergang von a zu b wie im Wandnetz: Schnittpunkt, Absatz am Knoten oder gekappte Spitze. None: gegenläufig."""
    one, two = a.line(-1), b.line(1)
    if is_step(b.joint, one, two) or (b.alone and is_step(b.joint, a.line(-1, a.back), b.line(1, b.back))):
        return list(step(b.joint, one, two))
    found = crossing(b.joint, one, two, PARALLEL)
    reach = max(a.back, b.back)
    if a.ux * b.uy - a.uy * b.ux < 0 and (found is None or min(found[1:]) < -SPIKE * reach):
        return [a.foot(b.joint), spike_tip(b.joint, one, two, reach), b.foot(b.joint)]
    return None if found is None else [found[0]]


def _inset(sides: list[_Side]) -> list[XY]:
    """Schneidet die Wandfluchten. Abschnitte, die zwischen dicken Wänden verschwinden, entfallen."""
    while len(sides) >= 3:
        corners = [_corner(sides[k - 1], side) for k, side in enumerate(sides)]
        points = [c for c in corners if c is not None]
        if len(points) != len(corners):
            return []
        rest = []
        for k, side in enumerate(sides):
            start, end = points[k][-1], points[(k + 1) % len(points)][0]
            rest.append((end[0] - start[0]) * side.ux + (end[1] - start[1]) * side.uy)
        worst = min(range(len(rest)), key=rest.__getitem__)
        if rest[worst] >= 0:
            rounded = [(round(x), round(y)) for corner in points for x, y in corner]
            return [p for k, p in enumerate(rounded) if p != rounded[k - 1]]
        del sides[worst]
    return []


def inner_region(level: Level, space: Space) -> Region:
    index = Index(level)
    joined = Counter(n for w in level.walls for n in (w.start_node, w.end_node))
    rings: list[list[XY]] = []
    for number, ring in enumerate(space.boundary.value):
        sides: list[_Side] = []
        last = None
        for k, seg in enumerate(ring):
            if (seg.wall_id, seg.side) == last:
                continue
            last = (seg.wall_id, seg.side)
            wall = index.walls[seg.wall_id]
            (ax, ay), (bx, by) = index.axis(wall)
            length = hypot(bx - ax, by - ay)
            sign = 1 if seg.side == "left" else -1
            ux, uy = sign * (bx - ax) / length, sign * (by - ay) / length
            right, left = faces(wall)
            inward = left if seg.side == "left" else -right
            before = index.walls[ring[k - 1].wall_id]
            alone = joined[seg.from_node] == 2 and all(
                seg.from_node in (w.start_node, w.end_node) for w in (before, wall)) and before is not wall
            sides.append(_Side(ax - uy * inward, ay + ux * inward, ux, uy, left - right,
                               index.nodes[seg.from_node].position.value.xy, alone))
        if len(ring) > 1 and (ring[0].wall_id, ring[0].side) == last:
            del sides[0]
        points = _inset(sides)
        if not is_simple(points) or (twice_area(points) > 0) != (number == 0):
            return ()
        rings.append(points)
    outer, holes = rings[0], rings[1:]
    if any(rings_touch(outer, h) or not strictly_inside(h[0], outer) for h in holes) or any(
            rings_touch(a, b) or strictly_inside(a[0], b) or strictly_inside(b[0], a)
            for k, a in enumerate(holes) for b in holes[:k]):
        return ()
    return rings


def region_area2(region: Region) -> int:
    """Doppelte Fläche; Löcher laufen im Uhrzeigersinn und zählen negativ."""
    return sum(twice_area(ring) for ring in region)


def space_polygon(building: Building, space_id: str) -> Region:
    """Innenfläche: Achspolygon, um die Wanddicke bis zur raumseitigen Wandfläche verkleinert.

    Näherung: Ecken sind auf ganze mm gerundet; Laibungen, Vorsprünge und Wände, die den Raum nicht begrenzen, sowie
    Einbauten sind nicht abgezogen. Lässt sich keine einfache Fläche bilden (Wände dicker als der Raum, gegenüberliegende
    Wände überschneiden sich in einer Engstelle), ist das Ergebnis leer. Ohne Massstab in Zeicheneinheiten.
    """
    return inner_region(*get_space(building, space_id))


def space_area_mm2(building: Building, space_id: str) -> int:
    """Fläche von `space_polygon` in mm², 0 wenn sie sich nicht bilden lässt. Keine Wohnflächenberechnung."""
    level, space = get_space(building, space_id)
    if not is_calibrated(level):
        raise NotCalibrated("Etage ohne Massstab: keine Fläche")
    return region_area2(inner_region(level, space)) // 2
