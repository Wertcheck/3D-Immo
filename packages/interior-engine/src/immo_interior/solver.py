"""Übersetzt Anker in Koordinaten. Reihenfolge der Kandidaten ist fest, das Ergebnis also reproduzierbar."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from itertools import islice
from math import atan2, ceil, cos, degrees, radians

from . import limits as lim
from .catalog import CatalogItem
from .model import Anchor, BesideAnchor, CenterAnchor, FurnitureParams, OnAnchor, Pose, WallAnchor
from .room import UNIT, Body, Face, Room, sizes, turn

STEP_MM = 50


def base_height(room: Room, item: CatalogItem, height: int) -> int:
    return {"floor": 0, "wall": item.mount_height, "ceiling": max(0, room.height - height)}[item.mount]


def poses(room: Room, item: CatalogItem, params: FurnitureParams | None, anchor: Anchor,
          bodies: Mapping[str, Body]) -> Iterator[Pose]:
    """Mögliche Lagen, beste zuerst; ob sie zulässig sind, prüft die Regel-Engine."""
    w, d, h = sizes(item, params)
    z = base_height(room, item, h)
    match anchor:
        case WallAnchor():
            found = _wall(room, anchor, w, d, z, bodies)
        case CenterAnchor():
            found = _center(room, z)
        case BesideAnchor():
            found = _beside(anchor, item, w, d, z, bodies)
        case OnAnchor():
            found = _on(anchor, item, d, z, bodies)
    return islice(found, lim.MAX_CANDIDATES)


def _pose(x: float, y: float, z: int, rotation: float) -> Pose:
    return Pose(x=round(x), y=round(y), z=z, rotation_deg=round(rotation % 360, 1) % 360)


def _rotation(face: Face) -> float:
    """Rücken zur Wand."""
    dx, dy = face.direction
    return round(degrees(atan2(dy, dx)) + 180, 1) % 360


def _wall(room: Room, anchor: WallAnchor, w: int, d: int, z: int, bodies: Mapping[str, Body]) -> Iterator[Pose]:
    faces = [f for f in room.faces if anchor.wall_id in (None, f.wall_id) and anchor.side in (None, f.side)
             and f.length >= w]
    target = bodies.get(anchor.opposite_to) if anchor.opposite_to else None

    def rank(face: Face) -> tuple[int, float]:
        # gegenüber: Rücken zeigt in Blickrichtung des Ziels
        turned = cos(radians(_rotation(face) - target.pose.rotation_deg)) if target else 0.0
        return round(10 * turned), -face.length

    for face in sorted(faces, key=rank):
        n, (dx, dy), (x, y) = face.length, face.direction, face.start
        low, high = w / 2, n - w / 2
        middle = n / 2
        if target:  # auf Höhe des Ziels
            middle = min(high, max(low, (target.pose.x - x) * dx + (target.pose.y - y) * dy))
        step = max(STEP_MM, ceil((high - low) / 80))
        spots = {low + step * k for k in range(int((high - low) // step) + 1)} | {high, middle}

        def order(t: float) -> float:
            return {"center": abs(t - middle), "left": high - t, "right": t - low,
                    "corner": min(high - t, t - low)}[anchor.align]

        straight = dx == 0 or dy == 0
        # schräge Wände: Luft für Rundung auf mm und Zehntelgrad
        away = ceil(face.inset + d / 2) + (0 if straight else 10)
        for t in sorted(spots, key=lambda t: (order(t), t)):
            yield _pose(x + dx * t - dy * away, y + dy * t + dx * away, z, _rotation(face))


def _center(room: Room, z: int) -> Iterator[Pose]:
    x0, y0, x1, y1 = (v // UNIT for v in room.box)
    ring = room.rings[0]
    cx, cy = sum(p[0] for p in ring) // len(ring), sum(p[1] for p in ring) // len(ring)
    if len(ring) == 4 or not room.contains((cx, cy)):
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    longest = max(room.faces, key=lambda f: f.length)
    grid = [(x0 + (x1 - x0) * i // 17, y0 + (y1 - y0) * j // 17) for i in range(1, 17) for j in range(1, 17)]
    for x, y in sorted([(cx, cy), *grid], key=lambda p: ((p[0] - cx) ** 2 + (p[1] - cy) ** 2, p)):
        if room.contains((x, y)):
            for extra in (0, 90):
                yield _pose(x, y, z, _rotation(longest) + extra)


def _beside(anchor: BesideAnchor, item: CatalogItem, w: int, d: int, z: int,
            bodies: Mapping[str, Body]) -> Iterator[Pose]:
    t = bodies.get(anchor.target)
    if t is None:
        return
    lateral = anchor.side in ("left", "right")
    sign = 1 if anchor.side in ("right", "behind") else -1
    spin = {"front": 180, "behind": 0, "left": 90, "right": 270}[anchor.side] if anchor.facing else 0
    # Ausdehnung in Richtung des Ziels
    reach = d if anchor.facing or not lateral else w
    base = (t.width if lateral else t.depth) / 2 + reach / 2
    shift = (t.depth if lateral else t.width) * anchor.shift_percent / 100
    inward: list[int] = []
    if anchor.tuck and anchor.facing and item.seat and t.item.underside:
        inward = [-p for p in range(d - item.seat.back, 0, -STEP_MM)]
        # zwischen den Beinen bleiben
        room = max(0.0, ((t.depth if lateral else t.width) - w) / 2 - t.item.underside.leg)
        shift = min(room, max(-room, shift))
    c, s = turn(t.pose.rotation_deg)
    straight = t.pose.rotation_deg % 90 == 0
    for extra in (*inward, 0, 50, 100, 200, 300):
        away = sign * (ceil(base) + anchor.gap + extra + (0 if straight else 5))
        # seitlich stehende Objekte schliessen hinten mit dem Ziel ab
        aligned = t.depth / 2 - d / 2 + (0 if straight else -1) if lateral and not anchor.facing else 0
        u, v = (away, int(aligned + shift)) if lateral else (shift, away)
        yield _pose(t.pose.x + c * u - s * v, t.pose.y + s * u + c * v, z, t.pose.rotation_deg + spin)


def _on(anchor: OnAnchor, item: CatalogItem, d: int, z: int, bodies: Mapping[str, Body]) -> Iterator[Pose]:
    t = bodies.get(anchor.target)
    if t is None:
        return
    back = 0.0
    if item.mount == "floor" and not item.flat:
        z = t.top
    elif item.mount == "wall":  # hinten bündig, über dem Ziel
        z, back = max(z, t.top), (t.depth - d) // 2
    c, s = turn(t.pose.rotation_deg)
    yield _pose(t.pose.x - s * back, t.pose.y + c * back, z, t.pose.rotation_deg)
    if item.flat:
        yield _pose(t.pose.x, t.pose.y, z, t.pose.rotation_deg + 90)
