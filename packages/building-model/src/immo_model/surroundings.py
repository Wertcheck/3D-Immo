"""Vergleich zweier Umgebungen: gleiche Anordnung der Nachbarknoten nach Drehen, ohne Massstab auch Strecken (ADR-0014).

Reine Punktgeometrie. Gezählt wird exakt in Ganzzahlen; Gleitkomma dient nur als Schranke, die Ausrichtungen
vorab ausschliesst, wenn sie die Mindestzahl sicher nicht erreichen. Das Ergebnis ist dasselbe wie ohne Schranke.
"""

from __future__ import annotations

from collections.abc import Callable
from math import asin, atan2, floor, hypot, isqrt, log, sqrt, tau

from .alignment import Alignment
from .model import Point
from .tolerances import SURROUNDINGS_MM, SURROUNDINGS_PERCENT

#: Toleranz in doppelten Koordinaten
TOL = 2 * SURROUNDINGS_MM
#: Winkelfächer der Schranke mit Massstab
SECTORS = 128
#: So kurze Abstände (doppelte Einheiten) verfälscht die Ganzzahlrechnung zu sehr für eine Schranke
SHORT = 40
#: Zuschlag für Gleitkommafehler
SLACK = 1e-6
#: Felder je halber Breite der Schranke ohne Massstab; gerundet wird viermal, daher zwei Felder mehr (ausschliesslich)
SPLIT = 2
REACH = SPLIT + 1
#: Gemerkte Vergleiche je Lauf; darüber wird neu gerechnet
MEMORY = 200_000


class Star:
    """Doppelte Abstandsvektoren von der Mitte zu den Nachbarknoten samt Länge, weit entfernte zuerst."""

    __slots__ = ("vectors", "size", "far", "angle", "shortest", "_fields", "_maps")

    def __init__(self, points: tuple[tuple[int, int], ...], center2: tuple[int, int]) -> None:
        vectors = []
        for px, py in points:
            x, y = 2 * px - center2[0], 2 * py - center2[1]
            if x or y:
                vectors.append((x, y, isqrt(x * x + y * y)))
        vectors.sort(key=lambda v: -v[2])
        self.vectors = vectors
        self.size = len(vectors)
        self.far = [hypot(x, y) for x, y, _ in vectors]
        self.angle = [atan2(y, x) for x, y, _ in vectors]
        self.shortest = min(self.far, default=0.0)
        self._fields: dict[_Grid, tuple[int, list[tuple[int, int]]]] = {}
        self._maps: dict[_Grid, tuple[int, int]] = {}

    def fields(self, grid: _Grid) -> tuple[int, list[tuple[int, int]]]:
        if grid not in self._fields:
            self._fields[grid] = grid.fields(self)
        return self._fields[grid]

    def maps(self, grid: _Grid) -> tuple[int, int]:
        if grid not in self._maps:
            self._maps[grid] = grid.maps(self)
        return self._maps[grid]


