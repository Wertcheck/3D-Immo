"""Synthetische Grundrisse mit bekannter Wahrheit. Alles selbst erzeugt, keine fremden Pläne.

Welt in mm, y nach oben. Eine Zeichnung ist eine Liste von Befehlen; daraus entsteht PNG/JPEG oder ein Vektor-PDF.
"""

from __future__ import annotations

import random
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from io import BytesIO
from math import atan2, ceil, cos, degrees, floor, hypot, pi, radians, sin

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

P = tuple[float, float]


@dataclass(frozen=True)
class Style:
    walls: str = "voll"  # voll, grau, hohl, schraffur, kreuz, einlinie
    line_mm: float = 18
    furniture: bool = False
    dimensions: bool = False
    oblique: bool = False
    door: str = "bogen"  # bogen, blatt, offen45, ohne
    window: str = "drei"  # drei, vier, mitte
    noise: float = 0
    jpeg: int = 0
    rotation: float = 0
    long_side: tuple[int, int] = (1300, 2300)


DEV_STYLES: dict[str, Style] = {
    "voll": Style(),
    "grau": Style(walls="grau", window="vier"),
    "hohl": Style(walls="hohl"),
    "schraffur": Style(walls="schraffur"),
    "duenn": Style(walls="hohl", line_mm=6, window="mitte"),
    "moebliert": Style(furniture=True),
    "hohl_moebliert": Style(walls="hohl", furniture=True, window="vier"),
    "bemasst": Style(dimensions=True, furniture=True),
    "schraeg": Style(oblique=True),
    "rauschen": Style(noise=1),
    "jpeg": Style(jpeg=30, furniture=True),
    "gedreht": Style(rotation=3),
    "einlinie": Style(walls="einlinie"),
}
#: Zusätzlich nur im Testsatz; bei der Entwicklung nicht angesehen.
TEST_ONLY_STYLES: dict[str, Style] = {
    "x_kreuzschraffur": Style(walls="kreuz"),
    "x_tuer_offen45": Style(door="offen45"),
    "x_tuer_ohne_symbol": Style(door="ohne"),
    "x_kombiniert": Style(walls="hohl", furniture=True, dimensions=True, rotation=2, jpeg=40, window="vier"),
    "x_schraeg_hohl": Style(walls="hohl", oblique=True, furniture=True),
    "x_klein": Style(long_side=(650, 800), furniture=True),
}
RASTER_ONLY = {"rauschen", "jpeg", "gedreht", "x_kombiniert", "x_klein"}


@dataclass(frozen=True)
class TrueWall:
    a: P
    b: P
    thickness: float
    exterior: bool


@dataclass(frozen=True)
class TrueOpening:
    wall: int
    kind: str
    offset: float
    width: float
    center: P


@dataclass
class Plan:
    walls: list[TrueWall]
    openings: list[TrueOpening]
    rooms: list[list[P]]
    commands: list[tuple[object, ...]] = field(default_factory=list)


def _lerp(a: P, b: P, t: float) -> P:
    return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t


def _dist(a: P, b: P) -> float:
    return hypot(b[0] - a[0], b[1] - a[1])


