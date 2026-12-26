"""Lage eines ganzen Laufs gegenüber einer bestehenden Etage: Verschieben, Drehen und Strecken (P2-003, ADR-0014).

Reine Punktgeometrie, ohne Elemente und ohne Entscheidung. Eine Spiegelung wird nicht gesucht.
Punkte sind komplexe Zahlen (x + iy); eine Abbildung ist `turn * p + shift`.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from .tolerances import (
    ALIGN_ALONE_PERCENT, ALIGN_MIN, ALIGN_OPENINGS, ALIGN_PERCENT, ALIGN_SURE_MIN, ALIGN_SURE_PERCENT, MAX_MM,
    SURROUNDINGS_MM,
)

Line = tuple[complex, complex]
Opening = tuple[complex, Line]
"""Mitte einer neuen Öffnung und Enden ihrer Wand."""
#: So viele Wände einer Seite dienen als Anker; gegen jede Wand der anderen Seite geprüft
ANCHORS = 40
#: Knoten für die Vorauswahl und für ihren Abbruch
SAMPLE, FIRST = 48, 16
#: So viele Kandidaten werden vollständig geprüft
FINALISTS = 40
MAX_FITS = 4


@dataclass(frozen=True)
class Fit:
    turn: complex
    shift: complex
    covered: frozenset[int]
    """Bezugspunkte, auf denen ein neuer Knoten liegt."""

    def __call__(self, p: complex) -> complex:
        return self.turn * p + self.shift


@dataclass(frozen=True)
class Alignment:
    fits: tuple[Fit, ...] = ()
    """Beste zuerst; mehrere bei symmetrischem Grundriss."""
    sure: bool = False
    """So viel stimmt überein und alle möglichen Lagen sind bekannt: erlaubt auch den Schluss "nicht wieder da"."""


class Grid:
    """Bezugspunkte im Umkreis (Quadrat) der Toleranz."""

    def __init__(self, points: Sequence[complex], tolerance: int) -> None:
        self.points, self.tolerance = points, tolerance
        self.cells: dict[tuple[int, int], list[int]] = {}
        for k, p in enumerate(points):
            x, y = int(p.real // tolerance), int(p.imag // tolerance)
            for i in (x - 1, x, x + 1):
                for j in (y - 1, y, y + 1):
                    self.cells.setdefault((i, j), []).append(k)

    def near(self, p: complex) -> int | None:
        t = self.tolerance
        best, found = 2.0 * t * t, None
        for k in self.cells.get((int(p.real // t), int(p.imag // t)), ()):
            d = self.points[k] - p
            if abs(d.real) <= t and abs(d.imag) <= t:
                size = d.real * d.real + d.imag * d.imag
                if size < best or found is None:
                    best, found = size, k
        return found

    def within(self, p: complex) -> bool:
        """Liegt ein Bezugspunkt höchstens um die Toleranz entfernt (Kreis)?"""
        k = self.near(p)
        return k is not None and abs(self.points[k] - p) <= self.tolerance


def distinct(points: Sequence[complex], tolerance: int) -> list[complex]:
    """Ohne Punkte, die einem früheren behaltenen zu nahe liegen."""
    out: list[complex] = []
    cells: dict[tuple[int, int], list[complex]] = {}
    for p in points:
        x, y = int(p.real // tolerance), int(p.imag // tolerance)
        if not any(abs(p - q) <= tolerance for i in (x - 1, x, x + 1) for j in (y - 1, y, y + 1)
                   for q in cells.get((i, j), ())):
            cells.setdefault((x, y), []).append(p)
            out.append(p)
    return out


def _spread(count: int, wanted: int) -> list[int]:
    """Gleichmässig verteilte Auswahl, für jede Eingabe gleich."""
    return list(range(count)) if count <= wanted else [k * count // wanted for k in range(wanted)]


def _pairs(grid: Grid, points: Sequence[complex], turn: complex, shift: complex) -> dict[int, tuple[float, int]]:
    """Bezugspunkt -> (Abstand², neuer Punkt); jeder zählt einmal, sonst passte ein zusammengeschrumpfter Plan."""
    out: dict[int, tuple[float, int]] = {}
    for n, p in enumerate(points):
        q = turn * p + shift
        k = grid.near(q)
        if k is not None:
            d = grid.points[k] - q
            size = d.real * d.real + d.imag * d.imag
            if k not in out or size < out[k][0]:
                out[k] = (size, n)
    return out


def _fitted(reference: Sequence[complex], points: Sequence[complex],
            pairs: dict[int, tuple[float, int]]) -> tuple[complex, complex] | None:
    """Kleinste Quadrate über alle Paare."""
    count = len(pairs)
    middle_ref = sum((reference[k] for k in pairs), 0j) / count
    middle = sum((points[n] for _, n in pairs.values()), 0j) / count
    top, bottom = 0j, 0.0
    for k, (_, n) in pairs.items():
        q = points[n] - middle
        top += (reference[k] - middle_ref) * q.conjugate()
        bottom += q.real * q.real + q.imag * q.imag
    if not bottom or not top:
        return None
    turn = top / bottom
    return turn, middle_ref - turn * middle


def align(reference: Sequence[complex], reference_lines: Sequence[Line], points: Sequence[complex],
          lines: Sequence[Line], spend: Callable[[int], None], *, reference_openings: Sequence[complex] = (),
          openings: Sequence[Opening] = ()) -> Alignment:
    """Sucht die Lagen, in denen die neuen Knoten auf den Bezugspunkten (mm) liegen.

    Rechtwinklige Pläne passen in frei gewähltem Massstab leicht zufällig aufeinander. Deshalb müssen auch die
    Öffnungen auf den gemeinsamen Wänden stimmen, sobald genug davon vergleichbar sind."""
    size = min(len(reference), len(points))
    if size < ALIGN_MIN:
        return Alignment()

    def length(line: Line) -> float:
        return abs(line[1] - line[0])

    ours = sorted((x for x in reference_lines if length(x) > 0), key=lambda x: (-length(x), x[0].real, x[0].imag))
    theirs = sorted((x for x in lines if length(x) > 0), key=lambda x: (-length(x), x[0].real, x[0].imag))
    # Anker kommen aus der kleineren Seite: sie ist eher ganz in der anderen enthalten
    if len(ours) <= len(theirs):
        ours = ours[:ANCHORS]
    else:
        theirs = theirs[:ANCHORS]
    order = _spread(len(points), SAMPLE)
    sample = [points[k] for k in (*order[::3], *order[1::3], *order[2::3])]
    wide = Grid(reference, 2 * SURROUNDINGS_MM)
    ranked: list[tuple[int, int, complex, complex]] = []
    spend(9 * len(reference))
    for a, b in ours:
        looked = 0
        for c, d in theirs:
            for start, end in ((c, d), (d, c)):
                turn = (b - a) / (end - start)
                shift = a - turn * start
                hits: set[int] = set()
                for n, p in enumerate(sample):
                    if n == FIRST and len(hits) < 3:
                        break
                    k = wide.near(turn * p + shift)
                    if k is not None:
                        hits.add(k)
                looked += n + 1
                if len(hits) >= 3:
                    ranked.append((-len(hits), len(ranked), turn, shift))
        spend(looked)
    ranked.sort(key=lambda r: r[:2])

    grid = Grid(reference, SURROUNDINGS_MM)
    marks = Grid(reference_openings, SURROUNDINGS_MM)
    corners = [complex(x, y) for x in (min(p.real for p in points), max(p.real for p in points))
               for y in (min(p.imag for p in points), max(p.imag for p in points))]
    need = max(ALIGN_MIN, -(-size * ALIGN_PERCENT // 100))
    found: list[Fit] = []
    proven: set[Fit] = set()
    tried: list[list[complex]] = []

    def same(a: list[complex], b: list[complex]) -> bool:
        return all(abs(x - y) <= 4 * SURROUNDINGS_MM for x, y in zip(a, b))

    checked = 0
    for _, _, turn, shift in ranked:
        place = [turn * p + shift for p in corners]
        if any(same(place, other) for other in tried):
            continue
        if checked == FINALISTS:
            break
        checked += 1
        tried.append(place)
        spend(4 * len(points) + 2 * len(openings))
        pairs = _pairs(wide, points, turn, shift)
        for step in (wide, grid, grid):
            better = _fitted(reference, points, pairs) if len(pairs) >= 3 else None
            if better is None:
                break
            turn, shift = better
            pairs = _pairs(step, points, turn, shift)
        else:
            place = [turn * p + shift for p in corners]
            if len(pairs) >= need and max(max(abs(p.real), abs(p.imag)) for p in place) < MAX_MM and not any(
                    same(place, [f(p) for p in corners]) for f in found):
                fit = Fit(turn, shift, frozenset(pairs))
                seen = [mid for mid, (a, b) in openings
                        if grid.near(fit(a)) is not None and grid.near(fit(b)) is not None]
                agree = sum(marks.near(fit(mid)) is not None for mid in seen)
                if len(seen) >= ALIGN_OPENINGS and 100 * agree < ALIGN_PERCENT * len(seen):
                    continue
                found.append(fit)
                if len(seen) >= ALIGN_OPENINGS and 100 * agree >= ALIGN_SURE_PERCENT * len(seen):
                    proven.add(fit)
    found.sort(key=lambda f: -len(f.covered))
    # annähernd gleich gute Lagen lassen sich nicht unterscheiden
    found = [f for f in found if 5 * len(f.covered) >= 4 * len(found[0].covered)]
    if any(f not in proven for f in found) and (
            len(found) > 1 or len(found[0].covered) < max(ALIGN_SURE_MIN, size * ALIGN_ALONE_PERCENT / 100)):
        return Alignment()  # ohne vergleichbare Öffnungen genügt nur eine einzige, fast vollständige Lage
    best = len(found[0].covered) if found else 0
    return Alignment(tuple(found[:MAX_FITS]), len(found) <= MAX_FITS and best >= ALIGN_SURE_MIN
                     and 100 * best >= ALIGN_SURE_PERCENT * size and all(f in proven for f in found))
