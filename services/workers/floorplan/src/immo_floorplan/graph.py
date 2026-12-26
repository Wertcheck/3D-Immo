"""Aus Wandsegmenten einen ebenen Graphen bilden: Knoten, Wände zwischen Abzweigen, Öffnungen, Räume."""

from __future__ import annotations

from dataclasses import dataclass
from math import atan2, hypot

from .analysis import MAX_OPENINGS, MAX_RING, MAX_ROOM_POINTS, MAX_ROOMS, MAX_WALLS, PlanRejected
from .strips import Hole, Kind, Segment

XY = tuple[float, float]
Rings = tuple[tuple[int, ...], ...]

MAX_SEGMENTS = 400
#: Kleinere zusammenhängende Teile (Möbel, Legende) entfallen
MIN_PART = 0.2
#: Räume, deren Breite im Mittel unter so vielen Wanddicken liegt, sind Zwischenräume
MIN_ROOM_WIDTH = 2.0


@dataclass(frozen=True)
class GraphWall:
    start: int
    end: int
    thickness: float
    confidence: float
    exterior: bool | None = None


@dataclass(frozen=True)
class GraphOpening:
    wall: int
    kind: Kind
    offset: float
    width: float
    confidence: float


@dataclass(frozen=True)
class Graph:
    vertices: tuple[XY, ...] = ()
    walls: tuple[GraphWall, ...] = ()
    openings: tuple[GraphOpening, ...] = ()
    rooms: tuple[Rings, ...] = ()


class _Groups:
    def __init__(self, count: int) -> None:
        self.parent = list(range(count))

    def find(self, k: int) -> int:
        while self.parent[k] != k:
            self.parent[k] = self.parent[self.parent[k]]
            k = self.parent[k]
        return k

    def join(self, a: int, b: int) -> None:
        a, b = self.find(a), self.find(b)
        self.parent[max(a, b)] = min(a, b)


@dataclass(frozen=True)
class _Joint:
    one: int
    two: int
    at_one: float
    at_two: float
    point: XY
    slack_one: float
    slack_two: float
    """So weit darf der Schnittpunkt vom Wandende abliegen."""


def _joints(segments: list[Segment]) -> list[_Joint]:
    """Schnittpunkte der Achsen, soweit beide Wände bis dorthin reichen."""
    out = []
    for i, s in enumerate(segments):
        ux, uy = (s.q[0] - s.p[0]) / s.length, (s.q[1] - s.p[1]) / s.length
        for j in range(i + 1, len(segments)):
            t = segments[j]
            vx, vy = (t.q[0] - t.p[0]) / t.length, (t.q[1] - t.p[1]) / t.length
            sine = ux * vy - uy * vx
            if abs(sine) < 0.06:
                continue
            cosine = abs(ux * vx + uy * vy)
            dx, dy = t.p[0] - s.p[0], t.p[1] - s.p[1]
            a, b = (dx * vy - dy * vx) / sine, (dx * uy - dy * ux) / sine
            slack = [(0.75 * other + 0.5 * mine * cosine) / abs(sine) + 5
                     for mine, other in ((s.thickness, t.thickness), (t.thickness, s.thickness))]
            if -slack[0] <= a <= s.length + slack[0] and -slack[1] <= b <= t.length + slack[1]:
                out.append(_Joint(i, j, a, b, (s.p[0] + a * ux, s.p[1] + a * uy), *slack))
    return out


def _without_leaves(segments: list[Segment]) -> list[Segment]:
    """Entfernt Türblätter: Stücke, die am Rand einer Tür ansetzen, quer stehen und so lang sind wie die Tür breit,
    sowie einseitig hängende Stücke, die dünner als jede eingebundene Wand oder schräg oder nur umrandet und dabei kurz sind."""
    ties = [0] * len(segments)
    leaves = set()
    for joint in _joints(segments):
        ties[joint.one] += 1
        ties[joint.two] += 1
        for leaf, host, at in ((joint.one, joint.two, joint.at_two), (joint.two, joint.one, joint.at_one)):
            t = 1.5 * segments[host].thickness + segments[leaf].thickness
            if any(h.kind == "door" and min(abs(at - h.start), abs(at - h.end)) <= t
                   and abs(segments[leaf].length - (h.end - h.start)) <= t for h in segments[host].holes):
                leaves.add(leaf)
    thinnest = min((s.thickness for s, n in zip(segments, ties) if n > 1), default=0)
    kept = [s for k, s in enumerate(segments) if k not in leaves and (
        ties[k] > 1 or (s.thickness > 0.8 * thinnest
                        and ((s.filled and not s.oblique) or s.length > 8 * s.thickness)))]
    return kept if len(kept) == len(segments) else _without_leaves(kept)