def _rooms(rng: random.Random, oblique: bool) -> list[list[P]]:
    width, height = rng.randrange(7000, 13001, 50), rng.randrange(6000, 10001, 50)
    cuts: dict[str, list[int]] = {"x": [0, width], "y": [0, height]}

    def cut(axis: str, low: int, high: int) -> int:
        at = rng.randrange(low + 1800, high - 1800 + 1, 50)
        near = [c for c in cuts[axis] if abs(c - at) < 450 and low + 1500 <= c <= high - 1500]
        at = min(near, key=lambda c: abs(c - at)) if near else at
        cuts[axis].append(at)
        return at

    def split(x0: int, y0: int, x1: int, y1: int) -> list[tuple[int, int, int, int]]:
        w, h = x1 - x0, y1 - y0
        if w * h < rng.uniform(9e6, 24e6) or max(w, h) < 3700:
            return [(x0, y0, x1, y1)]
        if w >= h:
            c = cut("x", x0, x1)
            return split(x0, y0, c, y1) + split(c, y0, x1, y1)
        c = cut("y", y0, y1)
        return split(x0, y0, x1, c) + split(x0, c, x1, y1)

    cells = split(0, 0, width, height)
    if len(cells) > 4 and rng.random() < 0.5:  # L-Form
        corners = [c for c in cells if (c[0] == 0 or c[2] == width) and (c[1] == 0 or c[3] == height)
                   and c[2] - c[0] < width and c[3] - c[1] < height]
        if corners:
            cells.remove(rng.choice(corners))
    rooms: list[list[P]] = [[(x0, y0), (x1, y0), (x1, y1), (x0, y1)] for x0, y0, x1, y1 in cells]
    if oblique:
        # Raumecke am Gebäudeeck abschneiden
        for corner in rng.sample([(0, 0), (width, 0), (width, height), (0, height)], 4):
            hit = next((r for r in rooms if corner in r), None)
            if hit is not None:
                k = hit.index(corner)
                before, after = hit[k - 1], hit[(k + 1) % 4]
                a, b = rng.uniform(1100, 0.45 * _dist(before, corner) + 600), rng.uniform(1100, 0.45 * _dist(after, corner) + 600)
                hit[k:k + 1] = [_lerp(corner, before, a / _dist(before, corner)), _lerp(corner, after, b / _dist(after, corner))]
                break
        # einen Raum durch eine schräge Innenwand teilen
        big = max((r for r in rooms if len(r) == 4), key=lambda r: _dist(r[0], r[1]) * _dist(r[1], r[2]))
        s, t = rng.uniform(0.25, 0.4), rng.uniform(0.55, 0.75)
        p, q = _lerp(big[0], big[1], s), _lerp(big[3], big[2], t)
        rooms.remove(big)
        rooms += [[big[0], p, q, big[3]], [p, big[1], big[2], q]]
    return rooms


def _on(p: P, a: P, b: P) -> bool:
    length = _dist(a, b)
    along = ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / length
    off = abs((p[0] - a[0]) * (b[1] - a[1]) - (p[1] - a[1]) * (b[0] - a[0])) / length
    return off < 1 and 1 < along < length - 1


def _walls(rooms: list[list[P]], outer: float, inner: float) -> tuple[list[TrueWall], list[list[int]]]:
    """Wände zwischen benachbarten Knoten und je Wand die angrenzenden Räume."""
    points = {(round(x, 3), round(y, 3)) for r in rooms for x, y in r}
    sides: dict[tuple[P, P], list[int]] = {}
    for number, room in enumerate(rooms):
        for k, end in enumerate(room):
            a, b = room[k - 1], end
            chain = sorted([p for p in points if _on(p, a, b)] + [(round(a[0], 3), round(a[1], 3)), (round(b[0], 3), round(b[1], 3))],
                           key=lambda p: _dist(p, a))
            for p, q in zip(chain, chain[1:]):
                sides.setdefault((min(p, q), max(p, q)), []).append(number)
    merged = True
    while merged:  # gerade Durchgangspunkte ohne Abzweig entfernen
        merged = False
        for p in points:
            ends = [e for e in sides if p in e]
            if len(ends) == 2 and sorted(sides[ends[0]]) == sorted(sides[ends[1]]):
                a, b = (next(x for x in e if x != p) for e in ends)
                if _on(p, a, b):
                    rooms_here = sides.pop(ends[0])
                    del sides[ends[1]]
                    sides[(min(a, b), max(a, b))] = rooms_here
                    merged = True
                    break
    keys = sorted(sides)
    return [TrueWall(a, b, outer if len(sides[a, b]) == 1 else inner, len(sides[a, b]) == 1) for a, b in keys], [sides[k] for k in keys]


