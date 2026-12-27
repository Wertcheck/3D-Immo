"""Eine Wand an einem Knoten in zwei teilen (`SplitWall`): was sich an allem ändert, das auf sie verweist.

Beide Teile behalten Richtung, Eigenschaften, Herkunft und Bestätigung. Nichts wird gelöscht oder neu erfunden:
Verweise wandern auf den Teil, auf dem ihre Stelle liegt.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from math import isqrt
from typing import Any

from . import geometry as g
from .model import (
    BoundarySegment, Level, MaterialAssignment, Measurement, Node, NodeRef, Opening, OpeningEdgeRef, Placement, Point,
    Ref, Ring, Rings, Space, Wall, WallSideRef, replace,
)

#: Um so viel mm darf eine Öffnung durch das Runden der Teilungsstelle verrutschen
ROUNDING_MM = 1


class CannotSplit(Exception):
    """Mit Grund für den Nutzer."""


def _rounded_root(square: int) -> int:
    return (isqrt(4 * square) + 1) // 2


def on_axis(p: Point, a: g.XY, b: g.XY) -> Point:
    """Nächster ganzzahliger Punkt zum Lotfuss auf der Achse (bei achsparallelen Wänden genau darauf)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    along = (p.x - a[0]) * dx + (p.y - a[1]) * dy
    return Point(x=a[0] + (2 * along * dx + length2) // (2 * length2),
                 y=a[1] + (2 * along * dy + length2) // (2 * length2))


@dataclass(frozen=True)
class Split:
    level: Level
    """Stand vor dem Teilen, einschliesslich des Knotens."""
    wall: Wall
    node: Node
    new_ids: tuple[str, str]

    @property
    def halves(self) -> tuple[Wall, Wall]:
        one, two = self.new_ids
        return (replace(self.wall, id=one, end_node=self.node.id), replace(self.wall, id=two, start_node=self.node.id))

    def _at(self, node_id: str) -> g.XY:
        return next(n.position.value.xy for n in self.level.nodes if n.id == node_id)

    def _along(self, p: g.XY) -> int:
        """Lage längs der Wand, mal Wandlänge."""
        a, b = self._at(self.wall.start_node), self._at(self.wall.end_node)
        return (p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])

    def _side(self, twice: int) -> int:
        """0: erster Teil, 1: zweiter; `twice` ist die doppelte Lage."""
        return int(twice > 2 * self._along(self.node.position.value.xy))

    def on_wall(self, offset: int, width: int) -> tuple[str, int] | None:
        """Teil und neuer Abstand eines Abschnitts. None: er liegt über der Teilungsstelle."""
        n = self.node.position.value.xy
        first2, second2 = g.dist2(self._at(self.wall.start_node), n), g.dist2(n, self._at(self.wall.end_node))
        for number, start, room in ((0, offset, isqrt(first2)), (1, offset - _rounded_root(first2), isqrt(second2))):
            fitting = max(0, min(start, room - width))
            if width <= room and abs(fitting - start) <= ROUNDING_MM:
                return self.new_ids[number], fitting
        return None

    def opening(self, o: Opening) -> Opening:
        if o.host_wall != self.wall.id:
            return o
        place = self.on_wall(o.offset.value, o.width.value)
        if place is None:
            raise CannotSplit(f"Öffnung {o.id} liegt über der Teilungsstelle")
        return replace(o, host_wall=place[0], offset=replace(o.offset, value=place[1]))

    def rings(self, rings: Rings) -> Rings:
        return tuple(tuple(new for old in ring for new in self._segment(old)) for ring in rings)

    def _segment(self, s: BoundarySegment) -> Ring:
        if s.wall_id != self.wall.id:
            return (s,)
        node = self.node.id
        known = {n.id for n in self.level.nodes}
        if not {s.from_node, s.to_node} <= known:
            return (s,)  # nur in alten Vorschlägen; dort nicht mehr annehmbar
        start, end = self._along(self._at(s.from_node)), self._along(self._at(s.to_node))
        middle = self._along(self.node.position.value.xy)
        one, two = self.new_ids
        if node not in (s.from_node, s.to_node) and (start - middle) * (end - middle) < 0:
            order = (one, two) if start < end else (two, one)
            return (replace(s, wall_id=order[0], to_node=node), replace(s, wall_id=order[1], from_node=node))
        return (replace(s, wall_id=self.new_ids[self._side(start + end)]),)

    def space(self, s: Space) -> Space:
        rings = self.rings(s.boundary.value)
        return s if rings == s.boundary.value else replace(s, boundary=replace(s.boundary, value=rings))

    def measurement(self, m: Measurement) -> Measurement:
        refs = (m.first, m.second)
        if not any(isinstance(r, WallSideRef) and r.wall_id == self.wall.id for r in refs):
            return m
        # der Teil, dem der andere Bezug gegenüberliegt; Wandflächen gelten ohnehin als unbegrenzt
        half = self.new_ids[max((self._facing(r) for r in refs), default=0)]

        def moved(r: Ref) -> Ref:
            return replace(r, wall_id=half) if isinstance(r, WallSideRef) and r.wall_id == self.wall.id else r

        return replace(m, first=moved(m.first), second=moved(m.second))

    def _facing(self, r: Ref) -> int:
        if isinstance(r, OpeningEdgeRef):
            host = next((o.host_wall for o in self.level.openings if o.id == r.opening_id), None)
        else:
            host = r.wall_id if isinstance(r, WallSideRef) else None
        names = (r.node_id,) if isinstance(r, NodeRef) else next(
            ((w.start_node, w.end_node) for w in self.level.walls if w.id == host and w.id != self.wall.id), ())
        found = [n.position.value.xy for n in self.level.nodes if n.id in names]
        return self._side(sum(map(self._along, found)) * 2 // len(found)) if found else 0

    def materials(self, m: MaterialAssignment) -> tuple[MaterialAssignment, ...]:
        """Auf jedem Teil dasselbe Material; gehört es zu einem Raum, nur auf den Teilen, die er berührt."""
        if m.wall_id != self.wall.id:
            return (m,)
        room = next((s for s in self.level.spaces if s.id == m.space_id), None)
        touched = set() if room is None else {s.wall_id for ring in self.rings(room.boundary.value) for s in ring}
        halves = [i for i in self.new_ids if i in touched] or list(self.new_ids)
        first = replace(m, wall_id=halves[0])
        return (first, *(replace(m, id=second_id(i, m.id), wall_id=i) for i in halves[1:]))

    def placement(self, at: Placement) -> Placement | None:
        """Bezüge eines Löschvermerks. None: die Stelle liegt über der Teilung und braucht ihre feste Lage."""
        if self.wall.id not in at.walls:
            return at
        if at.offset is None or at.width is None:
            # Mass oder Material: beide Teile zusammen haben dieselbe Hülle wie die Wand
            return replace(at, walls=tuple(i for w in at.walls for i in (self.new_ids if w == self.wall.id else (w,))))
        place = self.on_wall(at.offset, at.width)
        return None if place is None else replace(at, walls=(place[0],), offset=place[1])

    def result(self) -> Level:
        level, changes = self.level, dict[str, Any]()
        changes["walls"] = (*(w for w in level.walls if w.id != self.wall.id), *self.halves)
        changes["openings"] = tuple(map(self.opening, level.openings))
        changes["spaces"] = tuple(map(self.space, level.spaces))
        changes["measurements"] = tuple(map(self.measurement, level.measurements))
        changes["materials"] = tuple(x for m in level.materials for x in self.materials(m))
        return replace(level, **changes)


def second_id(wall_id: str, material_id: str) -> str:
    """Kennung der Kopie eines Materials auf dem zweiten Teil."""
    name = f"{wall_id}:{material_id}"
    return name if len(name) <= 128 else f"mat_{hashlib.sha256(name.encode()).hexdigest()[:32]}"
