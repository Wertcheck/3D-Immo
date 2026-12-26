"""Wandkörper: Grundriss mit Eckanschluss, Öffnungen als Ausschnitte, geschlossenes Netz je Wand.

Näherungen: An gemeinsamen Knoten werden die Wände auf Gehrung geschnitten, sehr spitze Ecken aussen gekappt; bei
kleinem Knick und verschiedener Dicke oder Lage entsteht am Knoten ein Absatz. Sehr kurze
Wände zwischen dicken und Wände, die auf der Achse einer anderen enden (T-Stoss ohne eigene Teilung), überlappen den
Nachbarn. Öffnungen enden spätestens 1 mm vor dem Eckbereich; gekürzte und entfallene stehen in `Footprint.clipped`.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from math import atan2, hypot

from immo_model import Level, Opening, Wall
from immo_model.invariants import Index

from .common import MARGIN_MM, SPIKE, Line, XYf, crossing, faces, is_step, spike_tip, step

#: Kleinste doppelte Dreiecksfläche im Eckbereich in mm²
SLIVER = 2.0
#: So weit rückt der gemeinsame Punkt zur Wand, die einen Absatz schliesst
STEP_PULL_MM = 5.0


@dataclass(frozen=True)
class _Arm:
    """Wand vom Knoten aus gesehen: Richtung, Länge, Lage der Flächen quer dazu (links positiv)."""

    wall_id: str
    at_start: bool
    x: float
    y: float
    right: float
    left: float
    length: float

    def line(self, node: XYf, side: float) -> Line:
        return (node[0] - self.y * side, node[1] + self.x * side), (self.x, self.y)


@dataclass
class _End:
    """Wandende von rechts nach links gesehen, vom Knoten zur Wand; Punkte in Weltkoordinaten."""

    right: list[XYf]
    left: list[XYf]
    center: XYf = (0.0, 0.0)


@dataclass(frozen=True)
class Cut:
    opening: Opening
    start: float
    end: float


@dataclass(frozen=True)
class Footprint:
    """Grundriss in Wandkoordinaten: s entlang der Achse, t quer (links positiv). Enden als Punktfolgen:
    `start` läuft von der linken zur rechten Seite, `end` von der rechten zur linken, je über die Mitte."""

    wall: Wall
    origin: XYf
    ux: float
    uy: float
    low: float
    high: float
    start: tuple[tuple[XYf, ...], XYf, tuple[XYf, ...]]
    end: tuple[tuple[XYf, ...], XYf, tuple[XYf, ...]]
    cuts: tuple[Cut, ...]
    clipped: tuple[Opening, ...] = ()
    """Öffnungen, die im Modell in den Eckbereich reichen und deshalb kürzer oder gar nicht ausgeschnitten sind."""

    def world(self, p: XYf) -> XYf:
        """Auf Mikrometer gerundet, damit gemeinsame Punkte benachbarter Wände gleich sind."""
        s, t = p
        return (round(self.origin[0] + s * self.ux - t * self.uy, 3) + 0.0,
                round(self.origin[1] + s * self.uy + t * self.ux, 3) + 0.0)

    def outline(self) -> list[XYf]:
        return [self.world(p) for left, middle, right in (self.start, self.end) for p in (*left, middle, *right)]


def _gap(node: XYf, a: _Arm, b: _Arm, stepped: bool) -> tuple[list[XYf], list[XYf]]:
    """Anschluss der linken Seite von a an die rechte Seite des nächsten Arms b, je von der Wand zum Knoten."""
    one, two = a.line(node, a.left), b.line(node, b.right)
    if stepped:
        p, q = step(node, one, two)
        return [p], [q]
    if is_step(node, one, two):
        p, q = step(node, one, two)
        if p == q:
            return [p], [p]
        # die weiter aussen liegende Wand schliesst den Absatz
        further = abs(a.left) > abs(b.right)
        return ([p, q], [q]) if further else ([p], [q, p])
    found = crossing(node, one, two)
    if found is None:  # übereinander: jede Wand für sich
        return [one[0]], [two[0]]
    p, along_a, along_b = found
    if along_a > a.length / 2 or along_b > b.length / 2:
        return [one[0]], [two[0]]
    reach = max(a.left - a.right, b.left - b.right)
    if min(along_a, along_b) < -SPIKE * reach:
        tip = spike_tip(node, one, two, reach)
        return [one[0], tip], [two[0], tip]
    return [p], [p]


def _ends(level: Level, index: Index) -> dict[tuple[str, bool], _End]:
    arms: dict[str, list[_Arm]] = {}
    for wall in level.walls:
        (ax, ay), (bx, by) = index.axis(wall)
        length = hypot(bx - ax, by - ay)
        x, y = (bx - ax) / length, (by - ay) / length
        right, left = faces(wall)
        arms.setdefault(wall.start_node, []).append(_Arm(wall.id, True, x, y, right, left, length))
        arms.setdefault(wall.end_node, []).append(_Arm(wall.id, False, -x, -y, -left, -right, length))
    out: dict[tuple[str, bool], _End] = {}
    for node_id, around in arms.items():
        x, y = index.nodes[node_id].position.value.xy
        around.sort(key=lambda a: (atan2(a.y, a.x), a.wall_id))
        if len(around) == 1:
            a = around[0]
            ends = [_End([(x - a.y * a.right, y + a.x * a.right)], [(x - a.y * a.left, y + a.x * a.left)])]
        else:
            ends = [_End([], []) for _ in around]
            # zu zweit entscheidet eine Seite für beide, damit der Schnitt gerade bleibt
            stepped = len(around) == 2 and any(
                is_step((x, y), a.line((x, y), a.left), b.line((x, y), b.right)) for a, b in (around, around[::-1]))
            for k, a in enumerate(around):
                follower = (k + 1) % len(around)
                ends[k].left, ends[follower].right = _gap((x, y), a, around[follower], stepped)
        shared = {p for e in ends for p in (e.right[-1], e.left[-1])}
        # Wer einen Absatz schliesst, braucht den gemeinsamen Punkt auf seiner Seite davon
        pulls = [a for a, e in zip(around, ends) if len(e.left) + len(e.right) > 2]
        dx, dy = STEP_PULL_MM * sum(a.x for a in pulls), STEP_PULL_MM * sum(a.y for a in pulls)
        for a, end in zip(around, ends):
            # zu zweit liegen alle Enden auf einer Linie; sonst teilen alle Wände einen Punkt
            tips = [end.right[-1], end.left[-1]] if len(around) < 3 else sorted(shared)
            end.center = (sum(p[0] for p in tips) / len(tips) + dx, sum(p[1] for p in tips) / len(tips) + dy)
            out[(a.wall_id, a.at_start)] = end
    return out


def _fans(center: XYf, ring: list[XYf]) -> bool:
    """Alle Dreiecke vom Mittelpunkt aus sind positiv."""
    return all((p[0] - center[0]) * (q[1] - center[1]) - (p[1] - center[1]) * (q[0] - center[0]) > SLIVER
               for p, q in zip(ring, ring[1:]))


def footprints(level: Level) -> list[Footprint]:
    index = Index(level)
    ends = _ends(level, index)
    hosted: dict[str, list[Opening]] = {}
    for o in level.openings:
        hosted.setdefault(o.host_wall, []).append(o)
    out = []
    for wall in level.walls:
        (ax, ay), (bx, by) = index.axis(wall)
        length = hypot(bx - ax, by - ay)
        ux, uy = (bx - ax) / length, (by - ay) / length
        right, left = faces(wall)

        def local(p: XYf) -> XYf:
            return (p[0] - ax) * ux + (p[1] - ay) * uy, (p[1] - ay) * ux - (p[0] - ax) * uy

        def chain(points: list[XYf]) -> tuple[XYf, ...]:
            return tuple(local(p) for p in points)

        one, two = ends[(wall.id, True)], ends[(wall.id, False)]
        # am Ende ist die Blickrichtung umgekehrt: links vom Knoten aus ist rechts in Wandrichtung
        start = chain(one.left), local(one.center), chain(one.right[::-1])
        end = chain(two.left), local(two.center), chain(two.right[::-1])
        low = max(p[0] for p in (*start[0], start[1], *start[2]))
        high = min(p[0] for p in (*end[0], end[1], *end[2]))
        middle = (low + high) / 2
        if (high - low < 4 * MARGIN_MM
                or not _fans(start[1], [*start[2], (middle, right), (middle, left), *start[0]])
                or not _fans(end[1], [*end[2], (middle, left), (middle, right), *end[0]])):
            low, high = 0.0, length
            start = ((0.0, left),), (0.0, (left + right) / 2), ((0.0, right),)
            end = ((length, right),), (length, (left + right) / 2), ((length, left),)
        cuts, clipped = [], []
        for o in sorted(hosted.get(wall.id, ()), key=lambda o: o.offset.value):
            a = max(float(o.offset.value), low + MARGIN_MM)
            b = min(float(o.offset.value + o.width.value), high - MARGIN_MM)
            if b - a >= MARGIN_MM:
                cuts.append(Cut(o, a, b))
            if b - a < o.width.value - 2 * MARGIN_MM:
                clipped.append(o)
        out.append(Footprint(wall, (ax, ay), ux, uy, right, left, start, end, tuple(cuts), tuple(clipped)))
    return out


Spans = list[tuple[int, int]]
Vertex = tuple[XYf, float]
#: Öffnung (sonst None), Flächenname, Ecken als (s, t) und Höhe
Face = tuple[Opening | None, str, tuple[Vertex, Vertex, Vertex]]


def _upright(p: XYf, zp: list[int], q: XYf, zq: list[int]) -> Iterator[tuple[Vertex, Vertex, Vertex]]:
    """Senkrechte Fläche über p -> q (aussen rechts davon); beide Kanten haben eigene Zwischenhöhen."""
    i = j = 0
    while i + 1 < len(zp) or j + 1 < len(zq):
        if j + 1 < len(zq) and (i + 1 == len(zp) or zq[j + 1] <= zp[i + 1]):
            yield (p, zp[i]), (q, zq[j]), (q, zq[j + 1])
            j += 1
        else:
            yield (p, zp[i]), (q, zq[j]), (p, zp[i + 1])
            i += 1


def wall_faces(f: Footprint) -> Iterator[Face]:
    """Geschlossene Oberfläche in Wandkoordinaten. Die Wand zerfällt an den Öffnungskanten in Streifen."""
    height = f.wall.height.value
    full: Spans = [(0, height)]
    at: list[float] = []
    strips: list[tuple[Opening | None, Spans]] = [(None, full)]
    for cut in f.cuts:
        if not at or cut.start - at[-1] > 1e-6:
            if at:
                strips.append((None, full))
            at.append(cut.start)
        sill = cut.opening.sill_height.value
        top = min(sill + cut.opening.height.value, height)
        strips.append((cut.opening, [(a, b) for a, b in ((0, sill), (top, height)) if a < b]))
        at.append(cut.end)
    if not at:
        at.append((max(p[0] for p in (*f.start[0], f.start[1], *f.start[2]))
                   + min(p[0] for p in (*f.end[0], f.end[1], *f.end[2]))) / 2)
    strips.append((None, full))
    # Höhen je Schnitt: alle Kanten beider Nachbarstreifen, damit die Netze Punkt auf Punkt passen
    levels = [sorted({z for _, spans in strips[k:k + 2] for span in spans for z in span}) for k in range(len(at))]

    def edge_levels(k: int, span: tuple[int, int]) -> list[int]:
        return [z for z in levels[k] if span[0] <= z <= span[1]]

    last = len(strips) - 1
    for k, (opening, spans) in enumerate(strips):
        # Umriss gegen den Uhrzeigersinn ab `ring[0]`; `owner[i]` benennt die Seite ring[i] -> ring[i + 1]
        if k == 0:
            left, center, right = f.start
            ring = [center, *right, (at[0], f.low), (at[0], f.high), *left]
            owner = ["wall_edge", *["wall_right"] * len(right), "", *["wall_left"] * len(left), "wall_edge"]
            cut_at = {len(right) + 1: 0, len(right) + 2: 0}
        elif k == last:
            right, center, left = f.end
            ring = [center, *left, (at[-1], f.high), (at[-1], f.low), *right]
            owner = ["wall_edge", *["wall_left"] * len(left), "", *["wall_right"] * len(right), "wall_edge"]
            cut_at = {len(left) + 1: k - 1, len(left) + 2: k - 1}
        else:
            ring = [(at[k - 1], f.low), (at[k], f.low), (at[k], f.high), (at[k - 1], f.high)]
            owner = ["wall_right", "", "wall_left", ""]
            cut_at = {0: k - 1, 1: k, 2: k, 3: k - 1}
        for span in spans:
            for i, name in enumerate(owner):
                if not name:
                    continue
                j = (i + 1) % len(ring)
                zi = edge_levels(cut_at[i], span) if i in cut_at else list(span)
                zj = edge_levels(cut_at[j], span) if j in cut_at else list(span)
                for tri in _upright(ring[i], zi, ring[j], zj):
                    yield None, name, tri
            for i in range(1, len(ring) - 1):
                a, b, c = ring[0], ring[i], ring[i + 1]
                for z, tri in ((span[0], ((a, span[0]), (c, span[0]), (b, span[0]))),
                               (span[1], ((a, span[1]), (b, span[1]), (c, span[1])))):
                    outer = z in (0, height)
                    yield (None, "wall_edge", tri) if outer else (opening, "opening", tri)
    for k, s in enumerate(at):
        before, after = strips[k], strips[k + 1]
        for low, high in zip(levels[k], levels[k][1:]):
            solid = [any(a <= low and high <= b for a, b in spans) for _, spans in (before, after)]
            if solid[0] == solid[1]:
                continue
            p, q = ((s, f.low), (s, f.high)) if solid[0] else ((s, f.high), (s, f.low))
            for tri in _upright(p, [low, high], q, [low, high]):
                yield after[0] if solid[0] else before[0], "opening", tri