class Surroundings:
    """Merkt sich Umgebungen und Vergleiche über alle Durchgänge eines Vorschlags."""

    def __init__(self) -> None:
        self._points: dict[int, tuple[tuple[Point, ...], tuple[tuple[int, int], ...]]] = {}
        self._stars: dict[tuple[tuple[tuple[int, int], ...], tuple[int, int]], Star] = {}
        self._similar: dict[tuple[Star, Star], int] = {}
        self.alignments: dict[object, Alignment] = {}
        self._best: dict[tuple[Star, Star, bool, object], tuple[int, int]] = {}

    def star(self, points: tuple[Point, ...], center2: tuple[int, int]) -> Star:
        known = self._points.get(id(points))
        if known is None:
            if len(self._points) >= MEMORY:
                self._points.clear()
            # das Tupel bleibt gehalten, damit seine Nummer nicht neu vergeben wird
            known = self._points[id(points)] = (points, tuple((p.x, p.y) for p in points))
        key = (known[1], center2)
        star = self._stars.get(key)
        if star is None:
            if len(self._stars) >= MEMORY:
                self._stars.clear()
            star = self._stars[key] = Star(*key)
        return star

    def similar_lengths(self, a: Star, b: Star) -> int:
        """So viele Vektoren aus `a` haben mit Massstab eine passende Länge in `b`."""
        found = self._similar.get((a, b))
        if found is None:
            found = k = 0
            db = b.vectors
            for _, _, length in a.vectors:  # beide absteigend sortiert
                while k < len(db) and db[k][2] > length + TOL:
                    k += 1
                found += k < len(db) and db[k][2] >= length - TOL
            if len(self._similar) >= MEMORY:
                self._similar.clear()
            self._similar[(a, b)] = found
        return found

    def best(self, a: Star, b: Star, metric: bool, need: int, line: object = None,
             allowed: Callable[[int, int], bool] | None = None) -> int:
        """Grösste Zahl übereinstimmender Nachbarn über alle Ausrichtungen; 0, wenn unter `need`.
        `allowed` prüft die Drehung, `line` bezeichnet diese Prüfung eindeutig."""
        key = (a, b, metric, line)
        known = self._best.get(key)
        if known is not None and (known[0] <= need or known[1]):
            return known[1] if known[1] >= need else 0
        found = _best(a, b, metric, need, allowed)
        if len(self._best) >= MEMORY:
            self._best.clear()
        self._best[key] = (need, found)
        return found


def _best(a: Star, b: Star, metric: bool, need: int, allowed: Callable[[int, int], bool] | None) -> int:
    size = min(a.size, b.size)
    if need > size:
        return 0
    da, db, best = a.vectors, b.vectors, 0
    for i, j in _promising(a, b, metric, need):
        ax, ay, al = da[i]
        bx, by, bl = db[j]
        # Drehung (und Streckung), die den Anker a auf den Anker b legt
        ux, uy = ax * bx + ay * by, ax * by - ay * bx
        if allowed is not None and not allowed(ux, uy):
            continue
        norm = al * bl if metric else al * al
        left, hits, used = len(da), 0, 0
        for x, y, length in da:
            if hits + left < need:
                break
            left -= 1
            px, py = (x * ux - y * uy) // norm, (x * uy + y * ux) // norm
            near = TOL if metric else length * bl // al * SURROUNDINGS_PERCENT // 100
            for k, (qx, qy, _) in enumerate(db):
                if -near <= px - qx <= near and -near <= py - qy <= near and not used >> k & 1:
                    used |= 1 << k
                    hits += 1
                    break
        if hits >= need:
            best, need = hits, hits + 1
            if best == size:
                break
    return best


def _promising(a: Star, b: Star, metric: bool, need: int) -> list[tuple[int, int]]:
    """Ankerpaare (Stellen in a und b), die `need` Treffer erreichen können."""
    exact = min(a.shortest, b.shortest) < SHORT
    if not metric:
        return [(i, j) for i in range(a.size) for j in range(b.size)] if exact else _free_pairs(a, b, need)
    pairs = [(i, j) for i, v in enumerate(a.vectors) for j, w in enumerate(b.vectors) if abs(v[2] - w[2]) <= TOL]
    return pairs if exact else _metric_pairs(a, b, pairs, need)


def _metric_pairs(a: Star, b: Star, pairs: list[tuple[int, int]], need: int) -> list[tuple[int, int]]:
    """Ein Treffer von i auf k legt die Drehung bis auf einen Winkel fest; gezählt wird je Winkelfach, wie viele i dort
    überhaupt treffen können. Die Drehung streckt durch abgerundete Längen um höchstens `stretch`."""
    reach = sqrt(2) * (TOL + 1) + SLACK
    stretch = 1 / (1 - 1 / a.shortest) / (1 - 1 / b.shortest) - 1
    masks = []
    for far, angle in zip(a.far, a.angle):
        mask = 0
        slack = reach + far * stretch
        for other, direction in zip(b.far, b.angle):
            if abs(far - other) > slack:
                continue
            if other <= reach:
                mask = -1
                break
            half = asin(reach / other) + SLACK
            low = floor((direction - angle - half) * SECTORS / tau)
            high = floor((direction - angle + half) * SECTORS / tau)
            bits = ((1 << (high - low + 1)) - 1) << low % SECTORS
            mask |= bits | bits >> SECTORS
        masks.append(mask)
    known: dict[int, int] = {}
    out = []
    for i, j in pairs:
        sector = floor((b.angle[j] - a.angle[i]) * SECTORS / tau) % SECTORS
        limit = known.get(sector)
        if limit is None:
            limit = known[sector] = sum(mask >> sector & 1 for mask in masks)
        if limit >= need:
            out.append((i, j))
    return out


