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
from .invariants import Index
from .model import (
    Building, Certainty, Conflict, Deletion, FixedElement, Item, Level, MaterialAssignment, Measurement, Node, NodeRef,
    Opening, OpeningEdgeRef, Placement, Point, Reason, Sighting, Slab, Space, Stair, Wall, WallSideRef, replace,
)
from .tolerances import (
    AROUND_COMPARED, AROUND_STORED, DELETION_MATCH_MM, MAX_COMPARISONS, MAX_MM, MAX_SIGHTINGS, MOVED_MM,
    SAME_POINT_MM, SHAPE_MM, SHAPE_PERCENT, SURROUNDINGS_MM, SURROUNDINGS_PERCENT, SURROUNDINGS_SHARE,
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


def observe(level: Level, index: Index, element: Item, *, extra: Iterable[Point] = (),
            count: int = AROUND_STORED) -> Sighting:
    """Sichtung eines Elements. `extra`: weitere bekannte Knotenlagen dieser Etage."""
    at = placement_of(element)
    match element:
        case Node():
            points: tuple[Point, ...] = (element.position.value,)
        case Slab() | Stair() | FixedElement():
            points = tuple(element.outline.value)
        case _:
            points = () if at is None else _placed_points(level, index, at)
    return _sight(level, index, element.type, points, extra=extra, count=count,
                  host=_wall_ends(index, element.host_wall) if isinstance(element, Opening) else (),
                  size=element.value.value if isinstance(element, Measurement) else None)


def _sight(level: Level, index: Index, kind: str, points: tuple[Point, ...], *, host: tuple[Point, ...] = (),
           extra: Iterable[Point] = (), count: int = AROUND_STORED, size: int | None = None) -> Sighting:
    geometry = _compact(kind, points)
    # ein Mass mit Wandbezug hat mehr als zwei Punkte und wird wie eine Fläche behandelt
    hull = () if kind == "node" or not geometry or (kind in SEGMENTS and len(points) == 2) else _hull(points)
    center, form = _shape(hull) if hull else (None, ())
    around: tuple[Point, ...] = ()
    if geometry:
        # eigene Knoten sind Form, nicht Umgebung; nur bei Öffnungen verorten sie das Element
        own = () if kind in ("opening", "slab", "stair", "fixed_element") else points
        around = _nearest((*(n.position.value for n in index.nodes.values()), *extra),
                          _center2(geometry) if center is None else (2 * center.x, 2 * center.y), count, own,
                          hull if kind in ("space", "slab") else ())
    return Sighting(
        element_type=kind, level_id=level.id, calibrated=level.scale_status.value == "calibrated",
        scale_stamp=level.scale_stamp, geometry=geometry, center=center, form=form,
        around=around, host=host if len(host) == 2 else (), size=size)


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
    Nahe am Quadrat ist diese Seite ungenau; deshalb wird sie dort eher zu kurz angesetzt."""
    far, width = _sides(s)
    if len(s.form) != 2:
        return (far, far)
    area2, square = 2 * far * width, far * far
    return ((isqrt(square + area2) + isqrt(max(0, square - area2 - 2 * far * SHAPE_MM))) // 2, far)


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
    vx, vy = b[1].x - b[0].x, b[1].y - b[0].y
    # höchstens 15 Grad: sin² <= 0,067
    return 1000 * (ux * vy - uy * vx) ** 2 <= 67 * (ux * ux + uy * uy) * (vx * vx + vy * vy)


def _within(a: tuple[Point, ...], b: tuple[Point, ...], limit: int) -> bool:
    ca, cb = _center2(a), _center2(b)
    return abs(ca[0] - cb[0]) <= 2 * limit and abs(ca[1] - cb[1]) <= 2 * limit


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


def _vectors(points: tuple[Point, ...], center2: g.XY) -> list[tuple[int, int, int]]:
    """Doppelte Abstandsvektoren samt Länge, weit entfernte zuerst."""
    out = []
    for p in points:
        x, y = 2 * p.x - center2[0], 2 * p.y - center2[1]
        if x or y:
            out.append((x, y, isqrt(x * x + y * y)))
    return sorted(out, key=lambda v: -v[2])


def _surroundings(a: tuple[Point, ...], a_at: g.XY, b: tuple[Point, ...], b_at: g.XY,
                  mode: Mode, run: Run, more_than: int = 0) -> int | None:
    """Zahl der Nachbarknoten in gleicher Anordnung um die Mitte, unabhängig von Ursprung und Drehung
    (`scale_free`: auch vom Massstab). 0: passt nicht; unter der Mindestzahl.
    None: zu wenige Knoten für eine Aussage."""
    da, db = _vectors(a, a_at), _vectors(b, b_at)
    size = min(len(da), len(db))
    if size < 3:
        return None
    # ohne Massstab ist eine Übereinstimmung leichter Zufall: dann drei Viertel
    share = -(-size * SURROUNDINGS_SHARE // 100) if mode == "metric" else (3 * size + 3) // 4
    need, best = max(3, share, more_than + 1), 0
    if need > size:
        return 0
    tol = 2 * SURROUNDINGS_MM
    if mode == "metric":
        # Vorauswahl nur über Längen; beide Listen sind absteigend sortiert
        possible = k = 0
        for v in da:
            while k < len(db) and db[k][2] > v[2] + tol:
                k += 1
            possible += k < len(db) and db[k][2] >= v[2] - tol
        if possible < need:
            return 0
    run.spend(len(da) * len(db))
    for ax, ay, al in da:
        for bx, by, bl in db:
            if mode == "metric" and abs(al - bl) > tol:
                continue
            # Drehung (und Streckung), die den Anker a auf den Anker b legt
            ux, uy = ax * bx + ay * by, ax * by - ay * bx
            norm = al * bl if mode == "metric" else al * al
            left, hits, used = len(da), 0, 0
            for x, y, length in da:
                if hits + left < need:
                    break
                left -= 1
                px, py = (x * ux - y * uy) // norm, (x * uy + y * ux) // norm
                near = tol if mode == "metric" else length * bl // al * SURROUNDINGS_PERCENT // 100
                for k, (qx, qy, _) in enumerate(db):
                    if not used >> k & 1 and abs(px - qx) <= near and abs(py - qy) <= near:
                        used |= 1 << k
                        hits += 1
                        break
            if hits >= need:
                best, need = hits, hits + 1
                if best == size:
                    return best
    return best


@dataclass(frozen=True)
class Match:
    deletion_id: str
    certainty: Certainty
    reasons: tuple[Reason, ...]


RANK: dict[Certainty, int] = {"certain": 3, "likely": 2, "uncertain": 1}


def _compare(new: Sighting, old: Sighting, run: Run, *, comparable: bool,
             same_host: bool, anchored: bool) -> tuple[Certainty, tuple[Reason, ...], int | None] | None:
    """`comparable`: beide Lagen in demselben Massstab. `anchored`: Wand oder Wirtswand hängt an Knoten,
    die schon vor dem Vorschlag bestanden. Dritter Wert: Zahl übereinstimmender Nachbarknoten
    (AROUND_COMPARED, wenn alle passen);
    None, wenn der Treffer nicht auf der Umgebung beruht."""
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
        if not {kind, old_kind} <= set(CONFUSABLE) or not comparable or not _similar_long(new, old):
            return None
        if _within(new.geometry, old.geometry, DELETION_MATCH_MM):
            return "uncertain", ("other_type", "same_place", "same_shape"), None
        hits = _surroundings(old.around, _middle(old), new.around, _middle(new), "metric", run)
        if hits:
            return "uncertain", ("other_type", "same_surroundings", "same_shape"), hits
        return None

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
    around = 0 if fixed else _surroundings(old.around, _middle(old), new.around, _middle(new),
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
                and _within(new.geometry, old.geometry, MOVED_MM) and (same_level or around is None)
                and (kind != "wall" or _parallel(new.geometry, old.geometry))):
            return "uncertain", ("moved", "same_shape"), None
        if kind == "opening" and not fixed and old.host and new.host and _surroundings(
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
    _by_deletion: dict[str, dict[str, Conflict]] = field(default_factory=dict)
    _index: dict[tuple[str, int], tuple[Level, Index]] = field(default_factory=dict)
    _live: dict[tuple[str, str], list[Sighting]] = field(default_factory=dict)
    _before: dict[str, set[str]] = field(default_factory=dict)
    _locked: dict[tuple[str, str, int], bool] = field(default_factory=dict)

    def spend(self, pairs: int) -> None:
        self.compared += pairs
        if self.compared > MAX_COMPARISONS:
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


def _current(level: Level | None, d: Deletion, index: Index | None) -> Sighting | None:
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
    marks = [d for d in building.deletions if d.element_type in group]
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
            # ohne die Etage ist unbekannt, ob ihr Massstab noch gilt
            stale = at is None or at.scale_stamp != old.scale_stamp
            comparable = (new.calibrated and old.calibrated and not stale) or (
                new.level_id == old.level_id and new.scale_stamp == old.scale_stamp)
            result = _compare(new, old, run, comparable=comparable, same_host=same_host,
                                  anchored=anchored)
            if result is None and new.calibrated and old.calibrated and (not comparable or old.recalibrated):
                # früherer Massstab: umgekehrt auch in Millimetern bzw. ohne Massstab prüfen
                result = _compare(new, old, run, comparable=not comparable, same_host=same_host,
                                  anchored=anchored)
            if result is not None and (
                    found is None or (RANK[result[0]], result[2] or 0) > (RANK[found[0]], found[2] or 0)):
                found = result
        if d.element_type == element.type and (found is None or found[0] == "uncertain"):
            corners = len(d.placement.nodes) if d.placement is not None else 0
            run.spend(COMPARE_COST + corners * corners // 50)  # der Durchmesser vergleicht alle Eckpunkte
            today = _current(own, d, None if own is None else run.index(own, context))
            if new.calibrated and today is not None and same_place(element.type, new.geometry, today.geometry):
                alike = _close(_sides(today)[0], _sides(new)[0])
                found = ("likely" if alike else "uncertain"), (
                    "same_place", "same_shape" if alike else "other_shape"), None
        if found is None:
            continue
        certainty, reasons, hits = found
        if "same_place" not in reasons and "other_type" not in reasons:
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
        exists = any(w.id == wall.id for w in level.walls)
        new = observe(level, run.index(level, context), wall, count=AROUND_COMPARED)
        run._locked[key] = not exists and (
            any(d.element_id == wall.id for d in building.deletions)
            or _match(building, level, wall, new, run, context) is not None)
    return run._locked[key]


def _is_live(building: Building, level: Level, new: Sighting, run: Run) -> bool:
    """An dieser Stelle steht schon ein gleiches Element: es ist dessen Wiedererkennung, nicht die des gelöschten."""
    kind = new.element_type
    known = run.live(building, level.id, kind)
    run.spend(len(known))
    return any(
        old.geometry and new.geometry and _within(new.geometry, old.geometry, SURROUNDINGS_MM)
        and same_place(kind, new.geometry, old.geometry)
        and _close(_sides(old)[0], _sides(new)[0])
        for old in known)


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


def freeze(building: Building, d: Deletion) -> Deletion:
    """Hält die heutige Lage fest, bevor ihre Bezüge verschwinden."""
    level = next((x for x in building.levels if x.id == d.level_id), None)
    if level is None:
        return d
    now = _current(level, d, Index(level))
    if now is None or any(x.geometry == now.geometry and x.element_type == d.element_type for x in d.sightings):
        return d
    return replace(d, sightings=(*d.sightings[:MAX_SIGHTINGS - 1], now))