def _openings(rng: random.Random, walls: list[TrueWall], sides: list[list[int]], rooms: int) -> list[TrueOpening]:
    out: list[TrueOpening] = []
    used: dict[int, list[tuple[float, float]]] = {}

    def put(k: int, kind: str, width: float) -> bool:
        wall = walls[k]
        length = _dist(wall.a, wall.b)
        margin = max((w.thickness for w in walls if wall.a in (w.a, w.b) or wall.b in (w.a, w.b)), default=0) / 2 + rng.choice([60, 150, 300])
        room = length - 2 * margin - width
        if room < 0:
            return False
        offset = margin + (rng.uniform(0, room) if rng.random() < 0.7 else 0)
        if any(offset < end + 200 and start < offset + width + 200 for start, end in used.get(k, [])):
            return False
        used.setdefault(k, []).append((offset, offset + width))
        out.append(TrueOpening(k, kind, offset, width, _lerp(wall.a, wall.b, (offset + width / 2) / length)))
        return True

    reached = {0}
    order = list(range(len(walls)))
    for _ in range(rooms):
        rng.shuffle(order)
        for k in order:
            if len(sides[k]) == 2 and (sides[k][0] in reached) != (sides[k][1] in reached):
                kind = "passage" if rng.random() < 0.12 else "door"
                if put(k, kind, rng.choice([1000, 1200, 1500]) if kind == "passage" else rng.choice([760, 885, 1010])):
                    reached.update(sides[k])
                    break
    outer = [k for k in range(len(walls)) if walls[k].exterior]
    rng.shuffle(outer)
    any(put(k, "door", 1010) for k in outer)
    for k in outer:
        for _ in range(1 + (_dist(walls[k].a, walls[k].b) > 5000)):
            if rng.random() < 0.8:
                put(k, "window", rng.choice([600, 900, 1200, 1500, 2000]))
    return out


def make_plan(seed: int, style: Style) -> Plan:
    rng = random.Random(seed)
    rooms = _rooms(rng, style.oblique)
    outer, inner = rng.choice([240, 300, 365, 400]), rng.choice([100, 115, 150, 175])
    walls, sides = _walls(rooms, outer, inner)
    plan = Plan(walls, _openings(rng, walls, sides, len(rooms)), rooms)
    _draw(plan, style, rng)
    return plan


def _frame(wall: TrueWall) -> Callable[[float, float], P]:
    length = _dist(wall.a, wall.b)
    ux, uy = (wall.b[0] - wall.a[0]) / length, (wall.b[1] - wall.a[1]) / length
    return lambda s, n: (wall.a[0] + ux * s - uy * n, wall.a[1] + uy * s + ux * n)


def _hatch(poly: list[P], slope: int, step: float) -> list[tuple[P, P]]:
    """45-Grad-Linien, auf ein konvexes Vieleck beschnitten."""
    values = [y - slope * x for x, y in poly]
    out = []
    for number in range(ceil(min(values) / step), floor(max(values) / step) + 1):
        c, hits = number * step, []
        for k, v in enumerate(values):
            u = values[k - 1]
            if (u - c) * (v - c) < 0:
                hits.append(_lerp(poly[k - 1], poly[k], (c - u) / (v - u)))
        if len(hits) == 2:
            out.append((hits[0], hits[1]))
    return out