class _Grid:
    """Feldgrössen für Umgebungen, deren Abstände alle mindestens `shortest` sind. Ein Treffer von i auf k legt die
    Streckung (logarithmisch) und die Drehung einer Ausrichtung bis auf eine halbe Breite fest."""

    def __init__(self, shortest: float) -> None:
        self.shortest = shortest
        share = sqrt(2) * SURROUNDINGS_PERCENT / 100
        error = share + sqrt(2) * (1 + share) / (shortest - sqrt(2))
        # die abgerundete Länge des Ankers streckt zusätzlich
        self.row = (-log(1 - error) - 2 * log(1 - 1 / shortest) + SLACK) / SPLIT
        self.turns = floor(tau * SPLIT / (asin(error) + SLACK))

    def fields(self, star: Star) -> tuple[int, list[tuple[int, int]]]:
        """Felder (Zeile ab null, Winkel) und höchste Zeile."""
        rows = [floor(log(x) / self.row) for x in star.far]
        low = min(rows)
        return max(rows) - low, [
            (r - low, floor(angle * self.turns / tau) % self.turns) for r, angle in zip(rows, star.angle)]

    def maps(self, star: Star) -> tuple[int, int]:
        """Felder als Bitkarte (Winkel zweimal hintereinander), einmal genau und einmal um `REACH` Felder erweitert."""
        exact = wide = 0
        width = 2 * self.turns
        column_bits = sum(1 << k * width for k in range(2 * REACH + 1))
        for row, column in star.fields(self)[1]:
            for start in (column, column + self.turns):
                exact |= 1 << (row + REACH) * width + start
            for c in range(column - REACH, column + REACH + 1):
                for start in (c % self.turns, c % self.turns + self.turns):
                    wide |= column_bits << row * width + start
        return exact, wide


GRIDS = (_Grid(300), _Grid(SHORT))


def _free_pairs(a: Star, b: Star, need: int) -> list[tuple[int, int]]:
    """Ankerpaare, in deren Feld genug Vektoren aus `a` überhaupt treffen können. Alle Ausrichtungen zugleich:
    die Bitkarte von `b`, um das Feld von i verschoben, enthält alle Ausrichtungen, in denen i trifft."""
    shortest = min(a.shortest, b.shortest)
    grid = GRIDS[0] if shortest >= GRIDS[0].shortest else GRIDS[1]
    width, turns = 2 * grid.turns, grid.turns
    (top, fields), (_, others) = a.fields(grid), b.fields(grid)
    exact, wide = b.maps(grid)
    shifts = [(top - row) * width - column for row, column in fields]
    anchors = 0
    for k in shifts:
        anchors |= exact << k if k >= 0 else exact >> -k
    # alive[m]: Ausrichtungen mit höchstens m Fehlenden
    alive = [anchors] * (a.size - need + 1)
    for k in shifts:
        hit = wide << k if k >= 0 else wide >> -k
        for m in range(len(alive) - 1, 0, -1):
            alive[m] = alive[m] & hit | alive[m - 1]
        alive[0] &= hit
        if not alive[-1]:
            return []
    left = alive[-1]
    return [(i, j) for i, (row, column) in enumerate(fields) for j, (r, c) in enumerate(others)
            if left >> (top - row + r + REACH) * width + (c - column) % turns & 1]
