"""Fehler, Zugriff auf das Modell und kleine Rechenhilfen."""

from __future__ import annotations

from math import hypot

from immo_model import Building, Level, Space, Wall

XYf = tuple[float, float]
#: Wandflucht: ein Punkt darauf und die Richtung vom Knoten weg
Line = tuple[XYf, XYf]

#: Sinus, unter dem zwei Wände als fluchtend gelten (rund 3 Grad)
STRAIGHT = 0.05
#: Aussenspitze höchstens so viele Wanddicken lang
SPIKE = 2.0
#: Näher beieinander liegende Eckpunkte sind einer
MARGIN_MM = 1.0


class NotCalibrated(ValueError):
    """Die Etage hat keinen Massstab; metrische Ausgaben sind gesperrt."""


class UnknownElement(LookupError):
    """Etage oder Raum gibt es in diesem Stand nicht."""


def get_level(building: Building, level_id: str) -> Level:
    for level in building.levels:
        if level.id == level_id:
            return level
    raise UnknownElement("Etage unbekannt")


def get_space(building: Building, space_id: str) -> tuple[Level, Space]:
    for level in building.levels:
        for space in level.spaces:
            if space.id == space_id:
                return level, space
    raise UnknownElement("Raum unbekannt")


def is_calibrated(level: Level) -> bool:
    return level.scale_status.value == "calibrated"


def faces(wall: Wall) -> tuple[float, float]:
    """Lage der rechten und linken Wandfläche quer zur Achse, links positiv."""
    t = float(wall.thickness.value)
    return {"center": (-t / 2, t / 2), "left": (0.0, t), "right": (-t, 0.0)}[wall.alignment.value]


def _foot(node: XYf, line: Line) -> XYf:
    (x, y), (dx, dy) = line
    along = (node[0] - x) * dx + (node[1] - y) * dy
    return x + along * dx, y + along * dy


def crossing(node: XYf, a: Line, b: Line, limit: float = STRAIGHT) -> tuple[XYf, float, float] | None:
    """Schnittpunkt zweier Wandfluchten und sein Abstand vom Knoten entlang beider Wände. None: fluchtend."""
    (ax, ay), (bx, by) = a[1], b[1]
    cross = ax * by - ay * bx
    if abs(cross) < limit:
        return None
    fa, fb = _foot(node, a), _foot(node, b)
    dx, dy = fb[0] - fa[0], fb[1] - fa[1]
    along_a, along_b = (dx * by - dy * bx) / cross, (dx * ay - dy * ax) / cross
    return (fa[0] + along_a * ax, fa[1] + along_a * ay), along_a, along_b


def is_step(node: XYf, a: Line, b: Line) -> bool:
    """Treffen die Fluchten bei kleinem Knick erst weit neben dem Knoten zusammen (verschiedene Dicke oder Lage)?
    Dann endet jede Wand an der Winkelhalbierenden und es bleibt ein Absatz."""
    if a[1][0] * b[1][0] + a[1][1] * b[1][1] >= 0:
        return False
    found = crossing(node, a, b)
    if found is None:
        return True
    feet = _foot(node, a), _foot(node, b)
    reach = max(hypot(f[0] - node[0], f[1] - node[1]) for f in feet)
    return max(abs(found[1]), abs(found[2])) > reach + MARGIN_MM


def step(node: XYf, a: Line, b: Line) -> tuple[XYf, XYf]:
    """Enden beider Fluchten auf der Winkelhalbierenden durch den Knoten."""
    wx, wy = b[1][1] - a[1][1], a[1][0] - b[1][0]

    def cut(line: Line) -> XYf:
        (x, y), (dx, dy) = line
        r = ((x - node[0]) * dy - (y - node[1]) * dx) / (wx * dy - wy * dx)
        return node[0] + r * wx, node[1] + r * wy

    p, q = cut(a), cut(b)
    return (p, p) if hypot(p[0] - q[0], p[1] - q[1]) < MARGIN_MM else (p, q)


def spike_tip(node: XYf, a: Line, b: Line, reach: float) -> XYf:
    """Gekappte Aussenspitze zweier spitz zusammenlaufender Wände."""
    dx, dy = -(a[1][0] + b[1][0]), -(a[1][1] + b[1][1])
    size = hypot(dx, dy)
    return node[0] + dx / size * reach, node[1] + dy / size * reach