def _draw(plan: Plan, style: Style, rng: random.Random) -> None:
    out = plan.commands
    line = style.line_mm

    def stroke(a: P, b: P, width: float = 0, gray: int = 0) -> None:
        out.append(("line", a, b, width or line, gray))

    def shape(points: list[P], fill: int | None = None, width: float = 0) -> None:
        out.append(("poly", points, fill, width))

    if style.furniture:
        for room in plan.rooms:
            _furnish(room, rng, stroke, shape, out, line)
    pieces: list[list[P]] = []
    degree: dict[P, int] = {}
    for w in plan.walls:
        for p in (w.a, w.b):
            degree[p] = degree.get(p, 0) + 1
    for k, wall in enumerate(plan.walls):
        at, half, length = _frame(wall), wall.thickness / 2, _dist(wall.a, wall.b)
        reach = [max((x.thickness / 2 for x in plan.walls if x is not wall and p in (x.a, x.b)), default=0) for p in (wall.a, wall.b)]
        # an schrägen Stössen nur bis zur Achse, die Lücke schliesst dort die Scheibe unten
        square = [all(abs(((x.b[0] - x.a[0]) * (wall.b[0] - wall.a[0]) + (x.b[1] - x.a[1]) * (wall.b[1] - wall.a[1]))) < 1
                      or abs((x.b[0] - x.a[0]) * (wall.b[1] - wall.a[1]) - (x.b[1] - x.a[1]) * (wall.b[0] - wall.a[0])) < 1
                      for x in plan.walls if p in (x.a, x.b)) for p in (wall.a, wall.b)]
        cursor = -reach[0] if square[0] and degree[wall.a] == 2 else 0.0
        stop = length + (reach[1] if square[1] and degree[wall.b] == 2 else 0)
        for o in sorted((o for o in plan.openings if o.wall == k), key=lambda o: o.offset):
            pieces.append([at(cursor, -half), at(o.offset, -half), at(o.offset, half), at(cursor, half)])
            cursor = o.offset + o.width
        pieces.append([at(cursor, -half), at(stop, -half), at(stop, half), at(cursor, half)])
        for p, ok in zip((wall.a, wall.b), square):
            if not ok:
                r = half * 1.0
                pieces.append([(p[0] + r * cos(a * pi / 8), p[1] + r * sin(a * pi / 8)) for a in range(16)])
    if style.walls == "einlinie":
        for wall in plan.walls:
            at, cursor = _frame(wall), 0.0
            for o in sorted((o for o in plan.openings if plan.walls[o.wall] is wall), key=lambda o: o.offset):
                stroke(at(cursor, 0), at(o.offset, 0), 2 * line)
                cursor = o.offset + o.width
            stroke(at(cursor, 0), wall.b, 2 * line)
    elif style.walls == "voll":
        for piece in pieces:
            shape(piece, 0)
    else:
        for piece in pieces:
            shape(piece, None, 2 * line)
        for piece in pieces:
            shape(piece, 170 if style.walls == "grau" else 255)
        if style.walls in ("schraffur", "kreuz"):
            for piece in pieces:
                for slope in (1, -1) if style.walls == "kreuz" else (1,):
                    for a, b in _hatch(piece, slope, 130):
                        stroke(a, b, 8)
    for o in plan.openings:
        wall = plan.walls[o.wall]
        at, half = _frame(wall), 0.0 if style.walls == "einlinie" else wall.thickness / 2
        s0, s1 = o.offset, o.offset + o.width
        if o.kind == "window":
            rows = {"drei": (-half, 0.0, half), "vier": (-half, -half * 0.25, half * 0.25, half), "mitte": (0.0,)}[style.window]
            for n in rows:
                stroke(at(s0, n), at(s1, n))
        elif o.kind == "door" and style.door != "ohne":
            start, up = rng.random() < 0.5, rng.choice([1, -1])
            hinge = at(s0 if start else s1, up * half)
            closed = at(s1 if start else s0, up * half)
            base = degrees(atan2(closed[1] - hinge[1], closed[0] - hinge[0]))
            turn = up * (1 if start else -1)
            opened = 45 if style.door == "offen45" else 90
            end = (hinge[0] + o.width * cos(radians(base + turn * opened)), hinge[1] + o.width * sin(radians(base + turn * opened)))
            stroke(hinge, end, 2 * line)
            if style.door != "blatt":
                low, high = sorted((base, base + turn * opened))
                out.append(("arc", hinge, o.width, low, high, line))
    xs, ys = [p[0] for r in plan.rooms for p in r], [p[1] for r in plan.rooms for p in r]
    for number, room in enumerate(plan.rooms):
        cx, cy = sum(p[0] for p in room) / len(room), sum(p[1] for p in room) / len(room)
        out.append(("text", (cx - 500, cy), 190, rng.choice(["Wohnen", "Bad", "Schlafen", "Flur", "Kind", "Abst."])))
        out.append(("text", (cx - 500, cy - 260), 150, f"{rng.uniform(4, 30):.2f} m2"))
    if style.dimensions:
        for low, high, base, flat in ((min(xs), max(xs), min(ys) - 900, True), (min(ys), max(ys), min(xs) - 900, False)):
            marks = sorted({low, high, *(rng.uniform(low, high) for _ in range(3))})
            def at2(s: float, n: float, base: float = base, flat: bool = flat) -> P:
                return (s, base + n) if flat else (base + n, s)

            stroke(at2(low - 200, 0), at2(high + 200, 0))
            for m in marks:
                stroke(at2(m, -120), at2(m, 120))
                stroke(at2(m - 70, -70), at2(m + 70, 70), 2 * line)
            for m, n in zip(marks, marks[1:]):
                out.append(("text", at2((m + n) / 2 - 150, 60), 140, f"{(n - m) / 1000:.2f}"))
        for room in rng.sample(plan.rooms, len(plan.rooms) // 2):  # Masskette quer durch den Raum
            x0, x1 = min(p[0] for p in room), max(p[0] for p in room)
            y = sum(p[1] for p in room) / len(room) + rng.uniform(300, 600)
            stroke((x0 + 250, y), (x1 - 250, y))
            out.append(("text", ((x0 + x1) / 2, y + 30), 120, f"{(x1 - x0) / 1000:.2f}"))
        frame = [(min(xs) - 1700, min(ys) - 1700), (max(xs) + 900, min(ys) - 1700), (max(xs) + 900, max(ys) + 900), (min(xs) - 1700, max(ys) + 900)]
        shape(frame, None, 2 * line)
        out.append(("text", (min(xs), min(ys) - 1500), 220, "Grundriss EG  M 1:100"))


def _furnish(room: list[P], rng: random.Random, stroke: Callable[..., None], shape: Callable[..., None],
             out: list[tuple[object, ...]], line: float) -> None:
    x0, x1 = sorted(p[0] for p in room)[1:3] if len(room) == 4 else (min(p[0] for p in room), max(p[0] for p in room))
    y0, y1 = min(p[1] for p in room), max(p[1] for p in room)
    x0, y0, x1, y1 = x0 + 250, y0 + 250, x1 - 250, y1 - 250

    def box(x: float, y: float, w: float, h: float) -> None:
        shape([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], None, line)

    for _ in range(rng.randint(1, 3)):
        kind = rng.choice(["bett", "tisch", "schrank", "kueche", "wanne", "regal"])
        w, h = {"bett": (1400, 2000), "tisch": (1400, 800), "schrank": (1800, 600), "kueche": (2000, 600), "wanne": (1700, 750), "regal": (900, 300)}[kind]
        if rng.random() < 0.5:
            w, h = h, w
        if x1 - x0 < w + 100 or y1 - y0 < h + 100:
            continue
        x, y = rng.uniform(x0, x1 - w), rng.uniform(y0, y1 - h)
        if kind in ("schrank", "kueche", "regal"):
            x, y = rng.choice([(x0, y), (x1 - w, y)]) if w < h else rng.choice([(x, y0), (x, y1 - h)])
        box(x, y, w, h)
        if kind == "bett":
            box(x + 100, y + 100, w - 200, 350)
        elif kind == "tisch":
            for dx in (0.25, 0.75):
                out.append(("arc", (x + w * dx, y - 200), 180, 0, 360, line))
        elif kind == "schrank":
            stroke((x, y), (x + w, y + h))
        elif kind == "kueche":
            out.append(("arc", (x + w / 2, y + h / 2), 150, 0, 360, line))
            stroke((x + w * 0.3, y), (x + w * 0.3, y + h))
        elif kind == "wanne":
            out.append(("arc", (x + w / 2, y + h / 2), 300, 0, 360, line))


@dataclass(frozen=True)
class Sample:
    plan: Plan
    data: bytes
    kind: str  # pdf, png, jpeg
    #: Welt -> Bild (Pixel bzw. Punkt, y nach unten): x' = a x + b y + c, y' = d x + e y + f
    matrix: tuple[float, float, float, float, float, float]

    def to_plan(self, x: float, y: float) -> P:
        a, b, c, d, e, f = self.matrix
        det = a * e - b * d
        return (e * (x - c) - b * (y - f)) / det, (a * (y - f) - d * (x - c)) / det


def _bounds(plan: Plan) -> tuple[float, float, float, float]:
    points: list[P] = []
    for c in plan.commands:
        if c[0] == "poly":
            points += c[1]  # type: ignore[arg-type]
        elif c[0] in ("line",):
            points += [c[1], c[2]]  # type: ignore[list-item]
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs) - 700, min(ys) - 700, max(xs) + 700, max(ys) + 700


