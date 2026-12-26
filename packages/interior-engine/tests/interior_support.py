"""Testgrundrisse und ein unabhängiger Prüfer, der keine Geometrie der Engine benutzt."""

from math import cos, hypot, radians, sin
from typing import Any

from immo_interior import Variant, catalog, new_variant
from immo_model import Building, FixedElement, Meta, Point, Sourced, replace
from immo_model.model import FixedKind, Hinge, Mm, NonNegMm, OpeningKind, Outline, PosMm
from support import level, meta, node, opening, space, wall

ITEMS = {i.id: i for i in (*catalog().items, *catalog().lights)}


def ring_room(points: list[tuple[int, int]], openings: tuple[Any, ...] = (), scale: str = "calibrated",
              fixed: tuple[Any, ...] = ()) -> Building:
    """Ein Raum s1 aus Punkten gegen den Uhrzeigersinn; Wand wi läuft von Punkt i zu i+1."""
    n = len(points)
    lv = replace(
        level(scale=scale), nodes=tuple(node(f"n{i}", *p) for i, p in enumerate(points)),
        walls=tuple(wall(f"w{i}", f"n{i}", f"n{(i + 1) % n}") for i in range(n)), openings=openings,
        fixed_elements=fixed, spaces=(space("s1", [(f"w{i}", f"n{i}", f"n{(i + 1) % n}") for i in range(n)]),))
    return Building(id="b1", name="Haus", levels=(lv,))


def rectangle(w: int = 5000, d: int = 4000, *openings: Any, **more: Any) -> Building:
    return ring_room([(0, 0), (w, 0), (w, d), (0, d)], openings, **more)


def door(name: str, host: str, offset: int, width: int = 900, hinge: str | None = None, kind: str = "door",
         sill: int = 0, height: int = 2000) -> Any:
    m = meta()
    changes: dict[str, Any] = {
        "kind": Sourced[OpeningKind].model_validate({"value": kind, **m}),
        "sill_height": Sourced[NonNegMm](value=sill, **m), "height": Sourced[PosMm](value=height, **m)}
    if hinge:
        changes["hinge"] = Sourced[Hinge].model_validate({"value": hinge, **m})
    return replace(opening(name, host, offset, width), **changes)


def block(name: str, x0: int, y0: int, x1: int, y1: int, kind: str = "column", base: int = 0, height: int = 2500) -> Any:
    m = meta()
    corners = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
    return FixedElement(
        id=name, existence=Meta(**m), kind=Sourced[FixedKind].model_validate({"value": kind, **m}),
        outline=Sourced[Outline](value=tuple(Point(x=x, y=y) for x, y in corners), **m),
        height=Sourced[PosMm](value=height, **m), base_height=Sourced[Mm](value=base, **m))


def fresh(building: Building) -> Variant:
    return new_variant("v1", "Entwurf", building, "rev_1")


# --- unabhängiger Prüfer: Gleitkomma, trennende Achsen, Punktproben ---

Quad = list[tuple[float, float]]


def quad(o: Any) -> Quad:
    item = ITEMS[o.item_id]
    params = getattr(o, "params", None)
    w = (params and params.width) or item.width.default
    d = (params and params.depth) or item.depth.default
    c, s = cos(radians(o.pose.rotation_deg)), sin(radians(o.pose.rotation_deg))
    return [(o.pose.x + c * u - s * v, o.pose.y + s * u + c * v)
            for u, v in ((-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2))]


def depth(a: Quad, b: Quad) -> float:
    """Eindringtiefe zweier konvexer Vielecke; <= 0 heisst getrennt."""
    best = float("inf")
    for ring in (a, b):
        for i, p in enumerate(ring):
            q = ring[(i + 1) % len(ring)]
            n = hypot(q[0] - p[0], q[1] - p[1])
            nx, ny = (q[1] - p[1]) / n, (p[0] - q[0]) / n
            pa, pb = [x * nx + y * ny for x, y in a], [x * nx + y * ny for x, y in b]
            best = min(best, min(max(pa), max(pb)) - max(min(pa), min(pb)))
    return best


