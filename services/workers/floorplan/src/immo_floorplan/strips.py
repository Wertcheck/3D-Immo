"""Wände als gerade Streifen im Bild finden.

Jede Richtung wird waagrecht gedreht und gleich behandelt: Eine Wand ist ein Streifen zwischen einer Ober- und einer
Unterkante, entweder ausgefüllt oder nur umrandet (leer, schraffiert). Entlang dieses Streifens wird die ganze Zeile
gelesen; Lücken sind Fenster, Türen, Durchgänge oder das Ende der Wand.
Alle Schwellen sind relativ zur Plangrösse oder zur Wanddicke, weil der Massstab unbekannt ist.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import cached_property
from math import cos, hypot, radians, sin
from typing import Literal

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageDraw

from .analysis import PlanRejected

Gray = NDArray[np.uint8]
Ink = NDArray[np.bool_]
Matrix = tuple[float, float, float, float, float, float]
Kind = Literal["door", "window", "passage"]
Crossing = Callable[["_Strip"], list[tuple[int, int]]]

MAX_FACES = 6000
MAX_BANDS = 1500
MAX_STRIPS = 300
MAX_GAPS = 1500
#: Anteile der Planausdehnung
THICKNESS = (0.0055, 0.06)
FACE_LENGTH = 0.014
DOOR_EVIDENCE = 0.75
FILLED_SHARE = 0.25
MAX_SLOPE = 0.03


@dataclass(frozen=True)
class Hole:
    start: float
    end: float
    kind: Kind
    confidence: float


@dataclass(frozen=True)
class Segment:
    """Wandachse von p nach q; Öffnungen als Abstände von p."""

    p: tuple[float, float]
    q: tuple[float, float]
    thickness: float
    confidence: float
    holes: tuple[Hole, ...] = ()
    oblique: bool = False
    filled: bool = True

    @property
    def length(self) -> float:
        return hypot(self.q[0] - self.p[0], self.q[1] - self.p[1])


@dataclass(frozen=True, eq=False)
class _Strip:
    top: int
    bottom: int  # einschliesslich
    pieces: list[tuple[int, int]]

    @property
    def thickness(self) -> int:
        return self.bottom - self.top + 1


@dataclass(frozen=True)
class _Block:
    start: int
    end: int
    own: int
    """Länge ohne querende Wände."""
    starts_own: bool
    ends_own: bool


@dataclass(frozen=True)
class _Scale:
    thin: float
    thick: float
    face: int
    line: int


def binarize(gray: Gray, sharp: bool = False) -> Ink:
    """`sharp`: aus Vektoren gezeichnet, dort zählen auch blasse Haarlinien."""
    counts = np.bincount(gray.ravel(), minlength=256)
    paper = 128 + int(np.argmax(np.convolve(counts[128:], np.ones(5), "same")))
    if counts[:128].sum() > counts[128:].sum():
        raise PlanRejected("Vorlage ist überwiegend dunkel")
    dark = int(np.searchsorted(np.cumsum(counts), 0.005 * gray.size))
    spread = np.cumsum(np.bincount(np.abs(gray.astype(np.int16) - paper).ravel()))
    noise = 1.5 * int(np.searchsorted(spread, 0.5 * gray.size))
    ink: Ink = gray < paper - (15.0 if sharp else max(35.0, 0.12 * (paper - dark), 5.0 * noise))
    for _ in range(2):  # einzelne Punkte und Löcher entfernen
        near = _neighbours(ink)
        ink = (ink & (near >= 2)) | (near >= 7)
    return ink


def _neighbours(ink: Ink) -> NDArray[np.uint8]:
    p = np.pad(ink, 1).astype(np.uint8)
    rows = p[:-2] + p[1:-1] + p[2:]
    return np.asarray(rows[:, :-2] + rows[:, 1:-1] + rows[:, 2:] - p[1:-1, 1:-1], dtype=np.uint8)


def _shift(ink: Ink, rows: int) -> Ink:
    out = np.zeros_like(ink)
    if rows > 0:
        out[rows:] = ink[:-rows]
    else:
        out[:rows] = ink[-rows:]
    return out


def runs(mask: Ink) -> NDArray[np.int64]:
    """Zeilen (y, von, bis) aller waagrechten Läufe; bis ist ausschliesslich."""
    edge = np.diff(np.pad(mask, ((0, 0), (1, 1))).astype(np.int8), axis=1)
    y, start = np.nonzero(edge == 1)
    _, end = np.nonzero(edge == -1)
    return np.stack([y, start, end], axis=1)


def _long(mask: Ink, length: int) -> Ink:
    """Nur waagrechte Läufe ab `length`."""
    found = runs(mask)
    found = found[found[:, 2] - found[:, 1] >= length]
    size = found[:, 2] - found[:, 1]
    first = found[:, 0] * mask.shape[1] + found[:, 1]
    out = np.zeros(mask.size, dtype=np.bool_)
    out[np.repeat(first - np.cumsum(size) + size, size) + np.arange(size.sum())] = True
    return out.reshape(mask.shape)


def _thick(ink: Ink, size: int) -> Ink:
    """Öffnung mit einem Quadrat: nur Flächen, in die es passt."""
    out = _long(ink, size)
    rows = [out[k:len(out) - size + 1 + k] for k in range(size)]
    core = np.logical_and.reduce(rows)
    core = _long(core, size)
    full = np.zeros_like(ink)
    for k in range(size):
        full[k:k + len(core)] |= core
    return full


def _widened(ink: Ink) -> Ink:
    for _ in range(2):  # erst quer, dann längs
        p = np.pad(ink, ((2, 2), (0, 0)))
        ink = np.logical_or.reduce([p[k:len(p) - 4 + k] for k in range(5)]).T
    return ink


def _spans(mask: Ink, gap: int = 0) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for _, a, b in runs(mask[None, :]).tolist():
        if out and a - out[-1][1] <= gap:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def rotated(gray: Gray, angle: float, paper: int = 255) -> tuple[Gray, Matrix]:
    """Bild so gedreht, dass Linien mit Neigung `angle` (Grad, y nach unten) waagrecht liegen; Matrix: neu -> alt."""
    height, width = gray.shape
    if angle == 0:
        return gray, (1, 0, 0, 0, 1, 0)
    c, s = cos(radians(angle)), sin(radians(angle))
    w, h = int(width * abs(c) + height * abs(s)) + 1, int(width * abs(s) + height * abs(c)) + 1
    matrix = (c, -s, width / 2 - c * w / 2 + s * h / 2, s, c, height / 2 - s * w / 2 - c * h / 2)
    image = Image.fromarray(gray).transform((w, h), Image.Transform.AFFINE, matrix, Image.Resampling.BILINEAR, fillcolor=paper)
    return np.asarray(image, dtype=np.uint8), matrix


def skew(gray: Gray) -> float:
    """Schräglage bis 7 Grad: Winkel, bei dem Zeilen- und Spaltensummen am schärfsten springen."""
    def sharpness(image: Gray, angle: float) -> float:
        turned = 255.0 - rotated(image, angle)[0]
        return float(sum((np.diff(turned.sum(axis=k)) ** 2).sum() for k in (0, 1)))

    def best(image: Gray, center: float, reach: float, step: float) -> float:
        count = round(reach / step)
        angles = [center + k * step for k in range(-count, count + 1)]
        return max(angles, key=lambda a: (sharpness(image, a), -abs(a)))

    def reduced(side: int) -> Gray:
        image = Image.fromarray(gray)
        image.thumbnail((side, side), Image.Resampling.BOX)
        return np.asarray(image, dtype=np.uint8)

    angle = best(reduced(600), 0, 7, 0.5)
    angle = best(reduced(1200), angle, 0.4, 0.1)
    angle = round(best(gray, angle, 0.06, 0.03), 3)
    return 0.0 if abs(angle) < 0.05 else angle


def find_segments(gray: Gray, sharp: bool = False) -> tuple[list[Segment], float, Matrix]:
    """Wandsegmente im gerade gerichteten Bild, Schräglage und Matrix gerade -> Vorlage."""
    angle = skew(gray)
    straight, matrix = rotated(gray, angle, _paper(gray))
    ink = binarize(straight, sharp)
    ys, xs = np.nonzero(ink.any(axis=1))[0], np.nonzero(ink.any(axis=0))[0]
    if len(ys) == 0:
        return [], angle, matrix
    extent = max(ys[-1] - ys[0], xs[-1] - xs[0]) + 1
    if extent < 150:
        return [], angle, matrix
    scale = _Scale(max(3.5, THICKNESS[0] * extent), THICKNESS[1] * extent, max(14, round(FACE_LENGTH * extent)),
                   max(8, round(0.006 * extent)))
    found, filled = _both_directions(ink, scale)
    rest = ink.copy()
    for s in found:
        # an den Enden bleibt ein Stück stehen: dort kann eine schräge Wand ansetzen
        half, keep = s.thickness / 2 + 2, s.thickness if filled and s.length > 3 * s.thickness else 0
        x0, x1 = sorted((s.p[0], s.q[0]))
        y0, y1 = sorted((s.p[1], s.q[1]))
        dx, dy = (-keep, half) if s.p[1] == s.q[1] else (half, -keep)
        rest[max(0, int(y0 - dy)):int(y1 + dy) + 1, max(0, int(x0 - dx)):int(x1 + dx) + 1] = False
    remaining = Image.fromarray(np.where(rest, 0, 255).astype(np.uint8))
    for direction in _directions(rest, extent):
        turned, back = rotated(np.asarray(remaining), direction)
        a, b, c, d, e, f = back
        det = a * e - b * d

        def inverse(x: float, y: float) -> tuple[float, float]:
            return (e * (x - c) - b * (y - f)) / det, (a * (y - f) - d * (x - c)) / det

        known = [replace(s, p=inverse(*s.p), q=inverse(*s.q)) for s in found]
        for s in _oblique(np.asarray(turned < 128), scale, filled, known):
            if s.length > 2.5 * s.thickness and not any(_same_wall(s, k) for k in known):
                p, q = ((a * x + b * y + c, d * x + e * y + f) for x, y in (s.p, s.q))
                found.append(replace(s, p=p, q=q, confidence=0.8 * s.confidence, oblique=True))
                ImageDraw.Draw(remaining).line([p, q], fill=255, width=int(s.thickness) + 5)
    return found, angle, matrix


def _same_wall(s: Segment, other: Segment) -> bool:
    """`s` verläuft überwiegend in `other`, nur leicht verdreht."""
    ux, uy = (other.q[0] - other.p[0]) / other.length, (other.q[1] - other.p[1]) / other.length
    inside = 0
    for t in (0.1, 0.3, 0.5, 0.7, 0.9):
        dx, dy = s.p[0] + t * (s.q[0] - s.p[0]) - other.p[0], s.p[1] + t * (s.q[1] - s.p[1]) - other.p[1]
        inside += 0 <= dx * ux + dy * uy <= other.length and abs(dy * ux - dx * uy) <= other.thickness / 2 + 2
    return inside >= 3


def _paper(gray: Gray) -> int:
    return int(np.argmax(np.bincount(gray.ravel(), minlength=256)))


def _directions(rest: Ink, extent: int) -> list[float]:
    """Richtungen schräger Wände: Hough-Abstimmung der Kantenpunkte, die keine gerade Wand erklärt."""
    edge = rest & ~(_shift(rest, 1) & _shift(rest, -1) & _shift(rest.T, 1).T & _shift(rest.T, -1).T)
    y, x = np.nonzero(edge)
    if len(x) < 0.05 * extent:
        return []
    step = max(1, len(x) // 30_000)
    x, y = x[::step] - rest.shape[1] / 2, y[::step] - rest.shape[0] / 2

    def votes(angle: float) -> int:
        rho = (y * cos(radians(angle)) - x * sin(radians(angle))) / 2
        return int(np.bincount((rho - rho.min()).astype(np.int64)).max())

    angles = [a for a in range(-86, 87) if abs(a) >= 4]
    strength = {float(a): votes(a) for a in angles}
    out: list[float] = []
    for a in sorted(strength, key=lambda a: -strength[a]):
        if strength[a] * step < 0.05 * extent or len(out) == 6:
            break
        if all(abs(a - b) > 3 for b in out):
            finer = max((a + k * 0.2 for k in range(-6, 7)), key=votes)
            if 4 <= abs(finer) <= 86:
                out.append(finer)
    return out


def _both_directions(ink: Ink, scale: _Scale) -> tuple[list[Segment], bool]:
    flat, upright = _Direction(ink, scale), _Direction(ink.T.copy(), scale)
    # Umrandete Streifen entstehen auch aus Möbeln und Bemassung, ausgefüllte fast nur aus Wänden
    filled = flat.filled_length + upright.filled_length >= FILLED_SHARE * (flat.outlined_length + upright.outlined_length)
    for d in (flat, upright):
        d.scan(filled)
    out = flat.chains(upright.crossing)
    out += [replace(s, p=s.p[::-1], q=s.q[::-1]) for s in upright.chains(flat.crossing)]
    return out, filled


def _oblique(ink: Ink, scale: _Scale, filled: bool, known: list[Segment]) -> list[Segment]:
    """Waagrechte Wände in einem gedrehten Bild; `known` sind die schon gefundenen in dessen Koordinaten."""
    direction = _Direction(ink, scale)
    direction.scan(filled, straight=False)

    def crossing(strip: _Strip) -> list[tuple[int, int]]:
        out, y = [], (strip.top + strip.bottom + 1) / 2
        for s in known:
            sine, cosine = (s.q[1] - s.p[1]) / s.length, (s.q[0] - s.p[0]) / s.length
            if abs(sine) < 0.06:
                continue
            along = (y - s.p[1]) / sine
            if -strip.thickness <= along <= s.length + strip.thickness:
                x, half = s.p[0] + along * cosine, (s.thickness / 2 + strip.thickness / 2 * abs(cosine)) / abs(sine)
                a, b = max(0, int(x - half)), min(ink.shape[1], int(x + half) + 3)
                if a < b:
                    out.append((a, b))
        return out

    return direction.chains(crossing)


class _Direction:
    """Waagrechte Wandstreifen eines Bilds."""

    def __init__(self, ink: Ink, scale: _Scale) -> None:
        self.ink, self.scale = ink, scale
        self.gaps = 0
        self.strips: list[_Strip] = []
        self.bands: list[tuple[int, int, int, bool]] = []  # oben, unten, Wandlänge, ausgefüllt
        self._pair(self._faces(ink & ~_shift(ink, 1)), self._faces(ink & ~_shift(ink, -1)))
        self.filled_length = sum(b[2] for b in self.bands if b[3])
        self.outlined_length = sum(b[2] for b in self.bands if not b[3])

    @cached_property
    def lines(self) -> Ink:
        """Längslinien."""
        return _long(self.ink, self.scale.line)

    @cached_property
    def fine(self) -> Ink:
        """Dünne Linien, um zwei Pixel verbreitert: Türblatt und Türbogen."""
        return _widened(self.ink & ~_thick(self.ink, max(4, round(1.5 * self.scale.thin))))

    def _faces(self, edge: Ink) -> NDArray[np.int64]:
        wide = edge | _shift(edge, 1) | _shift(edge, -1)
        wide[:, 1:-1] |= wide[:, :-2] & wide[:, 2:]
        found = runs(wide)
        found = found[found[:, 2] - found[:, 1] >= self.scale.face]
        if len(found) > 3 * MAX_FACES:
            raise PlanRejected("Plan hat zu viele Linien")
        kept: list[tuple[int, int, int]] = []
        occupied = np.zeros(edge.shape, dtype=np.bool_)
        for y, a, b in found[np.argsort(found[:, 1] - found[:, 2], kind="stable")].tolist():
            part = edge[max(0, y - 1):y + 2, a:b]
            if occupied[y, a:b].mean() > 0.6:
                continue
            occupied[max(0, y - 2):y + 3, a:b] = True
            kept.append((max(0, y - 1) + int(np.argmax(part.sum(axis=1))), a, b))
        if len(kept) > MAX_FACES:
            raise PlanRejected("Plan hat zu viele Linien")
        return np.array(kept, dtype=np.int64).reshape(-1, 3)

    def _pair(self, tops: NDArray[np.int64], bottoms: NDArray[np.int64]) -> None:
        for y, a, b in tops.tolist():
            thick = bottoms[:, 0] - y + 1
            overlap = np.minimum(bottoms[:, 2], b) - np.maximum(bottoms[:, 1], a)
            fits = (thick >= self.scale.thin) & (thick <= self.scale.thick) & (overlap >= self.scale.face)
            for low, c, d in bottoms[fits].tolist():
                left, right = max(a, c), min(b, d)
                solid, outlined, window = self._columns(y, low)
                n, m = int(solid[left:right].sum()), int(outlined[left:right].sum())
                length = max(n, m)
                share = 0.1 if (solid | outlined | window)[left:right].mean() > 0.9 else 0.4  # Fenster zwischen Pfeilern
                if length >= max(self.scale.face, share * (right - left)) and length > 1.2 * (low - y + 1):
                    self.bands.append((y, low, length, n >= m))
            if len(self.bands) > MAX_BANDS:
                raise PlanRejected("Plan hat zu viele parallele Linien")

    def _columns(self, top: int, bottom: int) -> tuple[Ink, Ink, Ink]:
        """Je Bildspalte: ausgefüllte Wand; umrandete Wand (beide Kanten, innen keine Längslinie); Fenster."""
        body = self.ink[top:bottom + 1]
        thickness = bottom - top + 1
        solid = np.asarray(body.mean(axis=0) >= 0.8)
        edge = max(2, min(thickness // 4, self.scale.line))  # so breit darf eine Randlinie sein
        inner = self.lines[top + edge:bottom + 1 - edge].any(axis=0)
        upper = self.ink[max(0, top - 1):top + edge].any(axis=0)
        lower = self.ink[bottom + 1 - edge:bottom + 2].any(axis=0)
        return solid, np.asarray(upper & lower & ~inner), np.asarray(upper & lower & inner)

    def scan(self, filled: bool, straight: bool = True) -> None:
        """Bänder gleicher Lage zusammenfassen und die ganze Zeile lesen; längere Wände zuerst.
        `straight`: schräg durch den Streifen laufende Wände auslassen, sie kommen später an die Reihe."""
        self.filled = filled
        groups: list[tuple[int, int, int]] = []
        for top, bottom, length, solid in sorted(self.bands, key=lambda b: -b[2]):
            if solid != filled:
                continue
            for k, (t, b, total) in enumerate(groups):
                if abs(t - top) <= 2 and abs(b - bottom) <= 2:
                    groups[k] = (t, b, total + length)
                    break
            else:
                groups.append((top, bottom, length))
        if len(groups) > MAX_STRIPS:
            raise PlanRejected("Plan hat zu viele parallele Linien")
        used = np.zeros_like(self.ink)  # jede Stelle gehört höchstens einer Wand dieser Richtung
        for top, bottom, _ in sorted(groups, key=lambda g: -g[2]) if filled else self._ranked(groups):
            solid_at, outlined, window = self._columns(top, bottom)
            free = ~used[top:bottom + 1].any(axis=0)
            wall = (solid_at if filled else outlined | solid_at) & free
            if filled:
                above, below = self._reach(top, bottom)
                wide = np.minimum(above, below) > (bottom - top) / 2 + 2
                wall &= ~wide | (above + below > 1.2 * self.scale.thick)  # Teil einer dickeren Wand, keine querende
            pieces = [(a, b) for a, b in _spans(wall, 2) if b - a >= 3 and not (filled and straight and self._slanted(top, bottom, a, b))]
            if sum(b - a for a, b in pieces) < self.scale.face:
                continue
            for a, b in pieces:
                used[top:bottom + 1, a:b] = True
            if not filled:  # auch Fenster belegen, sonst entstehen Streifen zwischen ihren Linien
                used[top:bottom + 1, pieces[0][0]:pieces[-1][1]] |= (free & window)[pieces[0][0]:pieces[-1][1]]
            self.strips.append(_Strip(top, bottom, pieces))

    @staticmethod
    def _ranked(groups: list[tuple[int, int, int]]) -> list[tuple[int, int, int]]:
        """Längere zuerst; ein Streifen kommt aber immer vor denen, die er enthält (etwa zwischen Fensterlinien)."""
        rank = {(t, b): length for t, b, length in groups}
        for t, b in sorted(rank, key=lambda g: g[1] - g[0]):
            rank[t, b] = max([rank[t, b], *(v + 1 for (u, w), v in rank.items() if u >= t - 3 and w <= b + 3 and w - u < 0.8 * (b - t))])
        return sorted(groups, key=lambda g: (-rank[g[0], g[1]], g))

    def _reach(self, top: int, bottom: int) -> tuple[NDArray[np.int64], NDArray[np.int64]]:
        """Je Spalte: Tinte ohne Unterbrechung von der Streifenmitte nach oben und nach unten."""
        reach = int(1.3 * self.scale.thick) + 1
        middle = (top + bottom) // 2
        up = ~self.ink[max(0, middle - reach):middle + 1][::-1]
        down = ~self.ink[middle:middle + reach + 1]
        above, below = (np.where(part.any(axis=0), part.argmax(axis=0), reach).astype(np.int64) for part in (up, down))
        return above, below

    def _slanted(self, top: int, bottom: int, a: int, b: int) -> bool:
        """Beide Kanten laufen schräg durch den Streifen: Stück einer flach geneigten Wand."""
        above, below = (x[a:b] for x in self._reach(top, bottom))
        plain = above + below <= bottom - top + 13
        if b - a < self.scale.face or plain.sum() < 0.7 * (b - a):
            return False
        x = np.arange(b - a)[plain]
        offset = x - x.mean()
        up, down = (float((offset * side[plain]).sum() / (offset ** 2).sum()) for side in (above, below))
        return up * down < 0 and min(abs(up), abs(down)) > max(MAX_SLOPE, 2 / (b - a))

    def crossing(self, strip: _Strip) -> list[tuple[int, int]]:
        """Breite der eigenen Wände, die den quer dazu verlaufenden Streifen `strip` berühren."""
        reach = self.scale.line // 2 + 2
        return [(o.top, o.bottom + 1) for o in self.strips
                if any(a <= strip.bottom + reach and b > strip.top - reach and b - a > o.thickness for a, b in o.pieces)]

    def _blocks(self, strip: _Strip, crossing: Crossing) -> list[_Block]:
        """Zusammenhängende Stücke der Wand und der querenden Wände."""
        covered = np.zeros(self.ink.shape[1], dtype=np.bool_)
        own = np.zeros_like(covered)
        for a, b in strip.pieces:
            covered[a:b] = own[a:b] = True
        for a, b in crossing(strip):
            covered[a:b] = True
            own[a:b] = False
        smallest = max(3.0, 0.7 * self.scale.thin)  # darunter nur eine kreuzende Linie
        out = []
        for a, b in _spans(covered, 3):
            length = int(own[a:b].sum())
            if length < smallest and not (covered[a:b] & ~own[a:b]).any():
                continue
            real = length >= smallest
            out.append(_Block(a, b, length if real else 0, real and bool(own[a:a + 3].any()), real and bool(own[b - 3:b].any())))
        return out

    def chains(self, crossing: Crossing) -> list[Segment]:
        out: list[tuple[_Strip, Segment]] = []
        for strip in self.strips:
            chain: list[_Block] = []
            holes: list[Hole] = []
            for block in self._blocks(strip, crossing):
                if chain:
                    hole = self._gap(strip, chain[-1], block)
                    if hole is None:
                        out += self._finish(strip, chain, holes)
                        chain, holes = [], []
                    elif hole.confidence > 0:
                        holes.append(hole)
                chain.append(block)
            out += self._finish(strip, chain, holes)
        # Streifen zwischen Fensterlinien und Ähnliches liegt ganz in einer dickeren Wand
        return [s for k, s in out if not any(
            k is not n and k.top >= n.top - 2 and k.bottom <= n.bottom + 2 and k.thickness < n.thickness
            and s.p[0] >= t.p[0] - n.thickness and s.q[0] <= t.q[0] + n.thickness for n, t in out)]

    def _finish(self, strip: _Strip, chain: list[_Block], holes: list[Hole]) -> list[tuple[_Strip, Segment]]:
        length = sum(b.own for b in chain)
        clear = self.filled and any(h.kind == "window" and h.confidence > 0.8 for h in holes)  # reicht von Wand zu Wand
        if length < max(self.scale.face / 2, 0.5 * strip.thickness) and not clear:
            return []
        start, end = chain[0].start, chain[-1].end
        if end - start < 3 * min(strip.thickness, 2 * self.scale.thin):
            return []  # nur die Kreuzung mit einer anderen Wand
        y = (strip.top + strip.bottom + 1) / 2
        whole = end - start - sum(h.end - h.start for h in holes)
        if length < 0.4 * whole and not clear:
            return []
        confidence = min(1.0, (0.95 if self.filled else 0.8) * min(1.0, 0.3 + length / max(1.0, whole)))
        return [(strip, Segment((start, y), (end, y), strip.thickness, confidence, tuple(
            replace(h, start=h.start - start, end=h.end - start) for h in holes), filled=self.filled))]

    def _gap(self, strip: _Strip, before: _Block, after: _Block) -> Hole | None:
        """Öffnung zwischen zwei Stücken; Konfidenz 0 heisst Wandstoss ohne Öffnung, None heisst Wandende."""
        self.gaps += 1
        if self.gaps > MAX_GAPS:
            raise PlanRejected("Plan hat zu viele unterbrochene Linien")
        a, b = before.end, after.start
        width = b - a
        jambs = before.ends_own + after.starts_own
        rows = self.ink[max(0, strip.top - 2):strip.bottom + 3, a + 1:b - 1].mean(axis=1) >= 0.9
        lines = _spans(np.asarray(rows))
        if jambs == 0 and not (self.filled and len(lines) >= 3):
            return None
        door = self._door(strip, a, b) if jambs else 0.0
        if door >= DOOR_EVIDENCE:
            return Hole(a, b, "door", min(0.95, door))
        if lines:
            if not self.filled and len(lines) == 1 and width <= 1.5 * self.scale.thick and (
                    lines[0][0] <= 4 or lines[0][1] >= len(rows) - 4):
                return Hole(a, b, "passage", 0)  # eine Seite läuft durch: Abzweig
            if width >= 1.2 * self.scale.thin and (jambs == 2 or len(lines) >= (2 if self.filled else 3)):
                return Hole(a, b, "window", 0.9 if len(lines) >= 3 else 0.7)
        if jambs == 2 and not lines and width <= 3 * self.scale.thick and width > strip.thickness:
            return Hole(a, b, "passage", 0.5)
        return None

    def _door(self, strip: _Strip, a: int, b: int) -> float:
        """Übereinstimmung mit Türblatt und Viertelkreis, 0 bis 1."""
        width = b - a
        if not 2 * self.scale.thin < width < 5 * self.scale.thick:
            return 0.0
        steps = np.linspace(0.1, 0.95, 24)
        turn = np.radians(np.linspace(6, 84, 24))

        def share(x: NDArray[np.float64], y: NDArray[np.float64]) -> float:
            cols, rows = np.rint(x).astype(np.int64), np.rint(y).astype(np.int64)
            inside = (cols >= 0) & (rows >= 0) & (cols < self.fine.shape[1]) & (rows < self.fine.shape[0])
            hit = inside & self.fine[np.clip(rows, 0, self.fine.shape[0] - 1), np.clip(cols, 0, self.fine.shape[1] - 1)]
            return float(hit.mean())

        def leaf(radius: float) -> float:
            best = 0.0
            for hinge, inward in ((a, 1), (b, -1)):
                for side, faces in ((-1, (strip.top, (strip.top + strip.bottom) / 2)), (1, (strip.bottom, (strip.top + strip.bottom) / 2))):
                    for y in faces:
                        for r in (0.95 * radius, radius, 1.05 * radius):
                            blade = share(np.full(24, float(hinge)), y + side * r * steps)
                            if blade < 0.6:
                                continue
                            arc = share(hinge + inward * r * np.cos(turn), y + side * r * np.sin(turn))
                            best = max(best, (blade + arc) / 2 if arc >= 0.6 else 0.0)
            return best

        return leaf(width)