def make_sample(seed: int, style: Style, kind: str) -> Sample:
    plan = make_plan(seed, style)
    rng = random.Random(seed + 77)
    x0, y0, x1, y1 = _bounds(plan)
    if kind == "pdf":
        s = 72 / 25.4 / rng.choice([50, 75, 100])
        width, height = (x1 - x0) * s, (y1 - y0) * s
        return Sample(plan, _pdf(plan, s, x0, y0, width, height), "pdf", (s, 0, -x0 * s, 0, -s, y1 * s))
    s = rng.uniform(*style.long_side) / max(x1 - x0, y1 - y0)
    angle = radians(rng.uniform(0.4, 1) * style.rotation * rng.choice([1, -1]))
    w, h = (x1 - x0) * s, (y1 - y0) * s
    width, height = w * cos(angle) + h * abs(sin(angle)), h * cos(angle) + w * abs(sin(angle))
    a, b, d, e = s * cos(angle), s * sin(angle), s * sin(angle), -s * cos(angle)
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    matrix = (a, b, width / 2 - a * mx - b * my, d, e, height / 2 - d * mx - e * my)
    image = _raster(plan, matrix, s, ceil(width), ceil(height))
    if style.noise:
        noise = np.random.default_rng(seed)
        gray = np.asarray(image.filter(ImageFilter.GaussianBlur(0.8)), dtype=float) + noise.normal(-8, 14, (image.height, image.width))
        speck = noise.random(gray.shape)
        gray[speck < 0.004], gray[speck > 0.997] = 20, 250
        image = Image.fromarray(np.clip(gray, 0, 255).astype(np.uint8))
    buffer = BytesIO()
    if style.jpeg:
        image.save(buffer, "JPEG", quality=style.jpeg)
        return Sample(plan, buffer.getvalue(), "jpeg", matrix)
    image.save(buffer, "PNG")
    return Sample(plan, buffer.getvalue(), "png", matrix)