def tucked(seat: Any, table: Any) -> bool:
    """Sitz unter der Platte, Lehne davor, keine Berührung der Eckbeine; Werte unabhängig notiert."""
    plates = {"dining-table": (60, 80), "kids-table": (30, 50), "desk": (40, 60)}
    item, under = ITEMS[seat.item_id], plates.get(ITEMS[table.item_id].family)
    if under is None or item.shape not in ("chair", "stool"):
        return False
    plate, leg = under
    size = heights(seat)[1] - heights(seat)[0]
    sit, back = {"dining-chair": (460, 60), "office-chair": (650, 120)}.get(item.family, (item.height.default, 0))
    if seat.pose.z + sit * size / item.height.default > heights(table)[1] - plate:
        return False
    a, b, c, d = quad(seat)
    n = hypot(d[0] - a[0], d[1] - a[1])
    ux, uy = (d[0] - a[0]) / n, (d[1] - a[1]) / n
    if back and depth([(c[0] - ux * back, c[1] - uy * back), c, d, (d[0] - ux * back, d[1] - uy * back)],
                      quad(table)) > 1:
        return False
    corners = quad(table)
    for i, p in enumerate(corners):
        q, r = corners[(i + 1) % 4], corners[i - 1]
        e = [((v[0] - p[0]) * leg / hypot(v[0] - p[0], v[1] - p[1]), (v[1] - p[1]) * leg / hypot(v[0] - p[0], v[1] - p[1]))
             for v in (q, r)]
        foot = [p, (p[0] + e[0][0], p[1] + e[0][1]), (p[0] + e[0][0] + e[1][0], p[1] + e[0][1] + e[1][1]),
                (p[0] + e[1][0], p[1] + e[1][1])]
        if depth(foot, [a, b, c, d]) > 1:
            return False
    return True


def heights(o: Any) -> tuple[int, int]:
    params = getattr(o, "params", None)
    return o.pose.z, o.pose.z + ((params and params.height) or ITEMS[o.item_id].height.default)


def inside(p: tuple[float, float], ring: list[tuple[int, int]]) -> bool:
    out = False
    for i, a in enumerate(ring):
        b = ring[(i + 1) % len(ring)]
        if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1]):
            out = not out
    return out


def edge_distance(p: tuple[float, float], ring: list[tuple[int, int]]) -> float:
    best = float("inf")
    for i, a in enumerate(ring):
        b = ring[(i + 1) % len(ring)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        t = min(1.0, max(0.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
        best = min(best, hypot(a[0] + t * dx - p[0], a[1] + t * dy - p[1]))
    return best


def oracle(variant: Variant, rings: dict[str, list[tuple[int, int]]], swings: list[Quad], half_wall: int = 100,
           blocks: tuple[Quad, ...] = ()) -> list[str]:
    """Verstösse über 1 mm. `swings` als Vielecke (Türen bis 2000 mm Höhe), `blocks` raumhoch."""
    out = []
    for space_id, design in variant.rooms.items():
        ring = rings[space_id]
        objects = design.objects()
        for i, o in enumerate(objects):
            shape, (low, high) = quad(o), heights(o)
            samples = [(p[0] + (q[0] - p[0]) * k / 40, p[1] + (q[1] - p[1]) * k / 40)
                       for p, q in zip(shape, shape[1:] + shape[:1]) for k in range(40)]
            if any(not inside(p, ring) or edge_distance(p, ring) < half_wall - 1 for p in samples):
                out.append(f"{o.id} nicht im Raum")
            if low < 0 or high > 2500:
                out.append(f"{o.id} zu hoch")
            out += [f"{o.id} im Türschwenk" for s in swings if low < 2000 and depth(shape, s) > 1]
            out += [f"{o.id} im Einbau" for s in blocks if depth(shape, s) > 1]
            for other in objects[i + 1:]:
                flat = ITEMS[o.item_id].shape == "rug", ITEMS[other.item_id].shape == "rug"
                a, b = heights(o), heights(other)
                if flat[0] == flat[1] and a[0] < b[1] and b[0] < a[1] and depth(shape, quad(other)) > 1 and not (
                        tucked(o, other) or tucked(other, o)):
                    out.append(f"{o.id} in {other.id}")
    return out
