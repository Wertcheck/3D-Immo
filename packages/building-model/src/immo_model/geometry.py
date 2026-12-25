"""Exakte Geometrie auf Ganzzahlen."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import combinations
from math import isqrt

XY = tuple[int, int]
Ring = Sequence[XY]
Region = Sequence[Ring]
"""Aussenring zuerst, danach Löcher."""


def cross(o: XY, a: XY, b: XY) -> int:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def dist2(a: XY, b: XY) -> int:
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2


def on_segment(p: XY, a: XY, b: XY) -> bool:
    return (
        cross(a, b, p) == 0
        and min(a[0], b[0]) <= p[0] <= max(a[0], b[0])
        and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])
    )


def segments_intersect(a: XY, b: XY, c: XY, d: XY) -> bool:
    """Wahr auch bei Berührung und kollinearer Überlappung."""
    d1, d2 = cross(c, d, a), cross(c, d, b)
    d3, d4 = cross(a, b, c), cross(a, b, d)
    if d1 * d2 < 0 and d3 * d4 < 0:
        return True
    return on_segment(a, c, d) or on_segment(b, c, d) or on_segment(c, a, b) or on_segment(d, a, b)


def edges(ring: Ring) -> list[tuple[XY, XY]]:
    return [(ring[i], ring[(i + 1) % len(ring)]) for i in range(len(ring))]


def twice_area(ring: Ring) -> int:
    """Doppelte vorzeichenbehaftete Fläche; positiv gegen den Uhrzeigersinn."""
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in edges(ring))


def is_simple(ring: Ring) -> bool:
    if len(ring) < 3 or len(set(ring)) != len(ring) or twice_area(ring) == 0:
        return False
    es = edges(ring)
    n = len(es)
    for i, j in combinations(range(n), 2):
        (a, b), (c, d) = es[i], es[j]
        if j == i + 1:  # gemeinsamer Punkt b == c
            if on_segment(d, a, b) or on_segment(a, c, d):
                return False
        elif i == 0 and j == n - 1:  # gemeinsamer Punkt a == d
            if on_segment(c, a, b) or on_segment(b, c, d):
                return False
        elif segments_intersect(a, b, c, d):
            return False
    return True


def strictly_inside(p: XY, ring: Ring) -> bool:
    inside = False
    for a, b in edges(ring):
        if on_segment(p, a, b):
            return False
        if (a[1] > p[1]) != (b[1] > p[1]):
            # p liegt links der Kante
            if (cross(a, b, p) > 0) == (b[1] > a[1]):
                inside = not inside
    return inside


def rings_touch(a: Ring, b: Ring) -> bool:
    return any(segments_intersect(p, q, r, s) for p, q in edges(a) for r, s in edges(b))


def _bbox(points: Ring) -> tuple[int, int, int, int]:
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _oriented(region: Region) -> list[tuple[XY, XY]]:
    """Kanten in doppelten Koordinaten, das Innere liegt links."""
    out: list[tuple[XY, XY]] = []
    for number, ring in enumerate(region):
        doubled = [(2 * x, 2 * y) for x, y in ring]
        if (twice_area(ring) > 0) != (number == 0):
            doubled.reverse()
        out += edges(doubled)
    return out


def _contains(es: list[tuple[XY, XY]], p: XY) -> bool:
    """Gerade-ungerade-Regel; p liegt nicht auf dem Rand."""
    inside = False
    for a, b in es:
        if (a[1] > p[1]) != (b[1] > p[1]) and (cross(a, b, p) > 0) == (b[1] > a[1]):
            inside = not inside
    return inside


def _edge_enters(one: list[tuple[XY, XY]], other: list[tuple[XY, XY]]) -> bool:
    """Liegt ein Randstück von `one` im Inneren von `other` oder deckt es sich gleichsinnig?

    Setzt voraus, dass sich keine Kanten echt kreuzen.
    """
    corners = [a for a, _ in other]
    known = set(other)
    for a, b in one:
        # gemeinsame ganze Kante (Regelfall zwischen Nachbarräumen): ohne Suche entscheidbar
        if (a, b) in known:
            return True
        if (b, a) in known:
            continue
        dx, dy = b[0] - a[0], b[1] - a[1]
        low_x, high_x = min(a[0], b[0]), max(a[0], b[0])
        low_y, high_y = min(a[1], b[1]), max(a[1], b[1])
        cuts = sorted(
            ((c[0] - a[0]) * dx + (c[1] - a[1]) * dy, c)
            for c in corners
            if low_x <= c[0] <= high_x and low_y <= c[1] <= high_y
            and c != a and c != b and cross(a, b, c) == 0
        )
        chain = [a, *(c for _, c in cuts), b]
        for p, q in zip(chain, chain[1:]):
            # doppelte Koordinaten: die Mitte ist ganzzahlig
            mid = ((p[0] + q[0]) // 2, (p[1] + q[1]) // 2)
            shared = next((e for e in other if on_segment(mid, *e)), None)
            if shared is not None:
                if (shared[1][0] - shared[0][0]) * dx + (shared[1][1] - shared[0][1]) * dy > 0:
                    return True
            elif _contains(other, mid):
                return True
    return False


Prepared = tuple[tuple[int, int, int, int], list[tuple[XY, XY]]]


def prepare(region: Region) -> Prepared:
    """Einmal je Gebiet statt je Paar."""
    return _bbox(region[0]), _oriented(region)


def regions_overlap(first: Region, second: Region) -> bool:
    """Haben die offenen Inneren gemeinsame Fläche? Gemeinsame Ränder zählen nicht.

    Exakt, nur Ganzzahlen: echte Kantenkreuzung, sonst Randstücke im anderen Gebiet.
    """
    return prepared_overlap(prepare(first), prepare(second))


def prepared_overlap(first: Prepared, second: Prepared) -> bool:
    (one, ea), (two, eb) = first, second
    if one[2] <= two[0] or two[2] <= one[0] or one[3] <= two[1] or two[3] <= one[1]:
        return False
    for a, b in ea:
        low_x, high_x = min(a[0], b[0]), max(a[0], b[0])
        low_y, high_y = min(a[1], b[1]), max(a[1], b[1])
        for c, d in eb:
            if (max(c[0], d[0]) < low_x or min(c[0], d[0]) > high_x
                    or max(c[1], d[1]) < low_y or min(c[1], d[1]) > high_y):
                continue
            if cross(c, d, a) * cross(c, d, b) < 0 and cross(a, b, c) * cross(a, b, d) < 0:
                return True
    return _edge_enters(ea, eb) or _edge_enters(eb, ea)


def le_root(a: int, b: int, square: int) -> bool:
    """a <= b * sqrt(square), exakt."""
    if b >= 0:
        return a <= 0 or a * a <= b * b * square
    return a < 0 and a * a >= b * b * square


def scale_round(value: int, numerator: int, denom2: int) -> int:
    """value * numerator / sqrt(denom2), kaufmännisch gerundet (vom Betrag weg), exakt."""
    four = 4 * (value * numerator) ** 2
    # grösstes k mit (2k-1)² * denom2 <= four
    k = (isqrt(four // denom2) + 1) // 2
    while (2 * k + 1) ** 2 * denom2 <= four:
        k += 1
    while k > 0 and (2 * k - 1) ** 2 * denom2 > four:
        k -= 1
    return -k if value < 0 else k