def _raster(plan: Plan, matrix: tuple[float, ...], s: float, width: int, height: int) -> Image.Image:
    k = 2  # Überabtastung
    image = Image.new("L", (width * k, height * k), 255)
    draw = ImageDraw.Draw(image)
    a, b, c, d, e, f = matrix

    def at(p: P) -> P:
        return (a * p[0] + b * p[1] + c) * k, (d * p[0] + e * p[1] + f) * k

    def px(mm: float) -> int:
        return max(k, round(mm * s * k))

    tilt = degrees(atan2(d, a))
    for command in plan.commands:
        match command:
            case ("line", p, q, w, gray):
                draw.line([at(p), at(q)], fill=gray, width=px(w))  # type: ignore[arg-type]
            case ("poly", points, fill, w):
                corners = [at(p) for p in points]  # type: ignore[attr-defined]
                if fill is not None:
                    draw.polygon(corners, fill=fill)  # type: ignore[arg-type]
                if w:
                    draw.line([*corners, corners[0], corners[1]], fill=0, width=max(2 * k, px(w)), joint="curve")  # type: ignore[arg-type]
            case ("arc", p, r, low, high, w):
                x, y = at(p)  # type: ignore[arg-type]
                q = r * s * k  # type: ignore[operator]
                draw.arc([x - q, y - q, x + q, y + q], tilt - high, tilt - low, fill=0, width=px(w))  # type: ignore[operator, arg-type]
            case ("text", p, size, text):
                font = ImageFont.load_default(max(8, size * s * k))  # type: ignore[operator]
                x, y = at(p)  # type: ignore[arg-type]
                draw.text((x, y - size * s * k), str(text), fill=0, font=font)  # type: ignore[operator]
    return image.resize((width, height), Image.Resampling.BOX)


