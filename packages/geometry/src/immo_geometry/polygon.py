"""Dreieckszerlegung einfacher Polygone mit Löchern, exakt auf Ganzzahlen."""

from __future__ import annotations

from immo_model.geometry import XY, Region, cross, dist2, edges, segments_intersect, twice_area

Triangle2 = tuple[XY, XY, XY]


def _in_cone(before: XY, at: XY, after: XY, p: XY) -> bool:
    """Liegt p von der Ecke `at` aus im Inneren (links des Umlaufs)?"""
    if cross(before, at, after) > 0:
        return cross(at, p, before) > 0 and cross(p, at, after) > 0
    return not (cross(at, p, after) >= 0 and cross(p, at, before) >= 0)


def _bridge(ring: list[XY], hole: list[XY], others: list[list[XY]]) -> list[XY]:
    """Verbindet ein Loch über einen Schnitt mit dem Aussenring."""
    start = max(range(len(hole)), key=lambda k: hole[k])
    p = hole[start]
    walls = [e for r in (ring, hole, *others) for e in edges(r)]
    for k in sorted(range(len(ring)), key=lambda k: (dist2(p, ring[k]), k)):
        q = ring[k]
        if _in_cone(ring[k - 1], q, ring[(k + 1) % len(ring)], p) and not any(
                p not in e and q not in e and segments_intersect(p, q, *e) for e in walls) and not any(
                v != p and v != q and cross(p, q, v) == 0 and segments_intersect(p, q, v, v)
                for r in (ring, hole, *others) for v in r):
            return [*ring[:k + 1], *hole[start:], *hole[:start + 1], *ring[k:]]
    raise ValueError("Loch lässt sich nicht verbinden")  # bei gültigen Gebieten nicht erreichbar


def _is_ear(ring: list[XY], k: int, strict: bool) -> bool:
    a, b, c = ring[k - 1], ring[k], ring[(k + 1) % len(ring)]
    if cross(a, b, c) <= 0:
        return False
    limit = 0 if strict else 1
    return not any(p not in (a, b, c) and cross(a, b, p) >= limit and cross(b, c, p) >= limit
                   and cross(c, a, p) >= limit for p in ring)


def triangulate(region: Region) -> list[Triangle2]:
    """Dreiecke gegen den Uhrzeigersinn; jede Ecke wird benutzt, damit Seitenflächen anschliessen."""
    if not region:
        return []
    rings = [list(r) if (twice_area(r) > 0) == (n == 0) else list(r)[::-1] for n, r in enumerate(region)]
    ring, holes = rings[0], sorted(rings[1:], key=lambda r: max(r), reverse=True)
    while holes:
        hole = holes.pop(0)
        ring = _bridge(ring, hole, holes)
    out: list[Triangle2] = []
    while len(ring) >= 3:
        k = next((k for strict in (True, False) for k in range(len(ring)) if _is_ear(ring, k, strict)), None)
        if k is None:
            break  # nur noch Punkte ohne Fläche
        out.append((ring[k - 1], ring[k], ring[(k + 1) % len(ring)]))
        del ring[k]
    return out