def _connected(segments: list[Segment]) -> list[Segment]:
    """Grösster zusammenhängender Teil und alles, was nicht viel kleiner ist."""
    groups = _Groups(len(segments))
    for joint in _joints(segments):
        groups.join(joint.one, joint.two)
    size: dict[int, float] = {}
    for k, s in enumerate(segments):
        size[groups.find(k)] = size.get(groups.find(k), 0) + s.length
    limit = MIN_PART * max(size.values(), default=0)
    count = [groups.find(k) for k in range(len(segments))]
    return [s for k, s in enumerate(segments) if size[count[k]] >= limit and count.count(count[k]) > 1]


def build(segments: list[Segment]) -> Graph:
    if len(segments) > MAX_SEGMENTS:
        raise PlanRejected("Plan hat zu viele Wandstücke")
    segments = _connected(_without_leaves(segments))
    joints = _joints(segments)
    if not joints:
        return Graph()

    stops: list[list[tuple[float, int]]] = [[] for _ in segments]  # Abstand von p, Nummer des Punkts
    reach = [5.0] * len(segments)  # kürzere Überstände über den letzten Abzweig entfallen
    points: list[XY] = []
    for joint in joints:
        stops[joint.one].append((joint.at_one, len(points)))
        stops[joint.two].append((joint.at_two, len(points)))
        points.append(joint.point)
        reach[joint.one] = max(reach[joint.one], 2 * joint.slack_one)
        reach[joint.two] = max(reach[joint.two], 2 * joint.slack_two)
    for k, s in enumerate(segments):
        stops[k].sort()
        if not stops[k] or stops[k][0][0] > reach[k]:
            stops[k].insert(0, (0, len(points)))
            points.append(s.p)
        if s.length - stops[k][-1][0] > reach[k]:
            stops[k].append((s.length, len(points)))
            points.append(s.q)

    groups = _Groups(len(points))
    near = 0.6 * min(s.thickness for s in segments) + 2
    for a, p in enumerate(points):
        for b in range(a + 1, len(points)):
            if hypot(p[0] - points[b][0], p[1] - points[b][1]) <= near:
                groups.join(a, b)
    members: dict[int, list[XY]] = {}
    for k, p in enumerate(points):
        members.setdefault(groups.find(k), []).append(p)
    numbers = {root: n for n, root in enumerate(members)}
    vertices = [(sum(p[0] for p in ps) / len(ps), sum(p[1] for p in ps) / len(ps)) for ps in members.values()]

    walls: dict[tuple[int, int], GraphWall] = {}
    openings: list[tuple[tuple[int, int], Hole, float, float]] = []
    for s, row in zip(segments, stops):
        for (at, one), (_, two) in zip(row, row[1:]):
            a, b = numbers[groups.find(one)], numbers[groups.find(two)]
            if a == b or (min(a, b), max(a, b)) in {(min(w), max(w)) for w in walls}:
                continue
            length = hypot(vertices[a][0] - vertices[b][0], vertices[a][1] - vertices[b][1])
            walls[a, b] = GraphWall(a, b, s.thickness, s.confidence)
            for h in s.holes:
                start, end = max(0.0, h.start - at), min(length, h.end - at)
                if end - start > 0.6 * (h.end - h.start):
                    openings.append(((a, b), h, start, end - start))
    if len(walls) > MAX_WALLS or len(openings) > MAX_OPENINGS:
        raise PlanRejected("Plan hat zu viele Wände oder Öffnungen")
    order = {key: n for n, key in enumerate(walls)}
    edges = list(walls)
    rooms, outside = _rooms(vertices, edges, [w.thickness for w in walls.values()])
    sides: dict[frozenset[int], int] = {}
    for rings in rooms:
        for ring in rings:
            for k, v in enumerate(ring):
                pair = frozenset((ring[k - 1], v))
                sides[pair] = sides.get(pair, 0) + 1

    def exterior(key: tuple[int, int]) -> bool | None:
        count = sides.get(frozenset(key), 0)
        return False if count == 2 else True if count == 1 and frozenset(key) in outside else None

    return Graph(
        tuple(vertices),
        tuple(GraphWall(w.start, w.end, w.thickness, w.confidence, exterior(key)) for key, w in walls.items()),
        tuple(GraphOpening(order[key], h.kind, start, width, h.confidence) for key, h, start, width in openings),
        tuple(rooms))