def _pdf(plan: Plan, s: float, x0: float, y0: float, width: float, height: float) -> bytes:
    def at(p: P) -> str:
        return f"{(p[0] - x0) * s:.3f} {(p[1] - y0) * s:.3f}"

    out: list[str] = ["1 J"]
    for command in plan.commands:
        match command:
            case ("line", p, q, w, gray):
                out.append(f"{gray / 255:.2f} G {w * s:.3f} w {at(p)} m {at(q)} l S")  # type: ignore[operator, arg-type]
            case ("poly", points, fill, w):
                path = " l ".join(at(p) for p in points).replace(" l ", " m ", 1) + " l h"  # type: ignore[attr-defined]
                if fill is not None:
                    out.append(f"{fill / 255:.2f} g {path} f")  # type: ignore[operator]
                if w:
                    out.append(f"0 G {w * s:.3f} w {path} S")  # type: ignore[operator]
            case ("arc", p, r, low, high, w):
                n = max(2, ceil((high - low) / 10))  # type: ignore[operator]
                ring = [(p[0] + r * cos(radians(low + (high - low) * k / n)), p[1] + r * sin(radians(low + (high - low) * k / n))) for k in range(n + 1)]  # type: ignore[operator, index]
                out.append(f"0 G {w * s:.3f} w {at(ring[0])} m " + " ".join(f"{at(q)} l" for q in ring[1:]) + " S")  # type: ignore[operator]
            case ("text", p, size, text):
                out.append(f"BT 0 g /F1 {size * s:.2f} Tf {at(p)} Td ({text}) Tj ET")  # type: ignore[operator, arg-type]
    return pdf_file("\n".join(out).encode(), width, height)


def pdf_file(content: bytes, width: float, height: float) -> bytes:
    body = zlib.compress(content)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width:.3f} {height:.3f}] /Contents 4 0 R "
        "/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> >>".encode(),
        f"<< /Length {len(body)} /Filter /FlateDecode >>\nstream\n".encode() + body + b"\nendstream",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, entry in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + entry + b"\nendobj\n"
    start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    return bytes(out) + f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode()


def corpus(split: str, per_style: int) -> list[tuple[str, int, str]]:
    """(Stil, Seed, Format). Die Seeds von Entwicklung und Test sind getrennt."""
    styles = DEV_STYLES if split == "dev" else {**DEV_STYLES, **TEST_ONLY_STYLES}
    base = 1000 if split == "dev" else 500_000
    out = []
    for number, name in enumerate(styles):
        for k in range(per_style):
            raster = name in RASTER_ONLY or k % 2 == 1
            out.append((name, base + 1000 * number + k, "raster" if raster else "pdf"))
    return out


def style_of(name: str, seed: int) -> Style:
    """Leichte Streuung der Zeichenweise innerhalb eines Stils."""
    style = {**DEV_STYLES, **TEST_ONLY_STYLES}[name]
    rng = random.Random(seed + 5)
    return replace(style, line_mm=style.line_mm * rng.uniform(0.7, 1.4))
