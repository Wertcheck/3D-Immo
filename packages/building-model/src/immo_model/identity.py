"""Wiedererkennung gelöschter Elemente über Rekonstruktionsläufe (ADR-0014).

Der Löschvermerk ist die logische Identität. Er sammelt Sichtungen (Lage, Form, Umgebung).
Eine Neuanlage wird mit jeder Sichtung verglichen; Quelle und Etage sind nur Hinweise.
Die Stufen sind geordnet, keine Wahrscheinlichkeiten.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from math import isqrt
from typing import Any, Literal

from . import geometry as g
from .alignment import Alignment, Fit, Grid, Line, align, distinct
from .invariants import Index
from .model import (
    COLLECTIONS, Building, Certainty, Conflict, Deletion, FixedElement, Item, Level, MaterialAssignment, Measurement, Node,
    NodeRef, Opening, OpeningEdgeRef, Placement, Point, Reason, Sighting, Slab, Space, Stair, Wall, WallSideRef, replace,
)
from .surroundings import Surroundings
from .tolerances import (
    AROUND_COMPARED, AROUND_STORED, DELETION_MATCH_MM, EDGES_STORED, MAX_COMPARISONS, MAX_MM, MAX_SIGHTINGS, MOVED_MM,
    SAME_POINT_MM, SHAPE_MM, SHAPE_PERCENT, SURROUNDINGS_MM, SURROUNDINGS_SHARE, USUAL_OPENING_MM,
    USUAL_WALL_MM,
)

#: Lage aus zwei Punkten in Bauteilrichtung; alle übrigen Typen (ausser Knoten) als Hülle
SEGMENTS = ("wall", "opening", "measurement")
#: Typen, die eine Erkennung verwechseln kann. Platte/Raum fehlt: beide haben regulär denselben Umriss.
CONFUSABLE = ("wall", "opening", "fixed_element", "stair")

Mode = Literal["metric", "scale_free"]
#: Aufwand eines Vergleichs ohne Umgebungsabgleich, in Knotenpaaren (gemessen)
COMPARE_COST = 20
#: Alles, was ein Vorschlag anlegt, je Etage
Context = dict[str, list[Item]]


class TooManyComparisons(Exception):
    """Vergleichsbudget des Vorschlags verbraucht. Die Neuanlage wird abgewiesen, nicht ungeprüft übernommen."""


def placement_of(element: Item | Level) -> Placement | None:
    match element:
        case Wall():
            return Placement(nodes=(element.start_node, element.end_node))
        case Opening():
            return Placement(walls=(element.host_wall,), offset=element.offset.value, width=element.width.value)
        case Space():
            return Placement(nodes=tuple(dict.fromkeys(
                s.from_node for ring in element.boundary.value for s in ring)))
        case MaterialAssignment():
            return Placement(walls=(element.wall_id,) if element.wall_id else (),
                             slabs=(element.slab_id,) if element.slab_id else ())
        case Measurement():
            refs = (element.first, element.second)
            return Placement(nodes=tuple(r.node_id for r in refs if isinstance(r, NodeRef)),
                             walls=tuple(r.wall_id for r in refs if isinstance(r, WallSideRef)),
                             openings=tuple(r.opening_id for r in refs if isinstance(r, OpeningEdgeRef)))
    return None


def _wall_ends(index: Index, wall_id: str) -> tuple[Point, ...]:
    wall = index.walls.get(wall_id)
    return () if wall is None else tuple(
        index.nodes[n].position.value for n in (wall.start_node, wall.end_node) if n in index.nodes)


def _placed_points(level: Level, index: Index, at: Placement) -> tuple[Point, ...]:
    """Lage auf dieser Etage, soweit die Bezüge dort bestehen."""
    out = [index.nodes[i].position.value for i in at.nodes if i in index.nodes]
    for i in at.walls:
        ends = _wall_ends(index, i)
        if at.offset is not None and at.width is not None and len(ends) == 2 and ends[0] != ends[1]:
            a, b = ends
            length2 = g.dist2(a.xy, b.xy)
            ends = tuple(
                Point(x=a.x + g.scale_round(b.x - a.x, d, length2), y=a.y + g.scale_round(b.y - a.y, d, length2))
                for d in (min(at.offset, isqrt(length2)), min(at.offset + at.width, isqrt(length2))))
        out += ends
    for i in at.openings:
        inner = placement_of(index.openings[i]) if i in index.openings else None
        if inner is not None:
            out += _placed_points(level, index, inner)
    out += [p for s in level.slabs if s.id in at.slabs for p in s.outline.value]
    return tuple(out)


def _box(points: Iterable[Point]) -> tuple[Point, ...]:
    xy = [p.xy for p in points]
    if not xy:
        return ()
    xs, ys = [p[0] for p in xy], [p[1] for p in xy]
    return (Point(x=min(xs), y=min(ys)), Point(x=max(xs), y=max(ys)))


def _compact(element_type: str, points: tuple[Point, ...]) -> tuple[Point, ...]:
    if element_type == "node":
        return points[:1]
    if element_type in ("wall", "opening") or (element_type == "measurement" and len(points) == 2):
        return points if len(points) == 2 else ()
    return _box(points)


def _center2(points: tuple[Point, ...]) -> g.XY:
    """Doppelte Mitte, damit sie ganzzahlig bleibt."""
    return (points[0].x + points[-1].x, points[0].y + points[-1].y)


def _turn(o: g.XY, a: g.XY, b: g.XY) -> int:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _hull(points: tuple[Point, ...]) -> tuple[g.XY, ...]:
    """Konvexe Hülle gegen den Uhrzeigersinn. Unabhängig von Reihenfolge, Zwischenpunkten und Innenringen."""
    xy = sorted({p.xy for p in points})
    if len(xy) < 3:
        return tuple(xy)
    half: list[list[g.XY]] = []
    for row in (xy, xy[::-1]):
        out: list[g.XY] = []
        for p in row:
            while len(out) > 1 and _turn(out[-2], out[-1], p) <= 0:
                out.pop()
            out.append(p)
        half.append(out[:-1])
    return (*half[0], *half[1])


def _shape(hull: tuple[g.XY, ...]) -> tuple[Point, tuple[int, int]]:
    """Schwerpunkt sowie Durchmesser und Fläche je Durchmesser. Bewusst ohne Auswahl einer Kante oder Achse:
    diese Grössen ändern sich mit Drehung und kleinen Ungenauigkeiten nicht sprunghaft."""
    far = max((g.dist2(a, b), a, b) for a in hull for b in hull)
    long = isqrt(far[0])
    ox, oy = hull[0]
    area2 = cx = cy = 0
    for (ax, ay), (bx, by) in zip(hull[1:], hull[2:]):
        twice = _turn(hull[0], (ax, ay), (bx, by))
        area2 += twice
        cx += twice * (ax + bx - 2 * ox)
        cy += twice * (ay + by - 2 * oy)
    if area2 == 0:
        (ax, ay), (bx, by) = far[1:]
        return Point(x=(ax + bx) // 2, y=(ay + by) // 2), (min(long, MAX_MM), 0)
    return (Point(x=ox + cx // (3 * area2), y=oy + cy // (3 * area2)),
            (min(long, MAX_MM), min(area2 // (2 * long), MAX_MM)))


def _edges(points: tuple[Point, ...]) -> tuple[Point, ...]:
    """Längste Aussenkanten als Punktpaare, die längste zuerst. Zwischenpunkte auf einer Kante teilen sie nicht."""
    ring = list(dict.fromkeys(p.xy for p in points))
    k = 0
    while k < len(ring) and len(ring) > 3:
        a, b = ring[k - 1], ring[(k + 1) % len(ring)]
        if abs(_turn(a, b, ring[k])) <= SAME_POINT_MM * isqrt(g.dist2(a, b)):
            del ring[k]
        else:
            k += 1
    longest = sorted(g.edges(ring), key=lambda e: (-g.dist2(*e), e))[:EDGES_STORED] if len(ring) > 2 else []
    return tuple(Point(x=x, y=y) for e in longest for x, y in e)


def _holds(hull: tuple[g.XY, ...], x: int, y: int, margin: int) -> bool:
    """Punkt in der Hülle oder höchstens so weit ausserhalb."""
    return len(hull) > 2 and all(
        _turn(a, b, (x, y)) >= -margin * isqrt(g.dist2(a, b)) for a, b in zip(hull, (*hull[1:], hull[0])))


def _nearest(points: Iterable[Point], center2: g.XY, count: int, exclude: tuple[Point, ...],
             inside: tuple[g.XY, ...]) -> tuple[Point, ...]:
    cx, cy = center2
    ranked = sorted({((2 * p.x - cx) ** 2 + (2 * p.y - cy) ** 2, p.x, p.y) for p in points})
    out: list[tuple[int, int]] = []
    skip = [p.xy for p in exclude]
    for _, x, y in ranked:
        if inside and _holds(inside, x, y, SURROUNDINGS_MM):
            continue
        # doppelt erkannte Knoten zählen einmal
        if any(abs(x - a) <= SAME_POINT_MM and abs(y - b) <= SAME_POINT_MM for a, b in (*skip, *out)):
            continue
        out.append((x, y))
        if len(out) == count:
            break
    return tuple(Point(x=x, y=y) for x, y in out)


def _points(level: Level, index: Index, element: Item) -> tuple[tuple[Point, ...], tuple[Point, ...]]:
    """Punkte des Elements und Enden seiner Wirtswand."""
    at = placement_of(element)
    match element:
        case Node():
            points: tuple[Point, ...] = (element.position.value,)
        case Slab() | Stair() | FixedElement():
            points = tuple(element.outline.value)
        case _:
            points = () if at is None else _placed_points(level, index, at)
    return points, _wall_ends(index, element.host_wall) if isinstance(element, Opening) else ()


def observe(level: Level, index: Index, element: Item, *, extra: Iterable[Point] = (),
            count: int = AROUND_STORED) -> Sighting:
    """Sichtung eines Elements. `extra`: weitere bekannte Knotenlagen dieser Etage."""
    points, host = _points(level, index, element)
    return _sight(level, index, element.type, points, extra=extra, count=count, host=host,
                  size=element.value.value if isinstance(element, Measurement) else None)


def _sight(level: Level, index: Index, kind: str, points: tuple[Point, ...], *, host: tuple[Point, ...] = (),
           extra: Iterable[Point] = (), count: int = AROUND_STORED, size: int | None = None) -> Sighting:
    geometry = _compact(kind, points)
    # ein Mass mit Wandbezug hat mehr als zwei Punkte und wird wie eine Fläche behandelt
    hull = () if kind == "node" or not geometry or (kind in SEGMENTS and len(points) == 2) else _hull(points)
    center, form = _shape(hull) if hull else (None, ())
    around: tuple[Point, ...] = ()
    if geometry and count:
        # eigene Knoten sind Form, nicht Umgebung; nur bei Öffnungen verorten sie das Element
        own = () if kind in ("opening", "slab", "stair", "fixed_element") else points
        around = _nearest((*(n.position.value for n in index.nodes.values()), *extra),
                          _center2(geometry) if center is None else (2 * center.x, 2 * center.y), count, own,
                          hull if kind in ("space", "slab") else ())
    return Sighting(
        element_type=kind, level_id=level.id, calibrated=level.scale_status.value == "calibrated",
        scale_stamp=level.scale_stamp, geometry=geometry, center=center, form=form,
        around=around, host=host if len(host) == 2 else (), size=size,
        edges=_edges(points) if kind in CONFUSABLE and kind not in SEGMENTS else ())


# --- Vergleich -----------------------------------------------------------------


def _length(points: tuple[Point, ...]) -> int:
    return isqrt(g.dist2(points[0].xy, points[-1].xy)) if len(points) == 2 else 0


def _middle(s: Sighting) -> g.XY:
    """Doppelte Mitte, bei Flächen unabhängig von der Drehung."""
    return _center2(s.geometry) if s.center is None else (2 * s.center.x, 2 * s.center.y)


def _sides(s: Sighting) -> tuple[int, int]:
    """Grösste Ausdehnung und mittlere Breite; Strecken haben nur eine Länge."""
    return (s.form[0], s.form[1]) if len(s.form) == 2 else (_length(s.geometry), 0)


def _long_range(s: Sighting) -> tuple[int, int]:
    """Kleinste und grösste Länge, die eine Strecke anstelle dieses Elements haben kann.

    Bei Flächen von der langen Seite des Rechtecks mit gleicher Fläche und gleichem Durchmesser bis zum Durchmesser.
    Nahe am Quadrat ist diese Seite ungenau; deshalb wird sie dort eher zu kurz angesetzt.
    Bei L-Formen ist die längste Aussenkante kürzer; sie zählt mit."""
    far, width = _sides(s)
    if len(s.form) != 2:
        return (far, far)
    area2, square = 2 * far * width, far * far
    side = (isqrt(square + area2) + isqrt(max(0, square - area2 - 2 * far * SHAPE_MM))) // 2
    return (min(side, _length(s.edges[:2])) if s.edges else side, far)


def _similar_long(a: Sighting, b: Sighting) -> bool:
    (a0, a1), (b0, b1) = _long_range(a), _long_range(b)
    return max(a0, b0) <= min(a1, b1) or _close(a1, b0) or _close(a0, b1)


def _close(a: int, b: int) -> bool:
    return abs(a - b) <= max(SHAPE_MM, max(a, b) * SHAPE_PERCENT // 100)


def _same_ratio(a: tuple[int, int], b: tuple[int, int]) -> bool:
    """Gleiches Verhältnis beider Masse: Form ohne Massstab."""
    x, y = a[0] * b[1], a[1] * b[0]
    return min(*a, *b) > 0 and 100 * abs(x - y) <= SHAPE_PERCENT * max(x, y)


def _parallel(a: tuple[Point, ...], b: tuple[Point, ...]) -> bool:
    ux, uy = a[1].x - a[0].x, a[1].y - a[0].y
    return _same_direction(ux, uy, b[1].x - b[0].x, b[1].y - b[0].y)


def _same_direction(ux: int, uy: int, vx: int, vy: int) -> bool:
    # höchstens 15 Grad: sin² <= 0,067
    return 1000 * (ux * vy - uy * vx) ** 2 <= 67 * (ux * ux + uy * uy) * (vx * vx + vy * vy)


def _within(a: tuple[Point, ...], b: tuple[Point, ...], limit: int) -> bool:
    ca, cb = _center2(a), _center2(b)
    return abs(ca[0] - cb[0]) <= 2 * limit and abs(ca[1] - cb[1]) <= 2 * limit


def _edge_pairs(new: Sighting, old: Sighting) -> list[tuple[tuple[Point, ...], tuple[Point, ...]]]:
    """Strecke des einen und gleich lange Aussenkanten des anderen, jeweils (neu, alt)."""
    def lines(s: Sighting) -> list[tuple[Point, ...]]:
        return [s.edges[k:k + 2] for k in range(0, len(s.edges), 2)] if s.edges else [s.geometry]

    if bool(new.edges) == bool(old.edges):
        return []
    return [(a, b) for a in lines(new) for b in lines(old) if _close(_length(a), _length(b))]


def _on_same_line(a: tuple[Point, ...], b: tuple[Point, ...]) -> bool:
    """Gleiche Richtung, seitlich nah und mindestens halb überlappend (geteilt, zusammengeführt, verlängert)."""
    if not _parallel(a, b):
        return False
    if _length(a) < _length(b):
        a, b = b, a
    p, ux, uy = a[0], a[1].x - a[0].x, a[1].y - a[0].y
    length2 = ux * ux + uy * uy
    if length2 == 0:
        return False
    cx, cy = _center2(b)
    lateral = ux * (cy - 2 * p.y) - uy * (cx - 2 * p.x)
    if lateral * lateral > 4 * DELETION_MATCH_MM**2 * length2:
        return False
    t = sorted((q.x - p.x) * ux + (q.y - p.y) * uy for q in b)
    return 2 * (min(t[1], length2) - max(t[0], 0)) >= t[1] - t[0] > 0


def same_place(kind: str, a: tuple[Point, ...], b: tuple[Point, ...]) -> bool:
    if not a or not b or len(a) != len(b):
        return False
    if len(a) == 1:
        return _within(a, b, DELETION_MATCH_MM)
    if kind in SEGMENTS:
        if _within(a, b, DELETION_MATCH_MM) and _parallel(a, b):
            return True
        return kind != "measurement" and _on_same_line(a, b)
    if _within(a, b, DELETION_MATCH_MM):
        return True
    w = min(a[1].x, b[1].x) - max(a[0].x, b[0].x)
    h = min(a[1].y, b[1].y) - max(a[0].y, b[0].y)
    smaller = min((p[1].x - p[0].x) * (p[1].y - p[0].y) for p in (a, b))
    return w > 0 and h > 0 and 2 * w * h >= smaller


def _aligned(ux: int, uy: int, a: tuple[Point, ...], b: tuple[Point, ...]) -> bool:
    """Liegt a nach der Drehung in Richtung von b?"""
    x, y = a[1].x - a[0].x, a[1].y - a[0].y
    vx, vy = b[1].x - b[0].x, b[1].y - b[0].y
    return _same_direction(x * ux - y * uy, x * uy + y * ux, vx, vy)


def _surroundings(a: tuple[Point, ...], a_at: g.XY, b: tuple[Point, ...], b_at: g.XY,
                  mode: Mode, run: Run, more_than: int = 0,
                  along: tuple[tuple[Point, ...], tuple[Point, ...]] | None = None) -> int | None:
    """Zahl der Nachbarknoten in gleicher Anordnung um die Mitte, unabhängig von Ursprung und Drehung
    (`scale_free`: auch vom Massstab). 0: passt nicht; unter der Mindestzahl.
    None: zu wenige Knoten für eine Aussage. `along`: Strecken, die dabei aufeinander liegen müssen."""
    one, two = run.surroundings.star(a, a_at), run.surroundings.star(b, b_at)
    size = min(one.size, two.size)
    if size < 3:
        return None
    # ohne Massstab ist eine Übereinstimmung leichter Zufall: dann drei Viertel
    share = -(-size * SURROUNDINGS_SHARE // 100) if mode == "metric" else (3 * size + 3) // 4
    need = max(3, share, more_than + 1)
    if need > size or (mode == "metric" and run.surroundings.similar_lengths(one, two) < need):
        return 0
    # auch Gemerktes zählt voll: das Budget hängt nicht davon ab, was schon verglichen wurde
    run.spend(one.size * two.size)
    if along is None:
        return run.surroundings.best(one, two, mode == "metric", need)
    first, second = along
    return run.surroundings.best(one, two, mode == "metric", need, tuple(p.xy for p in (*first, *second)),
                                 lambda ux, uy: _aligned(ux, uy, first, second))


@dataclass(frozen=True)
class Match:
    deletion_id: str
    certainty: Certainty
    reasons: tuple[Reason, ...]


RANK: dict[Certainty, int] = {"certain": 3, "likely": 2, "uncertain": 1}


def _compare(new: Sighting, old: Sighting, run: Run, *, comparable: bool, same_host: bool, anchored: bool,
             sure: bool = True, placed: bool = False) -> tuple[Certainty, tuple[Reason, ...], int | None] | None:
    """`comparable`: beide Lagen in demselben Massstab. `anchored`: Wand oder Wirtswand hängt an Knoten,
    die schon vor dem Vorschlag bestanden. Dritter Wert: Zahl übereinstimmender Nachbarknoten
    (AROUND_COMPARED, wenn alle passen);
    None, wenn der Treffer nicht auf der Umgebung beruht. `sure`: `comparable` ist belegt, nicht nur angenommen.
    `placed`: der ganze Lauf ist ausgerichtet; dann zählt nur die Lage, gleiche Umgebung wäre blosse Symmetrie."""
    run.spend(COMPARE_COST)
    kind, old_kind = new.element_type, old.element_type
    same_level = new.level_id == old.level_id
    if not new.geometry or not old.geometry:
        # Mass ohne Lage (Boden-Decke): nur Etage und Wert unterscheiden es
        if kind == old_kind == "measurement" and not new.geometry and not old.geometry:
            if same_level or (new.size is not None and old.size is not None and _close(new.size, old.size)):
                return "uncertain", ("same_shape",), None
        return None
    sides_new, sides_old = _sides(new), _sides(old)
    if kind != old_kind:
        if not {kind, old_kind} <= set(CONFUSABLE) or not comparable:
            return None
        return _compare_types(new, old, run, sure, placed)

    # ein Punkt hat keine Form
    shape = kind != "node" and _close(sides_new[0], sides_old[0]) and _close(sides_new[1], sides_old[1])
    form: Reason = "same_shape" if shape else "other_shape"
    if comparable and same_place(kind, new.geometry, old.geometry):
        return ("likely" if shape else "uncertain"), ("same_place", form), None
    # Auch auf derselben Etage kann ein Lauf mit anderem Ursprung liegen. Gesichert ist die Lage nur, wenn die
    # Wandenden auf den damals festgehaltenen Knoten liegen; dann wäre eine gleiche Umgebung blosse Symmetrie.
    ends = new.host if kind == "opening" else new.geometry if kind == "wall" else ()
    fixed = anchored and same_level and comparable and len(ends) == 2 and all(
        any(_within((e,), (p,), SAME_POINT_MM) for p in (*old.around, *old.host, *(
            old.geometry if kind == "wall" else ()))) for e in ends)
    around = 0 if fixed or placed else _surroundings(old.around, _middle(old), new.around, _middle(new),
                           "metric" if comparable else "scale_free", run)
    if around:
        size = min(len(old.around), len(new.around))
        full = 4 * around >= 3 * size
        if around >= size:
            # Alles Bekannte passt: das kann kein bestehendes Element überbieten, nur weil dort mehr Knoten liegen
            around = AROUND_COMPARED
        return ("likely" if shape and comparable and full else "uncertain"), (
            ("same_surroundings", form) if comparable else ("same_surroundings", "other_scale")), around
    if kind == "slab":
        around = None  # ihre Knoten liegen unter ihr; fremde Nachbarn sind kein Gegenbeweis, die Form entscheidet
    if comparable and shape:
        if kind == "opening" and (same_host or (
                old.host and new.host and same_place("wall", old.host, new.host))):
            return "uncertain", ("moved", "same_host", "same_shape"), None
        if (kind in ("wall", "space", "slab", "stair", "fixed_element")
                and _within(new.geometry, old.geometry, MOVED_MM) and (same_level or around is None or sure)
                # auf derselben Mitte auch gedreht: gleiche Länge ist dort kaum Zufall
                and (kind != "wall" or _parallel(new.geometry, old.geometry)
                     or _within(new.geometry, old.geometry, DELETION_MATCH_MM))):
            return "uncertain", ("moved", "same_shape"), None if around is None else _to_outvote(new, old)
        if kind == "opening" and not fixed and not placed and old.host and new.host and _surroundings(
                old.around, _center2(old.host), new.around, _center2(new.host), "metric", run):
            return "uncertain", ("moved", "same_host", "same_shape"), 0
    if around is None and kind != "node":
        # zu wenig Umgebung, um eine Verwechslung auszuschliessen: dann entscheidet die Form, nie der Typ allein
        if comparable:
            if shape and (not old.host or not new.host or _close(_length(old.host), _length(new.host))):
                return "uncertain", ("few_surroundings", "same_shape"), None
        elif _same_form(kind, new, sides_new, old, sides_old):
            return "uncertain", ("few_surroundings", "other_scale"), None
    return None


def _to_outvote(new: Sighting, old: Sighting) -> int | None:
    """Verschobenes auf anderer Etage: passt mehr als dieser Teil der Umgebung (drei Viertel) zu einem bestehenden
    gleichen Element, ist es dessen Gegenstück."""
    size = min(len(new.around), len(old.around))
    return None if new.level_id == old.level_id or size < 3 else 3 * size // 4


def _compare_types(new: Sighting, old: Sighting, run: Run, sure: bool,
                   placed: bool = False) -> tuple[Certainty, tuple[Reason, ...], int | None] | None:
    """Verwechselbare Typen. Eine Strecke kann in der Mitte oder auf einer Kante einer Fläche erkannt werden."""
    run.spend(len(new.edges) + len(old.edges))
    long, pairs = _similar_long(new, old), _edge_pairs(new, old)

    def near(limit: int) -> tuple[Reason, ...] | None:
        if long and _within(new.geometry, old.geometry, limit):
            return ("other_type",)
        return ("other_type", "on_edge") if any(_within(a, b, limit) and _parallel(a, b) for a, b in pairs) else None

    place = near(DELETION_MATCH_MM)
    if place:
        return "uncertain", (*place, "same_place", "same_shape"), _to_outvote(new, old) if "on_edge" in place else None
    hits = _surroundings(old.around, _middle(old), new.around, _middle(new), "metric", run) if long and not placed else 0
    if hits:
        return "uncertain", ("other_type", "same_surroundings", "same_shape"), hits
    moved = near(MOVED_MM) if sure else None
    if moved:
        return "uncertain", (*moved, "moved", "same_shape"), _to_outvote(new, old)
    best = 0
    for a, b in () if placed else pairs:
        best = max(best, _surroundings(
            old.around, _center2(b), new.around, _center2(a), "metric", run, best, (b, a)) or 0)
    if not best:
        return None
    if best >= min(len(old.around), len(new.around)):
        best = AROUND_COMPARED  # wie oben: alles Bekannte passt
    return "uncertain", ("other_type", "on_edge", "same_surroundings", "same_shape"), best


def _same_form(kind: str, new: Sighting, sides_new: tuple[int, int], old: Sighting, sides_old: tuple[int, int]) -> bool:
    """Form ohne gemeinsamen Massstab."""
    if kind == "opening" and new.host and old.host:
        return _same_ratio((sides_new[0], _length(new.host)), (sides_old[0], _length(old.host)))
    if new.form and old.form and min(*sides_new, *sides_old) > 0:
        return _same_ratio(sides_new, sides_old)
    # eine Strecke allein hat ohne Massstab keine Form: verwechselbar nur, wenn beide gleich kahl stehen
    return len(new.around) == len(old.around)


@dataclass
class Run:
    """Zusammenhang eines Vorschlags: das vollständige Bild, nicht nur die bisherigen Operationen."""

    base: Building | None = None
    """Stand vor dem Vorschlag. Nur dessen Elemente gelten als bestehend, nicht die eben angelegten."""
    contexts: list[Context] = field(default_factory=lambda: [{}])
    """Sichten auf den Vorschlag (alles; nur Übernommenes). Ein Treffer in einer davon genügt."""
    known: dict[str, Conflict] = field(default_factory=dict)
    """Alle je festgehaltenen Konflikte, auch ausserhalb des aktuellen Standes."""
    overflow: list[Conflict] | None = None
    """Nimmt Konflikte auf, die im Stand keinen Platz haben; `history` speichert sie in der Revision."""
    raised: str | None = None
    """Von der letzten Operation erzeugter Konflikt."""
    repeated: str | None = None
    """Früherer Konflikt, der die letzte Operation bereits abdeckt."""
    accepted_before: bool = False
    """Die Neuanlage dieses Konflikts war schon angenommen und wurde zurückgenommen; ihre ID darf wiederkommen."""
    conflict_points: int = 0
    compared: int = 0
    limit: int | None = None
    """Vergleichsbudget; ohne Angabe das eines Vorschlags."""
    recheck: bool = False
    """Nachprüfung bestehender Elemente: was auf ihrer eigenen Etage gelöscht wurde, stand neben ihnen."""
    only: frozenset[str] | None = None
    """Nur diese Löschvermerke."""
    unchecked: tuple[tuple[str, tuple[str, ...]], ...] = ()
    """Nach dem Kalibrieren Ungeklärtes: Löschvermerk und mögliche Fundstellen."""
    surroundings: Surroundings = field(default_factory=Surroundings)
    """Schon verglichene Umgebungen; über alle Durchgänge eines Vorschlags derselbe Speicher."""
    _by_deletion: dict[str, dict[str, Conflict]] = field(default_factory=dict)
    _index: dict[tuple[str, int], tuple[Level, Index]] = field(default_factory=dict)
    _live: dict[tuple[str, str], list[Sighting]] = field(default_factory=dict)
    _before: dict[str, set[str]] = field(default_factory=dict)
    _locked: dict[tuple[str, str, int], bool] = field(default_factory=dict)
    _frames: dict[tuple[str, str, int], Frame] = field(default_factory=dict)
    _today: dict[tuple[str, int], tuple[Level, Sighting | None]] = field(default_factory=dict)
    _onto: dict[tuple[str, str, str, int], list[Sighting]] = field(default_factory=dict)
    _units: dict[tuple[str, str], list[Sighting]] = field(default_factory=dict)

    def spend(self, pairs: int) -> None:
        self.compared += pairs
        if self.compared > (MAX_COMPARISONS if self.limit is None else self.limit):
            raise TooManyComparisons

    def remember(self, conflict: Conflict) -> None:
        self.known[conflict.id] = conflict
        if conflict.deletion_id is not None:
            self._by_deletion.setdefault(conflict.deletion_id, {})[conflict.id] = conflict

    def of_deletion(self, deletion_id: str) -> list[Conflict]:
        return list(self._by_deletion.get(deletion_id, {}).values())

    def index(self, level: Level, context: int = 0) -> Index:
        """Index der Etage mitsamt allem, was der Vorschlag dort anlegt. Nur die letzte Fassung wird gehalten."""
        cached = self._index.get((level.id, context))
        if cached is None or cached[0] is not level:
            index = Index(level)
            for item in self.contexts[context].get(level.id, ()):
                target: dict[str, Any] | None = (
                    index.nodes if isinstance(item, Node) else index.walls if isinstance(item, Wall)
                    else index.openings if isinstance(item, Opening) else None)
                if target is not None:
                    target.setdefault(item.id, item)
            cached = self._index[(level.id, context)] = (level, index)
        return cached[1]

    def before(self, building: Building, level_id: str) -> set[str]:
        """Knoten, die es auf dieser Etage schon vor dem Vorschlag gab."""
        if level_id not in self._before:
            self._before[level_id] = {
                n.id for x in (self.base or building).levels if x.id == level_id for n in x.nodes}
        return self._before[level_id]

    def live(self, building: Building, level_id: str, kind: str) -> list[Sighting]:
        """Vor dem Vorschlag bestehende Elemente dieser Etage."""
        key = (level_id, kind)
        if key not in self._live:
            level = next((x for x in (self.base or building).levels if x.id == level_id), None)
            index = None if level is None else Index(level)
            self._live[key] = [] if level is None or index is None else [
                observe(level, index, x) for x in level.items() if x.type == kind]
        return self._live[key]

    def today(self, own: Level | None, d: Deletion, context: int) -> Sighting | None:
        """Heutige Lage des Gelöschten; je Fassung der Etage einmal bestimmt."""
        if own is None or d.placement is None:
            return None
        cached = self._today.get((d.id, context))
        if cached is None or cached[0] is not own:
            self.spend(len(own.nodes))
            cached = self._today[(d.id, context)] = own, current(own, d, self.index(own, context))
        return cached[1]

    def frame(self, building: Building, level: Level, own: Level, context: int = 0) -> Frame:
        """Lage des Laufs auf `level` gegenüber der bestehenden Etage `own`; je Lauf einmal bestimmt."""
        key = (level.id, own.id, context)
        if key not in self._frames:
            self.spend(0)  # verbrauchtes Budget: nicht erst vorbereiten
            self._frames[key] = _frame(building, self.index(level, context), own, self)
        return self._frames[key]

    def onto(self, building: Building, level: Level, element: Item, own: Level, context: int = 0) -> list[Sighting]:
        """Das Element, wie es in jeder möglichen Ausrichtung auf `own` läge."""
        key = (level.id, element.id, own.id, context)
        if key not in self._onto:
            fits = self.frame(building, level, own, context).alignment.fits
            self.spend(COMPARE_COST * len(fits))
            self._onto[key] = [_onto(level, self.index(level, context), element, own, fit)
                               for fit in fits]
        return self._onto[key]

    def live_units(self, building: Building, own: Level, kind: str, unit: float) -> list[Sighting]:
        """Wie `live`, in den angenommenen mm der Ausrichtung."""
        key = (own.id, kind)
        if key not in self._units:
            self._units[key] = [resized(x, unit) for x in self.live(building, own.id, kind)]
        return self._units[key]


def current(level: Level | None, d: Deletion, index: Index | None) -> Sighting | None:
    """Heutige Lage des gelöschten Elements, wenn seine Bezüge verschoben wurden. None, sobald einer fehlt."""
    if level is None or index is None or d.placement is None or level.scale_stamp != d.placement.scale_stamp:
        return None
    at = d.placement
    if not (index.nodes.keys() >= set(at.nodes) and index.walls.keys() >= set(at.walls)
            and index.openings.keys() >= set(at.openings) and {s.id for s in level.slabs} >= set(at.slabs)):
        return None
    points = _placed_points(level, index, at)
    if not _compact(d.element_type, points):
        return None
    return _sight(level, index, d.element_type, points,
                  host=_wall_ends(index, at.walls[0]) if d.element_type == "opening" else ())


def match_deletion(building: Building, level: Level | None, element: Item | Level, run: Run) -> Match | None:
    """Bester Löschvermerk, dem eine automatische Neuanlage widerspricht oder widersprechen könnte."""
    for d in reversed(building.deletions):
        if d.element_id == element.id:
            return Match(d.id, "certain", ("same_id",))
    if level is None or isinstance(element, Level):
        return None
    first: Sighting | None = None
    for context in range(len(run.contexts)):
        new = observe(level, run.index(level, context), element, count=AROUND_COMPARED)
        if new == first and not isinstance(element, Node):
            continue
        found = _match(building, level, element, new, run, context)
        if found is not None:
            return found
        first = new
    return None


def _match(building: Building, level: Level, element: Item, new: Sighting, run: Run, context: int) -> Match | None:
    group = CONFUSABLE if element.type in CONFUSABLE else (element.type,)
    marks = [d for d in building.deletions if d.element_type in group
             and (run.only is None or d.id in run.only) and not (run.recheck and d.level_id == level.id)]
    if not marks:
        return None
    if isinstance(element, Node):
        # ein Knoten trägt nur Wände: gehört eine davon nicht zu Gelöschtem, wird er gebraucht
        nodes = run.index(level, context).nodes
        walls = [w for w in run.index(level, context).walls.values() if element.id in (w.start_node, w.end_node)
                 and {w.start_node, w.end_node} <= nodes.keys()]
        if any(not _wall_locked(building, level, w, run, context) for w in walls):
            return None
    levels = {x.id: x for x in building.levels}
    host = element.host_wall if isinstance(element, Opening) else None
    index = run.index(level, context)
    carrier = index.walls.get(host) if host is not None else element
    anchored = isinstance(carrier, Wall) and {carrier.start_node, carrier.end_node} <= run.before(building, level.id)
    best: tuple[tuple[int, str, str], Match] | None = None
    redetected: bool | None = None
    live: dict[str, int] = {}
    for d in marks:
        own = levels.get(d.level_id)
        found: tuple[Certainty, tuple[Reason, ...], int | None] | None = None
        same_host = host is not None and d.placement is not None and host in d.placement.walls
        for old in d.sightings:
            at = levels.get(old.level_id)
            if run.recheck and old.level_id == level.id:
                continue
            # ohne die Etage ist unbekannt, ob ihr Massstab noch gilt
            stale = at is None or at.scale_stamp != old.scale_stamp
            comparable = (new.calibrated and old.calibrated and not stale) or (
                new.level_id == old.level_id and new.scale_stamp == old.scale_stamp)
            other = None if stale or at is None or at.id == level.id else at
            if run.recheck and other is not None and other.scale_status.value == "calibrated":
                frame = run.frame(building, level, other, context)
                if frame.covers(old):
                    # die Lage im anderen Grundriss ist bekannt: Koordinaten und Umgebung sagen nicht mehr
                    result = _placed(building, level, element, old, other, run, context)
                    if result is not None:
                        found = found or result
                    continue
            result = _compare(new, old, run, comparable=comparable, same_host=same_host,
                                  anchored=anchored)
            if result is None and new.calibrated and old.calibrated and (not comparable or old.recalibrated):
                # früherer Massstab: umgekehrt auch in Millimetern bzw. ohne Massstab prüfen
                result = _compare(new, old, run, comparable=not comparable, same_host=same_host,
                                  anchored=anchored, sure=False)
            if result is None and not comparable and other is not None:
                # die eigene Umgebung reicht nicht: Lage im ganzen Grundriss
                result = _placed(building, level, element, old, other, run, context)
            if result is not None and (
                    found is None or (RANK[result[0]], result[2] or 0) > (RANK[found[0]], found[2] or 0)):
                found = result
        if d.element_type == element.type and (found is None or found[0] == "uncertain"):
            corners = len(d.placement.nodes) if d.placement is not None else 0
            run.spend(COMPARE_COST + corners * corners // 50)  # der Durchmesser vergleicht alle Eckpunkte
            today = run.today(own, d, context)
            if new.calibrated and today is not None and same_place(element.type, new.geometry, today.geometry):
                alike = _close(_sides(today)[0], _sides(new)[0])
                found = ("likely" if alike else "uncertain"), (
                    "same_place", "same_shape" if alike else "other_shape"), None
        if found is None:
            continue
        certainty, reasons, hits = found
        if "on_edge" in reasons or "moved" in reasons or not {"same_place", "other_type"} & set(reasons):
            if redetected is None:
                redetected = _is_live(building, level, new, run)
            if redetected:
                continue
            if hits is not None:
                # passt strikt besser zu einem noch bestehenden Element des Ursprungsgeschosses?
                if d.level_id not in live:
                    live[d.level_id] = _best_live(building, own, new, run)
                if live[d.level_id] > hits:
                    continue
        source = element.existence.provenance.source_id
        hints: tuple[Reason, ...] = (
            "same_level" if d.level_id == level.id else "other_level",
            "unknown_source" if None in (source, d.provenance.source_id)
            else "same_source" if source == d.provenance.source_id else "other_source")
        if d.element_type != element.type and "other_type" not in reasons:
            hints = ("other_type", *hints)
        rank = (RANK[certainty], d.deleted_at, d.id)
        if best is None or rank > best[0]:
            best = rank, Match(d.id, certainty, (*reasons, *hints))
    return best[1] if best else None


def _wall_locked(building: Building, level: Level, wall: Wall, run: Run, context: int) -> bool:
    key = (level.id, wall.id, context)
    if key not in run._locked:
        # eine bestehende Wand ist nicht gelöscht
        exists = wall.existence.protected if run.recheck else any(w.id == wall.id for w in level.walls)
        new = observe(level, run.index(level, context), wall, count=AROUND_COMPARED)
        run._locked[key] = not exists and (
            any(d.element_id == wall.id for d in building.deletions)
            or _match(building, level, wall, new, run, context) is not None)
    return run._locked[key]


def _is_live(building: Building, level: Level, new: Sighting, run: Run) -> bool:
    """An dieser Stelle steht schon ein gleiches Element: es ist dessen Wiedererkennung, nicht die des gelöschten."""
    return _among(new, run.live(building, level.id, new.element_type), run)


def _among(new: Sighting, known: list[Sighting], run: Run) -> bool:
    run.spend(len(known))
    return any(same_element(new, old) for old in known)


def same_element(new: Sighting, old: Sighting) -> bool:
    """Gleiche Art, Stelle, Länge und Breite: Wiedererkennung."""
    return bool(old.geometry and new.geometry) and _within(new.geometry, old.geometry, SURROUNDINGS_MM) and same_place(
        new.element_type, new.geometry, old.geometry) and all(map(_close, _sides(old), _sides(new)))


def _outline(s: Sighting) -> tuple[g.XY, ...]:
    """Enden einer Strecke oder konvexer Umriss einer Fläche; leer bei Punkten."""
    if s.edges:
        return _hull(s.edges)
    if len(s.geometry) != 2 or s.geometry[0] == s.geometry[1]:
        return ()
    a, b = s.geometry
    if len(s.form) != 2:
        return a.xy, b.xy
    return _hull((a, Point(x=b.x, y=a.y), b, Point(x=a.x, y=b.y)))


def _samples(outline: tuple[g.XY, ...]) -> list[g.XY]:
    if len(outline) == 2:
        (ax, ay), (bx, by) = outline
        return [(ax + (bx - ax) * k // 24, ay + (by - ay) * k // 24) for k in range(1, 24, 2)]
    # zwei Umläufe, der äussere bei 7/8, der innere bei der Hälfte des Wegs von der Mitte zum Rand
    n = len(outline)
    cx, cy = sum(p[0] for p in outline) // n, sum(p[1] for p in outline) // n
    rim = [(ax + (bx - ax) * k // 8, ay + (by - ay) * k // 8)
           for (ax, ay), (bx, by) in g.edges(outline) for k in range(1, 8, 2)]
    return [(cx + (x - cx) * f // 8, cy + (y - cy) * f // 8) for x, y in rim for f in (4, 7)]


def _on(outline: tuple[g.XY, ...], p: g.XY, margin: int) -> bool:
    """Punkt auf der Fläche oder neben der Strecke, aber nicht über deren Enden hinaus."""
    if len(outline) != 2:
        return _holds(outline, *p, margin)
    (ax, ay), (bx, by) = outline
    ux, uy, x, y = bx - ax, by - ay, p[0] - ax, p[1] - ay
    length2 = ux * ux + uy * uy
    return 0 <= x * ux + y * uy <= length2 and (ux * y - uy * x) ** 2 <= SURROUNDINGS_MM**2 * length2


def covers_more(new: Sighting, gone: Sighting, known: Iterable[Sighting]) -> bool:
    """Überdeckt `new` mindestens ein Drittel der gelöschten Stelle, das keines der bestehenden `known` überdeckt?
    Dann ist es mehr als deren Wiedererkennung, etwa eine ganze Wand statt des verbliebenen Teils."""
    there, here = _outline(gone), _outline(new)
    if not there or not here:
        return False
    others = [x for x in map(_outline, known) if x]
    # eine Wand am Rand eines Einbaus gehört auch bei kleiner Ungenauigkeit zu ihm
    margin = SURROUNDINGS_MM if len(there) == 2 else 0
    points = _samples(there)
    return 3 * sum(_on(here, p, 0) and not any(_on(x, p, margin) for x in others) for p in points) >= len(points)


def _best_live(building: Building, own: Level | None, new: Sighting, run: Run) -> int:
    """Beste Übereinstimmung der Umgebung mit einem bestehenden gleichen Element."""
    if own is None:
        return 0
    kind = new.element_type
    best = 0
    for old in run.live(building, own.id, kind):
        run.spend(COMPARE_COST)
        mode: Mode = "metric" if new.calibrated and old.calibrated else "scale_free"
        if old.geometry and (mode == "scale_free"
                             or _close(_sides(old)[0], _sides(new)[0])):
            best = max(best, _surroundings(
                old.around, _middle(old), new.around, _middle(new), mode, run, best) or 0)
    return best


# --- Ohne gemeinsamen Massstab: der ganze Lauf wird ausgerichtet -------------------


@dataclass(frozen=True)
class Frame:
    """Ausrichtung eines Laufs auf einer bestehenden Etage."""

    alignment: Alignment = Alignment()
    unit: float = 1.0
    """mm je Einheit der bestehenden Etage; ohne Massstab nur angenommen."""
    reference: tuple[complex, ...] = ()
    _covered: dict[tuple[Point, ...], bool] = field(default_factory=dict)
    _found: list[Grid] = field(default_factory=list)

    def covers(self, old: Sighting) -> bool:
        """Ausrichtung sicher, und an der gelöschten Stelle wurden mindestens drei Viertel der Knoten erkannt."""
        if not self.alignment.sure or len(old.around) < 3:
            return False
        if old.around not in self._covered:
            self._covered[old.around] = self._covers([complex(p.x, p.y) * self.unit for p in old.around])
        return self._covered[old.around]

    def _covers(self, around: list[complex]) -> bool:
        if not self._found:
            self._found.extend(Grid([self.reference[k] for k in fit.covered], 2 * SAME_POINT_MM)
                               for fit in self.alignment.fits)
        return all(4 * sum(grid.within(p) for p in around) >= 3 * len(around) for grid in self._found)


def _frame(building: Building, index: Index, own: Level, run: Run) -> Frame:
    """Bezug sind die Knoten und Wände der Etage samt den dort gelöschten."""
    gone = [(d.element_type, d.sightings[0].geometry) for d in building.deletions
            if d.sightings and d.level_id == own.id and (d.sightings[0].level_id, d.sightings[0].scale_stamp)
            == (own.id, own.scale_stamp)]
    old = Index(own)
    points = {n.position.value.xy for n in own.nodes}
    lines = {(a.xy, b.xy) for w in own.walls for a, b in [_wall_ends(old, w.id)]}
    for kind, at in gone:
        if kind in ("node", "wall"):
            points |= {p.xy for p in at}
        if kind == "wall" and len(at) == 2:
            lines.add((at[0].xy, at[1].xy))
    unit = 1.0
    if own.scale_status.value != "calibrated":
        # Toleranzen brauchen eine Grössenordnung: übliche Tür, sonst übliche Wand
        widths = sorted([o.width.value for o in own.openings]
                        + [_length(at) for kind, at in gone if kind == "opening" and _length(at)])
        lengths = sorted(isqrt(g.dist2(a, b)) for a, b in lines)
        if widths:
            unit = USUAL_OPENING_MM / widths[len(widths) // 2]
        elif lengths and lengths[len(lengths) // 2]:
            unit = USUAL_WALL_MM / lengths[len(lengths) // 2]
    doors = {_center2(at) for o in own.openings for at in [_points(own, old, o)[0]] if len(at) == 2}
    doors |= {_center2(at) for kind, at in gone if kind == "opening" and len(at) == 2}
    reference = distinct([complex(x, y) * unit for x, y in sorted(points)], SAME_POINT_MM)
    new_lines: set[tuple[g.XY, g.XY]] = set()
    for w in index.walls.values():
        ends = _wall_ends(index, w.id)
        if len(ends) == 2:
            new_lines.add((ends[0].xy, ends[1].xy))

    def line(ends: tuple[g.XY, g.XY], size: float = 1.0) -> Line:
        return complex(*ends[0]) * size, complex(*ends[1]) * size

    new_doors = set()
    for o in index.openings.values():
        at, host = _points(own, index, o)
        if len(at) == len(host) == 2:
            new_doors.add((_center2(at), (host[0].xy, host[1].xy)))
    reference_lines = [line(x, unit) for x in sorted(lines)]
    new_points = [complex(*p) for p in sorted({n.position.value.xy for n in index.nodes.values()})]
    drawn_lines = [line(x) for x in sorted(new_lines)]
    old_doors = [complex(*p) * (unit / 2) for p in sorted(doors)]
    openings = [(complex(*p) / 2, line(host)) for p, host in sorted(new_doors)]
    # in jedem Durchgang eines Vorschlags dieselbe: einmal gerechnet und gezählt
    key = (tuple(reference), tuple(reference_lines), tuple(new_points), tuple(drawn_lines), tuple(old_doors),
           tuple(openings))
    found = run.surroundings.alignments.get(key)
    if found is None:
        found = align(reference, reference_lines, new_points, drawn_lines, run.spend,
                      reference_openings=old_doors, openings=openings)
        run.surroundings.alignments[key] = found
    return Frame(found, unit, tuple(reference))


def resized(s: Sighting, unit: float) -> Sighting:
    if unit == 1.0:
        return s

    def pt(p: Point) -> Point:
        return _point(complex(p.x, p.y) * unit)

    return replace(s, geometry=tuple(map(pt, s.geometry)), host=tuple(map(pt, s.host)),
                   edges=tuple(map(pt, s.edges)), around=(), center=None if s.center is None else pt(s.center),
                   form=tuple(min(MAX_MM, round(v * unit)) for v in s.form))


def _point(p: complex) -> Point:
    # ausserhalb des Zulässigen liegt sicher nichts Gelöschtes
    return Point(x=max(-MAX_MM, min(MAX_MM, round(p.real))), y=max(-MAX_MM, min(MAX_MM, round(p.imag))))


def _onto(level: Level, index: Index, element: Item, own: Level, fit: Fit) -> Sighting:
    """Das Element, wie es auf der bestehenden Etage läge."""
    points, host = _points(level, index, element)
    return _sight(own, index, element.type, tuple(_point(fit(complex(p.x, p.y))) for p in points),
                  host=tuple(_point(fit(complex(p.x, p.y))) for p in host), count=0)


def _placed(building: Building, level: Level, element: Item, old: Sighting, own: Level, run: Run,
            context: int = 0) -> tuple[Certainty, tuple[Reason, ...], int | None] | None:
    """Vergleich nach der Lage im ausgerichteten Grundriss. Höchstens `uncertain`: der Massstab ist nur erschlossen."""
    if not old.geometry:
        return None
    for new in run.onto(building, level, element, own, context):
        if not new.geometry:
            return None
        unit = run.frame(building, level, own, context).unit
        there = resized(old, unit)
        result = _compare(new, there, run, comparable=True, same_host=False, anchored=True, placed=True)
        if result is None:
            continue
        # was dort schon steht, wurde nur wiedererkannt; es sei denn, das Gelöschte lag näher
        nearest = gap(new, there)
        known = run.live_units(building, own, element.type, unit)
        run.spend(len(known))
        same = [x for x in known if same_element(new, x) and gap(new, x) <= nearest]
        if not same or covers_more(new, there, same):
            return "uncertain", (*result[1], "other_scale"), None
    return None


def gap(a: Sighting, b: Sighting) -> int:
    """Grösster Abstand der Enden, bei Flächen mit Strecken zur nächsten Kante; zwischen Flächen der der Mitten."""
    if a.edges and b.edges or not (a.geometry and b.geometry) or a.element_type not in CONFUSABLE:
        (ax, ay), (bx, by) = _middle(a), _middle(b)
        return max(abs(ax - bx), abs(ay - by)) // 2
    pairs = _edge_pairs(a, b) if a.edges or b.edges else [(a.geometry, b.geometry)]
    return min((max(abs(p.x - q.x) + abs(p.y - q.y) for p, q in zip(x, order))
                for x, y in pairs for order in (y, y[::-1])), default=MAX_MM)


@dataclass(frozen=True)
class Return:
    """Bestehendes Element, das nach einem Kalibrieren einem Löschvermerk entspricht."""

    level: Level
    element: Item
    match: Match
    sighting: Sighting


def _instant(timestamp: str) -> tuple[str, str]:
    """Vergleichbar trotz unterschiedlich vieler Nachkommastellen."""
    whole, _, fraction = timestamp.rstrip("Z").partition(".")
    return whole, fraction.ljust(9, "0")


def returned(building: Building, level_id: str, newly: frozenset[str],
             limit: int) -> tuple[list[Return], tuple[str, ...]]:
    """Automatisch erzeugte, nicht bestätigte Elemente der kalibrierten Etage, die Gelöschtem entsprechen;
    dazu die Vermerke, für die das Budget nicht reichte. `newly`: Vermerke, die erst durch dieses Kalibrieren
    einen Massstab haben; mit ihnen werden auch die anderen kalibrierten Etagen verglichen, soweit deren Elemente
    später entstanden als das gelöschte (sonst können sie nicht dessen Wiederkehr sein)."""
    made = {d.id: _instant(d.provenance.created_at) for d in building.deletions if d.id in newly}
    out: list[Return] = []
    skipped: set[str] = set()
    used = 0
    for level in sorted(building.levels, key=lambda x: (x.id != level_id, x.id)):
        only = None if level.id == level_id else newly
        if level.scale_status.value != "calibrated" or only == frozenset():
            continue
        if used > limit:
            skipped |= newly
            continue
        # nichts von dieser Etage gilt als vorher bestehend: alles kam zusammen
        bare = replace(level, **{name: () for name in COLLECTIONS.values()})
        run = Run(base=replace(building, levels=tuple(bare if x is level else x for x in building.levels)),
                  recheck=True, only=only, compared=used, limit=limit)
        try:
            for element in level.items():
                if element.existence.protected:
                    continue
                if only is not None:
                    at = _instant(element.existence.provenance.created_at)
                    older = frozenset(i for i in newly if i in made and made[i] < at)
                    if older != run.only:
                        run.only = older
                        run._locked.clear()
                    if not run.only:
                        continue
                match = match_deletion(building, level, element, run)
                if match is not None:
                    out.append(Return(level, element, match, observe(level, run.index(level), element)))
        except TooManyComparisons:
            skipped |= {d.id for d in building.deletions if d.level_id != level.id and (only is None or d.id in only)}
        used = run.compared
    return out, tuple(sorted(skipped))


def is_repeat(conflict: Conflict, deletion_id: str, element: Item | Level, new: Sighting) -> bool:
    """Derselbe Fund wie in einem früheren Lauf, unabhängig von dessen IDs."""
    old = conflict.sighting
    if (conflict.deletion_id != deletion_id or conflict.element_type != element.type or old is None
            or (old.level_id, old.scale_stamp, len(old.geometry))
            != (new.level_id, new.scale_stamp, len(new.geometry))):
        return False
    return old.size == new.size and any(
        all(_within((a,), (b,), SURROUNDINGS_MM) for a, b in zip(old.geometry, points))
        for points in (new.geometry, new.geometry[::-1]))


def learn(d: Deletion, new: Sighting) -> Deletion:
    """Abgelehnter Fund als weitere Sichtung. Voll: nichts wird verdrängt; der letzte Platz bleibt `freeze`."""
    trimmed = replace(new, around=new.around[:AROUND_STORED])
    if trimmed in d.sightings or len(d.sightings) >= MAX_SIGHTINGS - 1:
        return d
    return replace(d, sightings=(*d.sightings, trimmed))


def merge(a: Deletion, b: Deletion) -> Deletion:
    """Dieselbe Löschung aus zwei Ständen. Zu viele Sichtungen: die erste und die jüngsten bleiben."""
    seen = (*a.sightings, *(x for x in b.sightings if x not in a.sightings))
    return replace(a, sightings=seen if len(seen) <= MAX_SIGHTINGS else (seen[0], *seen[1 - MAX_SIGHTINGS:]))


def freeze(building: Building, deletions: Iterable[Deletion]) -> tuple[Deletion, ...]:
    """Hält die heutige Lage fest, bevor ihre Bezüge verschwinden."""
    levels = {x.id: x for x in building.levels}
    indexes: dict[str, Index] = {}
    out = []
    for d in deletions:
        level = levels.get(d.level_id)
        if level is not None and d.placement is not None:
            if level.id not in indexes:
                indexes[level.id] = Index(level)
            now = current(level, d, indexes[level.id])
            if now is not None and all(x.geometry != now.geometry or x.element_type != d.element_type
                                       for x in d.sightings):
                d = replace(d, sightings=(*d.sightings[:MAX_SIGHTINGS - 1], now))
        out.append(d)
    return tuple(out)
