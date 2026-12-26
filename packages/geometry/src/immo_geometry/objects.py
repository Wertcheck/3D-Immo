"""Neutrale Einrichtungsobjekte aus wenigen einfachen Körpern. Keine Produktabbildungen."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from math import cos, isfinite, pi, radians, sin

from .mesh import Triangle

#: sRGB, je 0 bis 255
RGB = tuple[int, int, int]
ROUND_SIDES = 16


@dataclass(frozen=True)
class _Solid:
    """Körper in Anteilen des Objektquaders: x links-rechts, y vorn (0) nach hinten (1), z unten nach oben."""

    x0: float
    x1: float
    y0: float
    y1: float
    z0: float
    z1: float
    shade: float = 1.0
    """Helligkeit gegenüber der Objektfarbe."""
    round: bool = False


def _legs(top: float, w: float = 0.06, d: float = 0.08) -> tuple[_Solid, ...]:
    return tuple(_Solid(x, x + w, y, y + d, 0, top, 0.7) for x in (0.02, 0.98 - w) for y in (0.02, 0.98 - d))


def _seat(arm: float) -> tuple[_Solid, ...]:
    return (_Solid(arm, 1 - arm, 0, 0.75, 0.08, 0.5), _Solid(0, 1, 0.75, 1, 0.08, 1, 0.9),
            _Solid(0, arm, 0, 0.75, 0.08, 0.7, 0.9), _Solid(1 - arm, 1, 0, 0.75, 0.08, 0.7, 0.9))


def _frame(inner: float) -> tuple[_Solid, ...]:
    return _Solid(0, 1, 0.2, 1, 0, 1, 0.6), _Solid(0.05, 0.95, 0, 0.2, 0.05, 0.95, inner)


BOX = (_Solid(0, 1, 0, 1, 0, 1),)
SHAPES: dict[str, tuple[_Solid, ...]] = {
    "box": BOX,
    "rug": BOX,
    "sofa": _seat(0.1),
    "armchair": _seat(0.2),
    "bed": (_Solid(0, 1, 0, 0.96, 0.1, 0.55), _Solid(0, 1, 0.96, 1, 0, 1, 0.7),
            _Solid(0.06, 0.46, 0.76, 0.94, 0.55, 0.68, 1.2), _Solid(0.54, 0.94, 0.76, 0.94, 0.55, 0.68, 1.2)),
    "table": (_Solid(0, 1, 0, 1, 0.94, 1), *_legs(0.94)),
    "desk": (_Solid(0, 1, 0, 1, 0.94, 1), *_legs(0.94)),
    "chair": (_Solid(0, 1, 0, 0.9, 0.46, 0.52), *_legs(0.46), _Solid(0, 1, 0.9, 1, 0.46, 1, 0.9)),
    "stool": (_Solid(0, 1, 0, 1, 0.88, 1, 1, True), *_legs(0.88, 0.1, 0.1)),
    "bench": (_Solid(0, 1, 0, 1, 0.85, 1), _Solid(0.04, 0.1, 0.05, 0.95, 0, 0.85, 0.8),
              _Solid(0.9, 0.96, 0.05, 0.95, 0, 0.85, 0.8)),
    "shelf": (_Solid(0, 0.03, 0, 1, 0, 1), _Solid(0.97, 1, 0, 1, 0, 1), _Solid(0.03, 0.97, 0.95, 1, 0, 1, 0.85),
              *(_Solid(0.03, 0.97, 0, 0.95, z, z + 0.02) for z in (0, 0.245, 0.49, 0.735, 0.98))),
    "cabinet": (_Solid(0, 1, 0.05, 1, 0, 1, 0.8), _Solid(0.01, 0.495, 0, 0.05, 0.02, 0.98),
                _Solid(0.505, 0.99, 0, 0.05, 0.02, 0.98)),
    "tv": (_Solid(0, 1, 0.35, 0.65, 0.1, 1), _Solid(0.25, 0.75, 0, 1, 0, 0.03, 0.8),
           _Solid(0.45, 0.55, 0.4, 0.6, 0.03, 0.1, 0.8)),
    "lamp": (_Solid(0.2, 0.8, 0.2, 0.8, 0, 0.03, 0.6, True), _Solid(0.47, 0.53, 0.47, 0.53, 0.03, 0.78, 0.6, True),
             _Solid(0, 1, 0, 1, 0.78, 1, 1.15, True)),
    "plant": (_Solid(0.25, 0.75, 0.25, 0.75, 0, 0.25, 0.6, True), _Solid(0.1, 0.9, 0.1, 0.9, 0.25, 0.7, 0.9, True),
              _Solid(0, 1, 0, 1, 0.45, 0.85, 1, True), _Solid(0.2, 0.8, 0.2, 0.8, 0.85, 1, 1.1, True)),
    "mirror": _frame(1.2),
    "picture": _frame(1.0),
    "sink": (_Solid(0, 1, 0, 1, 0, 0.92), _Solid(0, 1, 0.8, 1, 0.92, 1), _Solid(0, 1, 0, 0.1, 0.92, 1),
             _Solid(0, 0.1, 0.1, 0.8, 0.92, 1), _Solid(0.9, 1, 0.1, 0.8, 0.92, 1),
             _Solid(0.1, 0.9, 0.1, 0.8, 0.92, 0.94, 0.8)),
    "toilet": (_Solid(0, 1, 0.75, 1, 0.3, 1), _Solid(0.25, 0.75, 0.2, 0.75, 0, 0.4, 0.95),
               _Solid(0.05, 0.95, 0, 0.75, 0.4, 0.55, 1, True)),
    "tub": (_Solid(0, 1, 0, 1, 0, 0.3), _Solid(0, 1, 0, 0.1, 0.3, 1), _Solid(0, 1, 0.9, 1, 0.3, 1),
            _Solid(0, 0.06, 0.1, 0.9, 0.3, 1), _Solid(0.94, 1, 0.1, 0.9, 0.3, 1)),
    "shower": (_Solid(0, 1, 0, 1, 0, 0.04), _Solid(0.47, 0.53, 0.95, 1, 0.04, 1, 0.6),
               _Solid(0.35, 0.65, 0.55, 0.95, 0.97, 1, 0.6)),
    "stove": (_Solid(0, 1, 0.04, 1, 0, 0.98), _Solid(0.06, 0.94, 0, 0.04, 0.12, 0.75, 0.5),
              *(_Solid(x, x + 0.32, y, y + 0.32, 0.98, 1, 0.4, True) for x in (0.12, 0.56) for y in (0.14, 0.58))),
    "fridge": (_Solid(0, 1, 0.06, 1, 0, 1, 0.85), _Solid(0, 1, 0, 0.06, 0.01, 0.34), _Solid(0, 1, 0, 0.06, 0.35, 0.99)),
    "washer": (_Solid(0, 1, 0.04, 1, 0, 1), _Solid(0.22, 0.78, 0, 0.04, 0.2, 0.7, 0.5)),
    "hood": (_Solid(0, 1, 0, 1, 0, 0.2), _Solid(0.35, 0.65, 0.5, 1, 0.2, 1, 0.9)),
}


def checked(color: RGB) -> RGB:
    if len(color) != 3 or not all(isinstance(v, int) and 0 <= v <= 255 for v in color):
        raise ValueError("Farbe braucht drei Werte von 0 bis 255")
    r, g, b = color
    return r, g, b


@dataclass(frozen=True)
class ObjectBox:
    """Neutrales Einrichtungsobjekt in Gebäudekoordinaten (mm, Z oben).

    `x`, `y`: Mitte der Grundfläche, `z`: Unterkante über Gebäudenull. `width` liegt entlang der eigenen x-, `depth`
    entlang der eigenen y-Achse; bei 0 Grad zeigt die Vorderseite nach -Y, gedreht wird gegen den Uhrzeigersinn.
    Unbekannte Formen werden als Quader dargestellt.
    """

    x: float
    y: float
    z: float
    width: float
    depth: float
    height: float
    rotation_deg: float = 0.0
    color: RGB = (150, 160, 170)
    shape: str = "box"

    def __post_init__(self) -> None:
        if not all(isfinite(v) for v in (self.x, self.y, self.z, self.width, self.depth, self.height,
                                         self.rotation_deg)) or min(self.width, self.depth, self.height) <= 0:
            raise ValueError("Objekt braucht endliche Lage und positive Masse")
        checked(self.color)

    def solids(self) -> Iterator[tuple[RGB, list[Triangle]]]:
        """Je Körper Farbe und geschlossenes Netz."""
        for s in SHAPES.get(self.shape, BOX):
            r, g, b = (min(255, round(v * s.shade)) for v in self.color)
            yield (r, g, b), self._triangles(s)

    def _triangles(self, s: _Solid) -> list[Triangle]:
        if s.round:
            ring = [((1 + cos(2 * pi * k / ROUND_SIDES)) / 2, (1 + sin(2 * pi * k / ROUND_SIDES)) / 2)
                    for k in range(ROUND_SIDES)]
        else:
            ring = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
        cos_a, sin_a = cos(radians(self.rotation_deg)), sin(radians(self.rotation_deg))
        points = []
        for u, v in ring:
            a = (s.x0 + u * (s.x1 - s.x0) - 0.5) * self.width
            b = (s.y0 + v * (s.y1 - s.y0) - 0.5) * self.depth
            points.append((round(self.x + cos_a * a - sin_a * b, 3), round(self.y + sin_a * a + cos_a * b, 3)))
        low, high = self.z + s.z0 * self.height, self.z + s.z1 * self.height
        out: list[Triangle] = []
        for p, q in zip(points[1:], points[2:]):
            out += [((*points[0], low), (*q, low), (*p, low)), ((*points[0], high), (*p, high), (*q, high))]
        for p, q in zip(points, (*points[1:], points[0])):
            out += [((*p, low), (*q, low), (*q, high)), ((*p, low), (*q, high), (*p, high))]
        return out
