"""Prüfung der Invarianten 1-5 und der bestätigten Masse."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from math import isqrt

from . import geometry as g
from .model import (
    Building, FixedElement, Level, Measurement, Meta, Node, NodeRef, Opening, OpeningEdgeRef, Slab,
    Space, Stair, SurfaceRef, Wall, WallSideRef, attributes,
)
from .tolerances import (
    MAX_LEVEL_POINTS, MAX_RING_POINTS, MAX_WALL_JOINTS, NODE_SNAP_MM, PARALLEL_SIN2_PPM,
)


@dataclass(frozen=True)
class Violation:
    invariant: int
    element_id: str
    message: str


class Index:
    def __init__(self, level: Level) -> None:
        self.nodes: dict[str, Node] = {n.id: n for n in level.nodes}
        self.walls: dict[str, Wall] = {w.id: w for w in level.walls}
        self.openings: dict[str, Opening] = {o.id: o for o in level.openings}

    def axis(self, wall: Wall) -> tuple[g.XY, g.XY]:
        return (self.nodes[wall.start_node].position.value.xy, self.nodes[wall.end_node].position.value.xy)


def node_on_wall(p: g.XY, a: g.XY, b: g.XY) -> bool:
    if p == a or p == b:
        return True
    length2 = g.dist2(a, b)
    along = (p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])
    return 0 <= along <= length2 and g.cross(a, b, p) ** 2 <= NODE_SNAP_MM**2 * length2


def wall_nodes(level: Level) -> dict[str, set[str]]:
    """Knoten je Wand, die irgendeine Raumbegrenzung dieser Etage benutzt."""
    out: dict[str, set[str]] = {}
    for space in level.spaces:
        for ring in space.boundary.value:
            for seg in ring:
                out.setdefault(seg.wall_id, set()).update((seg.from_node, seg.to_node))
    return out


def _between(index: Index, names: set[str], p: g.XY, q: g.XY) -> list[g.XY]:
    """Zwischenknoten der Wand in Laufrichtung p -> q.

    Damit verwenden beide Räume an einer Wand denselben Linienzug; ein innerhalb
    des Fangs neben der Achse liegender T-Knoten erzeugt keine Scheinüberlappung.
    """
    dx, dy = q[0] - p[0], q[1] - p[1]
    found: list[tuple[int, g.XY]] = []
    for name in names:
        node = index.nodes.get(name)
        if node is None:
            continue
        r = node.position.value.xy
        along = (r[0] - p[0]) * dx + (r[1] - p[1]) * dy
        if 0 < along < dx * dx + dy * dy:
            found.append((along, r))
    return [point for _, point in sorted(found)]


def space_rings(index: Index, space: Space, shared: dict[str, set[str]]) -> list[list[g.XY]] | str:
    """Abgeleitetes Achspolygon oder Fehlertext."""
    result: list[list[g.XY]] = []
    if not space.boundary.value:
        return "Begrenzung ist leer"
    for number, ring in enumerate(space.boundary.value):
        points: list[g.XY] = []
        for i, seg in enumerate(ring):
            wall = index.walls.get(seg.wall_id)
            start, end = index.nodes.get(seg.from_node), index.nodes.get(seg.to_node)
            if wall is None or start is None or end is None:
                return "Referenz der Begrenzung nicht auflösbar"
            if seg.to_node != ring[(i + 1) % len(ring)].from_node:
                return "Ring ist nicht geschlossen"
            a, b = index.axis(wall)
            p, q = start.position.value.xy, end.position.value.xy
            if not (node_on_wall(p, a, b) and node_on_wall(q, a, b)):
                return "Knoten liegt nicht auf der Wandachse"
            direction = (q[0] - p[0]) * (b[0] - a[0]) + (q[1] - p[1]) * (b[1] - a[1])
            if direction == 0 or seg.side != ("left" if direction > 0 else "right"):
                return "Wandseite passt nicht zur Umlaufrichtung"
            joints = shared.get(seg.wall_id, set())
            if len(joints) > MAX_WALL_JOINTS:
                return "Zu viele Knoten an einer Wand"
            points.append(p)
            points.extend(_between(index, joints, p, q))
            if len(points) > MAX_RING_POINTS:
                return "Zu viele Punkte im abgeleiteten Ring"
        if not g.is_simple(points):
            return "Ring ist nicht einfach"
        if (g.twice_area(points) > 0) != (number == 0):
            return "Umlaufsinn falsch"
        result.append(points)
    outer, holes = result[0], result[1:]
    for hole in holes:
        if g.rings_touch(outer, hole) or not g.strictly_inside(hole[0], outer):
            return "Loch liegt nicht innerhalb des Aussenrings"
    for one, two in combinations(holes, 2):
        if g.rings_touch(one, two) or g.strictly_inside(one[0], two) or g.strictly_inside(two[0], one):
            return "Löcher überlappen"
    return result


def _face(wall: Wall, side: str) -> int:
    """Lage der Wandfläche quer zur Achse in halben mm, links positiv."""
    t = wall.thickness.value
    left, right = {"center": (t, -t), "left": (2 * t, 0), "right": (0, -2 * t)}[wall.alignment.value]
    return left if side == "left" else right


def _within_root(square: int, value: int, tolerance: int) -> bool:
    """|sqrt(square) - value| <= tolerance, exakt."""
    low, high = value - tolerance, value + tolerance
    return high >= 0 and (low <= 0 or low * low <= square) and square <= high * high


def measurement_fits(level: Level, index: Index, m: Measurement) -> bool | None:
    """True/False, oder None wenn die Bezüge nicht auflösbar oder nicht unterstützt sind."""
    value, tol = m.value.value, m.tolerance
    refs = [m.first, m.second]
    for ref in refs:
        if isinstance(ref, NodeRef) and ref.node_id not in index.nodes:
            return None
        if isinstance(ref, WallSideRef) and ref.wall_id not in index.walls:
            return None
        if isinstance(ref, OpeningEdgeRef) and ref.opening_id not in index.openings:
            return None
    order = {"surface": 0, "opening_edge": 1, "wall_side": 2, "node": 3}
    a, b = sorted(refs, key=lambda r: order[r.ref])

    if m.kind == "height":
        if isinstance(a, SurfaceRef) and isinstance(b, SurfaceRef) and a.surface != b.surface:
            return abs(level.default_height.value - value) <= tol

        def height(ref: object) -> int | None:
            if isinstance(ref, SurfaceRef) and ref.surface == "floor":
                return 0
            if isinstance(ref, OpeningEdgeRef) and ref.edge in ("bottom", "top"):
                o = index.openings[ref.opening_id]
                return o.sill_height.value + (o.height.value if ref.edge == "top" else 0)
            return None

        first, second = height(a), height(b)
        if first is None or second is None or a == b:
            return None
        return abs(abs(first - second) - value) <= tol

    if isinstance(a, NodeRef) and isinstance(b, NodeRef) and a != b:
        return _within_root(g.dist2(index.nodes[a.node_id].position.value.xy,
                                    index.nodes[b.node_id].position.value.xy), value, tol)
    if isinstance(a, OpeningEdgeRef) and a.edge in ("start", "end"):
        o = index.openings[a.opening_id]
        along = o.offset.value + (o.width.value if a.edge == "end" else 0)
        wall = index.walls[o.host_wall]
        if isinstance(b, OpeningEdgeRef) and b.edge in ("start", "end") and a != b:
            o2 = index.openings[b.opening_id]
            if o2.host_wall != o.host_wall:
                return None
            other = o2.offset.value + (o2.width.value if b.edge == "end" else 0)
            return abs(abs(along - other) - value) <= tol
        if isinstance(b, NodeRef) and b.node_id == wall.start_node:
            return abs(along - value) <= tol
        if isinstance(b, NodeRef) and b.node_id == wall.end_node:
            # |L - along - value| <= tol
            return _within_root(g.dist2(*index.axis(wall)), value + along, tol)
        return None
    if isinstance(a, WallSideRef):
        wall = index.walls[a.wall_id]
        if isinstance(b, NodeRef):
            point = index.nodes[b.node_id].position.value.xy
            return _face_distance(index, wall, a.side, (point, point), 0, value, tol)
        if isinstance(b, WallSideRef) and b.wall_id != a.wall_id:
            other_wall = index.walls[b.wall_id]
            p, q = index.axis(wall)
            r, s = index.axis(other_wall)
            u = (q[0] - p[0], q[1] - p[1])
            v = (s[0] - r[0], s[1] - r[1])
            if (u[0] * v[1] - u[1] * v[0]) ** 2 * 1_000_000 > PARALLEL_SIN2_PPM * g.dist2(p, q) * g.dist2(r, s):
                return None
            sign = 1 if u[0] * v[0] + u[1] * v[1] > 0 else -1
            # in beiden Richtungen prüfen: unabhängig davon, welcher Bezug zuerst steht
            return (_face_distance(index, wall, a.side, (r, s), _face(other_wall, b.side) * sign, value, tol)
                    and _face_distance(index, other_wall, b.side, (p, q), _face(wall, a.side) * sign, value, tol))
    return None


def _face_distance(index: Index, base: Wall, side: str, ends: tuple[g.XY, g.XY], other_face: int,
                   value: int, tol: int) -> bool:
    """Abstand von der Wandfläche `base`/`side` zur Fläche um die Mitte von `ends`."""
    p, q = index.axis(base)
    length2 = g.dist2(p, q)
    # Abstand in halben mm: |c2/L + shift|
    c2 = g.cross(p, q, ends[0]) + g.cross(p, q, ends[1])
    shift = other_face - _face(base, side)
    if not g.le_root(-c2, shift, length2):  # Vorzeichen negativ
        c2, shift = -c2, -shift
    low, high = 2 * (value - tol), 2 * (value + tol)
    return g.le_root(c2, high - shift, length2) and g.le_root(-c2, shift - low, length2)


def _same_wall(level: Level) -> list[tuple[Opening, Opening]]:
    """Paare von Öffnungen derselben Wand, in der Reihenfolge der Etage."""
    by_wall: dict[str, list[int]] = {}
    for k, opening in enumerate(level.openings):
        by_wall.setdefault(opening.host_wall, []).append(k)
    pairs = sorted(pair for places in by_wall.values() for pair in combinations(places, 2))
    return [(level.openings[i], level.openings[j]) for i, j in pairs]


def confirmed(m: Measurement) -> bool:
    return m.status == "active" and m.value.verification != "unverified"


def violations(building: Building, previous: Building | None = None) -> list[Violation]:
    """Alle Befunde. Mit `previous` (bereits geprüft) entfällt für unveränderte Etagen und Elemente (dieselbe
    Instanz), was nur von ihnen selbst abhängt: Quellen, Wände, Öffnungen, Raum- und Umrissgeometrie."""
    checked = [] if previous is None else list(previous.levels)
    out: list[Violation] = []
    source_ids = {s.id for s in building.sources}
    level_ids = {level.id for level in building.levels}
    # Quellen werden nie entfernt; sonst gälte ihre frühere Prüfung nicht mehr
    sourced = set() if previous is None or not {s.id for s in previous.sources} <= source_ids else {
        id(e) for level in checked for e in level.items()}
    deleted = {d.element_id for d in building.deletions}
    seen: set[str] = set()

    def bad(invariant: int, element_id: str, message: str) -> None:
        out.append(Violation(invariant, element_id, message))

    for level in building.levels:
        for element in [level, *level.items()]:
            if element.id in seen:
                bad(4, element.id, "ID doppelt")
            seen.add(element.id)
            if id(element) in sourced:
                continue
            metas: list[Meta] = [element.existence, *(v for _, v in attributes(element))]
            for meta in metas:
                source = meta.provenance.source_id
                if source is not None and source not in source_ids:
                    bad(4, element.id, "Quelle nicht auflösbar")

        index = Index(level)
        unchanged = any(level is old for old in checked)
        broken = False
        for wall in () if unchanged else level.walls:
            if wall.start_node not in index.nodes or wall.end_node not in index.nodes:
                bad(4, wall.id, "Knoten nicht auflösbar")
                broken = True
            elif wall.start_node == wall.end_node or index.axis(wall)[0] == index.axis(wall)[1]:
                bad(1, wall.id, "Wand ohne Länge")
                broken = True
        if broken:
            continue

        for opening in () if unchanged else level.openings:
            host = index.walls.get(opening.host_wall)
            if host is None:
                bad(4, opening.id, "Wand nicht auflösbar")
                broken = True
                continue
            end = opening.offset.value + opening.width.value
            if end * end > g.dist2(*index.axis(host)):
                bad(2, opening.id, "Öffnung ragt über die Wandlänge")
            if opening.sill_height.value + opening.height.value > host.height.value:
                bad(2, opening.id, "Öffnung ragt über die Wandhöhe")
        if broken:
            continue
        for one, two in () if unchanged else _same_wall(level):
            if (one.offset.value < two.offset.value + two.width.value
                    and two.offset.value < one.offset.value + one.width.value):
                bad(2, two.id, f"Öffnung überlappt {one.id}")

        polygons: list[tuple[str, list[list[g.XY]]]] = []
        shared = wall_nodes(level)
        derived = 0
        for space in () if unchanged else level.spaces:
            if derived > MAX_LEVEL_POINTS:
                break
            rings = space_rings(index, space, shared)
            if isinstance(rings, str):
                bad(3, space.id, rings)
            else:
                polygons.append((space.id, rings))
                derived += sum(len(r) for r in rings)
        if derived > MAX_LEVEL_POINTS:
            bad(3, level.id, "Zu viele abgeleitete Polygonpunkte")
            continue
        ready = [(space_id, g.prepare(rings)) for space_id, rings in polygons]
        for (first_id, first), (second_id, second) in combinations(ready, 2):
            if g.prepared_overlap(first, second):
                bad(3, second_id, f"Raum überlappt {first_id}")
                break  # ein Befund genügt; hält den Aufwand begrenzt

        outlined: list[Slab | Stair | FixedElement] = [*level.slabs, *level.stairs, *level.fixed_elements]
        for shape in () if unchanged else outlined:
            if not g.is_simple([p.xy for p in shape.outline.value]):
                bad(3, shape.id, "Umriss ist kein einfaches Polygon")
        for stair in level.stairs:
            if not {stair.from_level, stair.to_level} <= level_ids or stair.from_level == stair.to_level:
                bad(4, stair.id, "Etagen der Treppe ungültig")

        slab_ids = {s.id for s in level.slabs}
        space_ids = {s.id for s in level.spaces}
        for mat in level.materials:
            on_slab = mat.slab_id is not None and mat.wall_id is None and mat.side is None
            on_wall = mat.slab_id is None and mat.wall_id is not None and mat.side is not None
            if not (on_slab or on_wall):
                bad(4, mat.id, "Zielfläche ungültig")
            elif ((on_slab and mat.slab_id not in slab_ids)
                    or (on_wall and mat.wall_id not in index.walls)
                    or (mat.space_id is not None and mat.space_id not in space_ids)):
                bad(4, mat.id, "Zielfläche nicht auflösbar")

        for m in level.measurements:
            targets = [
                r.node_id if isinstance(r, NodeRef)
                else r.wall_id if isinstance(r, WallSideRef)
                else r.opening_id if isinstance(r, OpeningEdgeRef) else None
                for r in (m.first, m.second)
            ]
            alive = index.nodes.keys() | index.walls.keys() | index.openings.keys()
            # superseded: auch mit einem Wiedergekehrten entfernt (ohne eigenen Vermerk); die ID bleibt gesperrt
            if any(t is not None and t not in alive
                   and not (m.status == "superseded" and (t in deleted or building.is_retired(t))) for t in targets):
                bad(4, m.id, "Bezug nicht auflösbar")
            # None (z. B. nicht mehr parallel) verletzt ein bestätigtes Mass ebenfalls
            elif (confirmed(m) and level.scale_status.value == "calibrated"
                    and not measurement_fits(level, index, m)):
                bad(7, m.id, "Bestätigtes Mass verletzt")
    return out


def wall_length_floor(index: Index, wall: Wall) -> int:
    return isqrt(g.dist2(*index.axis(wall)))