def _area2(vertices: list[XY], ring: tuple[int, ...]) -> float:
    return sum(vertices[ring[k - 1]][0] * vertices[v][1] - vertices[v][0] * vertices[ring[k - 1]][1] for k, v in enumerate(ring))


def _faces(vertices: list[XY], edges: list[tuple[int, int]]) -> list[tuple[int, ...]]:
    """Umläufe aller Flächen; positive Fläche ist innen (Bildkoordinaten, einheitlicher Drehsinn)."""
    around: dict[int, list[int]] = {}
    for a, b in edges:
        around.setdefault(a, []).append(b)
        around.setdefault(b, []).append(a)
    following: dict[tuple[int, int], tuple[int, int]] = {}
    for v, neighbours in around.items():
        neighbours.sort(key=lambda n: atan2(vertices[n][1] - vertices[v][1], vertices[n][0] - vertices[v][0]))
        for k, n in enumerate(neighbours):
            following[n, v] = (v, neighbours[k - 1])
    out, seen = [], set()
    for first in following:
        if first in seen:
            continue
        ring, edge = [], first
        while edge not in seen:
            seen.add(edge)
            ring.append(edge[0])
            edge = following[edge]
        out.append(tuple(ring))
    return out


def _inside(p: XY, polygon: list[XY]) -> bool:
    inside = False
    for k, (x1, y1) in enumerate(polygon):
        x0, y0 = polygon[k - 1]
        if (y0 > p[1]) != (y1 > p[1]) and p[0] < x0 + (p[1] - y0) * (x1 - x0) / (y1 - y0):
            inside = not inside
    return inside


def _rooms(vertices: list[XY], edges: list[tuple[int, int]], thickness: list[float]) -> tuple[list[Rings], set[frozenset[int]]]:
    # Wände, die auf beiden Seiten dieselbe Fläche haben, begrenzen keinen Raum
    while True:
        faces = _faces(vertices, edges)
        double = set()
        for ring in faces:
            steps = {(ring[k - 1], v) for k, v in enumerate(ring)}
            double |= {frozenset(s) for s in steps if s[::-1] in steps}
        if not double:
            break
        edges = [e for e in edges if frozenset(e) not in double]
    outer = [f for f in faces if _area2(vertices, f) > 0]
    inner = [f for f in faces if _area2(vertices, f) < 0]
    outside = {frozenset((f[k - 1], v)) for f in inner for k, v in enumerate(f)}
    narrow = MIN_ROOM_WIDTH * min(thickness, default=0)
    rooms: list[Rings] = []
    for ring in sorted(outer, key=lambda f: abs(_area2(vertices, f))):
        polygon = [vertices[v] for v in ring]
        around = sum(hypot(p[0] - polygon[k - 1][0], p[1] - polygon[k - 1][1]) for k, p in enumerate(polygon))
        if len(set(ring)) < len(ring) or _area2(vertices, ring) < narrow * around / 2 or len(ring) > MAX_RING:
            continue
        # Umrisse frei stehender Teile, die in keinem kleineren Raum liegen, sind Löcher
        holes = [h for h in inner if not set(h) & set(ring) and len(set(h)) == len(h) and _inside(vertices[h[0]], polygon)
                 and not any(_inside(vertices[h[0]], [vertices[v] for v in r[0]]) for r in rooms)]
        rooms.append((ring, *holes[:15]))
    if len(rooms) > MAX_ROOMS or sum(len(r) for room in rooms for r in room) > MAX_ROOM_POINTS:
        raise PlanRejected("Plan hat zu viele Räume")
    return rooms, outside
