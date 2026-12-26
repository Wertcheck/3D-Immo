"""Raum als Hindernisse und Zonen. Prüfgeometrie: Ganzzahlen in 0,1 mm, Berührung ist erlaubt."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from math import cos, hypot, radians, sin

from immo_model import geometry as g
from immo_model.invariants import Index, space_rings, wall_nodes
from immo_model.model import Building, Level, Opening, Point, Space, Wall

from . import limits as lim
from .catalog import CatalogItem, items_by_id
from .model import FurnitureInstance, FurnitureParams, LightFixture, Pose

UNIT = 10
XY = g.XY
_FAR = 4 * 10_000_000 * UNIT


def turn(degrees: float) -> tuple[float, float]:
    quarter = {0.0: (1.0, 0.0), 90.0: (0.0, 1.0), 180.0: (-1.0, 0.0), 270.0: (0.0, -1.0)}
    return quarter.get(degrees) or (cos(radians(degrees)), sin(radians(degrees)))


def rect(x: float, y: float, degrees: float, x0: float, y0: float, x1: float, y1: float) -> list[XY]:
    """Rechteck in Objektkoordinaten (mm) um (x, y) gedreht, Ergebnis in 0,1 mm."""
    c, s = turn(degrees)
    return [(round((x + c * u - s * v) * UNIT), round((y + s * u + c * v) * UNIT))
            for u, v in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]


@dataclass(frozen=True)
class Body:
    """Möbel oder Leuchte als stehender Quader."""

    id: str
    item: CatalogItem
    pose: Pose
    width: int
    depth: int
    height: int
    shape: g.Prepared = field(repr=False, compare=False)

    @property
    def top(self) -> int:
        return self.pose.z + self.height

    @property
    def walkable(self) -> bool:
        """Behindert das Gehen nicht: Teppich, Hängendes; Stühle gelten als beweglich."""
        return (self.item.flat or self.item.mount == "ceiling" or self.pose.z >= lim.OVERHEAD_MM
                or self.item.shape in ("chair", "stool"))

    def zone(self, x0: float, y0: float, x1: float, y1: float) -> list[XY]:
        return rect(self.pose.x, self.pose.y, self.pose.rotation_deg, x0, y0, x1, y1)

    def parts(self) -> list[tuple[g.Prepared, int, int]]:
        """Genauere Form von Tisch oder Sitz: Grundriss, von, bis. Sonst der ganze Quader."""
        w, d, z = self.width / 2, self.depth / 2, self.pose.z
        if self.item.underside:
            leg, below = self.item.underside.leg, self.top - self.item.underside.plate
            legs = [(x, y, x + leg, y + leg) for x in (-w, w - leg) for y in (-d, d - leg)]
            return [(self.shape, below, self.top), *((g.prepare([self.zone(*r)]), z, below) for r in legs)]
        if self.item.seat:
            seat = self.item.seat
            # Sitzhöhe wächst mit der Gesamthöhe, aufgerundet
            high = -(-seat.height * self.height // self.item.height.default)
            back = [(g.prepare([self.zone(-w, d - seat.back, w, d)]), z, self.top)] if seat.back else []
            return [(self.shape, z, z + high), *back]
        return [(self.shape, z, self.top)]

    def access(self, depth: int) -> list[list[XY]]:
        w, d = self.width / 2, self.depth / 2
        if self.item.access == "front":
            return [self.zone(-w, -d - depth, w, -d)]
        if self.item.access == "side":
            return [self.zone(-w - depth, -d, -w, d), self.zone(w, -d, w + depth, d)]
        return []


def sizes(item: CatalogItem, params: FurnitureParams | None = None) -> tuple[int, int, int]:
    p = params or FurnitureParams()
    return p.width or item.width.default, p.depth or item.depth.default, p.height or item.height.default


def make_body(name: str, item: CatalogItem, pose: Pose, params: FurnitureParams | None = None) -> Body:
    w, d, h = sizes(item, params)
    quad = rect(pose.x, pose.y, pose.rotation_deg, -w / 2, -d / 2, w / 2, d / 2)
    return Body(name, item, pose, w, d, h, g.prepare([quad]))


def body_of(o: FurnitureInstance | LightFixture) -> Body | None:
    item = items_by_id().get(o.item_id)
    if item is None:
        return None
    return make_body(o.id, item, o.pose, o.params if isinstance(o, FurnitureInstance) else None)


@dataclass(frozen=True)
class Solid:
    """Bauliches Hindernis oder Zone mit Höhenbereich."""

    id: str
    shape: g.Prepared = field(repr=False)
    low: int
    high: int

    def hits(self, body: Body) -> bool:
        return self.low < body.top and body.pose.z < self.high and g.prepared_overlap(self.shape, body.shape)


@dataclass(frozen=True)
class Face:
    """Wandabschnitt des Raums; von start nach end liegt der Raum links."""

    wall_id: str
    side: str
    start: XY
    end: XY
    inset: float
    """Abstand der Wandfläche von der Achse."""

    @property
    def length(self) -> float:
        return hypot(self.end[0] - self.start[0], self.end[1] - self.start[1])

    @property
    def direction(self) -> tuple[float, float]:
        n = self.length
        return (self.end[0] - self.start[0]) / n, (self.end[1] - self.start[1]) / n

    def zone(self, a: float, b: float, depth: float) -> list[XY]:
        """Rechteck vor der Wandfläche von a bis b entlang des Abschnitts."""
        return self.points([(a, 0), (b, 0), (b, depth), (a, depth)])

    def points(self, local: Iterable[tuple[float, float]]) -> list[XY]:
        (dx, dy), (x, y) = self.direction, self.start
        return [(round((x + dx * u - dy * (v + self.inset)) * UNIT),
                 round((y + dy * u + dx * (v + self.inset)) * UNIT)) for u, v in local]


def _insets(wall: Wall) -> tuple[float, float]:
    """Wandfläche links und rechts der Achse, jeweils nach aussen positiv."""
    t = wall.thickness.value
    return {"center": (t / 2, t / 2), "left": (float(t), 0.0), "right": (0.0, float(t))}[wall.alignment.value]


class Storey:
    """Einmal je Etage: Index und Wandkörper."""

    def __init__(self, building: Building, level: Level) -> None:
        self.level = level
        self.index = Index(level)
        self.joints = wall_nodes(level)
        self.stairs = [s for one in building.levels for s in one.stairs
                       if one.id == level.id or level.id in (s.from_level, s.to_level)]
        reach: dict[str, list[tuple[float, str]]] = {}
        for w in level.walls:
            for node in (w.start_node, w.end_node):
                reach.setdefault(node, []).append((max(_insets(w)), w.id))
        self.walls = [Solid(w.id, g.prepare([self._quad(w, reach)]), 0, _height(level)) for w in level.walls]
        self.openings: dict[str, list[Opening]] = {}
        for o in level.openings:
            self.openings.setdefault(o.host_wall, []).append(o)

    def _quad(self, wall: Wall, reach: dict[str, list[tuple[float, str]]]) -> list[XY]:
        """Wandkörper, an Ecken um die Dicke der Nachbarwände verlängert (spitze Ecken: Näherung)."""
        a, b = self.index.axis(wall)
        before, after = (max((r for r, other in reach[n] if other != wall.id), default=0.0)
                         for n in (wall.start_node, wall.end_node))
        left, right = _insets(wall)
        length = Face(wall.id, "left", a, b, 0).length
        return Face(wall.id, "left", a, b, 0).points(
            [(-before, -right), (length + after, -right), (length + after, left), (-before, left)])


def _height(level: Level) -> int:
    return level.default_height.value


class Room:
    def __init__(self, storey: Storey, space: Space) -> None:
        level = storey.level
        self.space, self.level, self.height = space, level, _height(level)
        self.calibrated = level.scale_status.value == "calibrated"
        rings = space_rings(storey.index, space, storey.joints)
        if isinstance(rings, str):  # vom Building Model ausgeschlossen
            raise ValueError(rings)
        self.rings = rings
        self.faces = [self._face(storey, s.wall_id, s.side, s.from_node, s.to_node)
                      for ring in space.boundary.value for s in ring]
        scaled = [[(x * UNIT, y * UNIT) for x, y in ring] for ring in rings]
        frame = [(-_FAR, -_FAR), (_FAR, -_FAR), (_FAR, _FAR), (-_FAR, _FAR)]
        self.outside = [g.prepare([frame, scaled[0]]), *(g.prepare([hole]) for hole in scaled[1:])]
        # um 1 mm vergrössert, weil die Punktprobe auf ganze mm abrundet
        self.edge_boxes = [(min(a[0], b[0]) - UNIT, min(a[1], b[1]) - UNIT, max(a[0], b[0]) + UNIT,
                            max(a[1], b[1]) + UNIT) for ring in scaled for a, b in g.edges(ring)]
        self.box = g.prepare([scaled[0]])[0]
        self.walls = [w for w in storey.walls if self._near(w.shape)]
        # freistehende Wände im Raum: beide Seiten zählen
        for w in level.walls:
            a, b = storey.index.axis(w)
            if w.id not in storey.joints and storey.openings.get(w.id) and self.contains(
                    ((a[0] + b[0]) // 2, (a[1] + b[1]) // 2)):
                self.faces += [self._face(storey, w.id, "left", w.start_node, w.end_node),
                               self._face(storey, w.id, "right", w.end_node, w.start_node)]
        self.fixed = [Solid(f.id, _outline(f.outline.value), f.base_height.value, f.base_height.value + f.height.value)
                      for f in level.fixed_elements]
        self.fixed = [f for f in self.fixed if self._near(f.shape)]
        self.fixed_kinds = sorted({f.kind.value for f in level.fixed_elements
                                   if any(f.id == s.id and not self._out(s.shape) for s in self.fixed)})
        self.stairs = [Solid(s.id, _outline(s.outline.value), 0, self.height) for s in storey.stairs]
        self.stairs = [s for s in self.stairs if self._near(s.shape)]
        self.swings: list[Solid] = []
        self.doorways: list[Solid] = []
        """Freizuhaltender Platz vor Türen und Durchgängen."""
        self.windows: list[Solid] = []
        for face in self.faces:
            for o in storey.openings.get(face.wall_id, []):
                self._opening(storey, face, o)

    def _face(self, storey: Storey, wall_id: str, side: str, start: str, end: str) -> Face:
        nodes = storey.index.nodes
        left, right = _insets(storey.index.walls[wall_id])
        return Face(wall_id, side, nodes[start].position.value.xy, nodes[end].position.value.xy,
                    left if side == "left" else right)

    def _near(self, shape: g.Prepared) -> bool:
        a, b = self.box, shape[0]
        return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]

    def _opening(self, storey: Storey, face: Face, o: Opening) -> None:
        origin = storey.index.axis(storey.index.walls[face.wall_id])[0]
        dx, dy = face.direction
        base = (origin[0] - face.start[0]) * dx + (origin[1] - face.start[1]) * dy
        w, along = o.width.value, face.side == "left"
        a = base + o.offset.value if along else base - o.offset.value - w
        b = a + w
        if b <= 0 or a >= face.length:
            return
        top = o.sill_height.value + o.height.value
        if o.kind.value == "window":
            self.windows.append(Solid(o.id, g.prepare([face.zone(a, b, lim.WINDOW_ZONE_MM)]), o.sill_height.value, top))
            return
        self.doorways.append(Solid(o.id, g.prepare([face.zone(a, b, lim.PASSAGE_MM)]), 0, top))
        if o.kind.value == "passage":
            return
        if o.hinge is None:  # Anschlag unbekannt: volles Quadrat auf beiden Wandseiten
            swing = face.zone(a, b, w)
        else:
            end, side = o.hinge.value.split("_")
            if side != face.side:
                return
            pivot, d = (a, 1) if (end == "start") == along else (b, -1)
            k = w * 0.41422  # Umhüllung des Viertelkreises (tan 22,5 Grad, aufgerundet)
            swing = face.points([(pivot, 0), (pivot + d * w, 0), (pivot + d * w, k), (pivot + d * k, w), (pivot, w)])
        self.swings.append(Solid(o.id, g.prepare([swing]), 0, top))

    def contains(self, p: XY) -> bool:
        return g.strictly_inside(p, self.rings[0]) and not any(
            g.strictly_inside(p, h) or any(g.on_segment(p, *e) for e in g.edges(h)) for h in self.rings[1:])

    def _out(self, shape: g.Prepared) -> bool:
        x0, y0, x1, y1 = shape[0]
        if not any(a <= x1 and x0 <= c and b <= y1 and y0 <= d for a, b, c, d in self.edge_boxes):
            # kein Rand in der Nähe: ein Punkt entscheidet
            x, y = shape[1][0][0]
            return not self.contains((x // (2 * UNIT), y // (2 * UNIT)))
        return any(g.prepared_overlap(shape, o) for o in self.outside)

    def leaves(self, body: Body) -> bool:
        return self._out(body.shape)

    def area_mm2(self) -> int:
        """Innenfläche, Näherung: Achspolygon abzüglich Wandstreifen."""
        axis = (abs(g.twice_area(self.rings[0])) - sum(abs(g.twice_area(r)) for r in self.rings[1:])) // 2
        return max(0, axis - round(sum(f.length * f.inset for f in self.faces)))

    def zone_free(self, zone: Sequence[XY], others: Iterable[Body]) -> bool:
        """Ist die Zone im Raum und bis Kopfhöhe frei?"""
        solid = Solid("", g.prepare([zone]), 0, lim.OVERHEAD_MM)
        if any(s.low < solid.high and s.high > 0 and g.prepared_overlap(s.shape, solid.shape)
               for s in (*self.walls, *self.fixed)):
            return False
        return not any(not b.walkable and solid.hits(b) for b in others) and not self._out(solid.shape)


def _outline(points: Sequence[Point]) -> g.Prepared:
    return g.prepare([[(p.x * UNIT, p.y * UNIT) for p in points]])


class Rooms:
    """Räume eines Gebäudes, erst bei Bedarf aufgebaut."""

    def __init__(self, building: Building) -> None:
        self.building = building
        self._where = {s.id: (level, s) for level in building.levels for s in level.spaces}
        self._storeys: dict[str, Storey] = {}
        self._rooms: dict[str, Room] = {}

    def get(self, space_id: str) -> Room | None:
        if space_id not in self._where:
            return None
        if space_id not in self._rooms:
            level, space = self._where[space_id]
            if level.id not in self._storeys:
                self._storeys[level.id] = Storey(self.building, level)
            self._rooms[space_id] = Room(self._storeys[level.id], space)
        return self._rooms[space_id]
