#!/usr/bin/env python3
"""Gemeinsame Referenz für die Ableitungen in Python und TypeScript (ADR-0016).

    python apps/web/tools/reference.py           schreibt apps/web/test/reference.json neu
    python apps/web/tools/reference.py --check   scheitert, wenn die Datei nicht mehr zu packages/ passt

Massgeblich ist packages/geometry. `test/reference.test.ts` prüft die Browserfassung gegen dieselbe Datei.
"""

from __future__ import annotations

import json
import sys
from math import cos, radians, sin
from pathlib import Path
from random import Random
from typing import Any

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / f"packages/{name}/src") for name in ("building-model", "geometry", "interior-engine")]

from immo_geometry.spaces import inner_region, region_area2  # noqa: E402
from immo_geometry.walls import footprints  # noqa: E402
from immo_interior import catalog, dump  # noqa: E402
from immo_model import Building, Level, dependents  # noqa: E402
from immo_model.invariants import violations  # noqa: E402
from immo_model.model import MaterialAssignment, Measurement, Point  # noqa: E402
from immo_model.splitting import CannotSplit, Split, on_axis  # noqa: E402

TARGET = Path(__file__).resolve().parents[1] / "test/reference.json"
META = {"provenance": {"method": "manual", "createdAt": "2027-01-01T00:00:00Z"}, "confidence": 1.0,
        "verification": "user_confirmed"}
XY = tuple[int, int]


class Plan:
    """Kurzform einer Etage: Punkte, Wände, Öffnungen und Räume als Ringe von Punkten."""

    def __init__(self) -> None:
        self.nodes: list[XY] = []
        self.walls: list[tuple[int, int, int, str]] = []
        self.openings: list[tuple[int, int, int]] = []
        self.spaces: list[list[list[tuple[int, str, int, int]]]] = []

    def node(self, at: XY) -> int:
        if at not in self.nodes:
            self.nodes.append(at)
        return self.nodes.index(at)

    def wall(self, a: XY, b: XY, thickness: int, alignment: str = "center") -> int:
        self.walls.append((self.node(a), self.node(b), thickness, alignment))
        return len(self.walls) - 1

    def ring(self, points: list[XY], thickness: int | list[int], alignment: str = "center") -> None:
        for k, p in enumerate(points):
            t = thickness if isinstance(thickness, int) else thickness[k]
            self.wall(p, points[(k + 1) % len(points)], t, alignment)

    def room(self, *rings: list[XY]) -> None:
        """Aussen gegen den Uhrzeigersinn, Löcher im Uhrzeigersinn; der Raum liegt immer links."""
        found = []
        for ring in rings:
            at = [self.nodes.index(p) for p in ring]
            segments = []
            for a, b in zip(at, [*at[1:], at[0]]):
                k = next(k for k, w in enumerate(self.walls) if {w[0], w[1]} == {a, b})
                segments.append((k, "left" if self.walls[k][0] == a else "right", a, b))
            found.append(segments)
        self.spaces.append(found)

    def level(self) -> Level:
        def v(value: Any) -> dict[str, Any]:
            return {"value": value, **META}

        def item(of: str, k: int, **fields: Any) -> dict[str, Any]:
            return {"type": of, "id": f"{of[0]}{k}", "existence": META, **fields}

        return Level.model_validate_json(json.dumps({
            "type": "level", "id": "L", "existence": META, "index": v(0), "elevation": v(0), "defaultHeight": v(2500),
            "scaleStatus": v("calibrated"), "completeness": v("partial"), "scaleStamp": "",
            "nodes": [item("node", k, position=v({"x": x, "y": y})) for k, (x, y) in enumerate(self.nodes)],
            "walls": [item("wall", k, startNode=f"n{a}", endNode=f"n{b}", thickness=v(t), height=v(2500),
                           alignment=v(side), kind=v("unknown")) for k, (a, b, t, side) in enumerate(self.walls)],
            "openings": [item("opening", k, hostWall=f"w{w}", kind=v("door"), offset=v(offset), width=v(width),
                              height=v(2000), sillHeight=v(0), hinge=None)
                         for k, (w, offset, width) in enumerate(self.openings)],
            "spaces": [item("space", k, name=v(f"Raum {k}"), usage=v("living"), boundary=v(
                [[{"wallId": f"w{w}", "side": side, "fromNode": f"n{a}", "toNode": f"n{b}"} for w, side, a, b in ring]
                 for ring in rings])) for k, rings in enumerate(self.spaces)],
        }))


def box(x0: int, y0: int, x1: int, y1: int) -> list[XY]:
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def simple(points: list[XY], thickness: int | list[int], alignment: str = "center") -> Plan:
    plan = Plan()
    plan.ring(points, thickness, alignment)
    plan.room(points)
    return plan


def island(gap: int, thickness: int = 120) -> Plan:
    """Freistehender Wandring, der sich der oberen Aussenwand nähert."""
    plan, outer, inner = Plan(), box(0, 1500, 7000, 7500), box(2000, 5000, 5000, 7500 - gap)
    plan.ring(outer, 300)
    plan.ring(inner, thickness)
    plan.room(outer, inner[::-1])
    plan.room(inner)
    return plan


def two_islands(gap: int) -> Plan:
    plan, outer = Plan(), box(0, 0, 9000, 6000)
    one, two = box(1500, 1500, 4000, 4500), box(4000 + gap, 1500, 7500, 4500)
    plan.ring(outer, 300)
    plan.ring(one, 120)
    plan.ring(two, 120)
    plan.room(outer, one[::-1], two[::-1])
    return plan


def kinked(degrees: float, one: int, two: int, alignment: str = "center") -> Plan:
    rise = round(4000 * sin(radians(degrees)) / cos(radians(degrees)))
    plan = simple([(0, 0), (4000, 0), (8000, rise), (8000, 5000), (0, 5000)], [one, two, 365, 365, 365], alignment)
    plan.openings += [(0, 3000, 850), (1, 100, 600)]
    return plan


def grid(seed: int) -> Plan:
    """Verzerrtes Raster mit beliebigen Wanddicken, Achslagen, Laufrichtungen und Öffnungen."""
    r, plan = Random(seed), Plan()
    columns, rows, shake = r.choice([2, 3]), r.choice([1, 2, 3]), r.choice([0, 40, 600])
    size = r.choice([700, 1800, 3500])
    at = [[(x * size + r.randint(-shake, shake), y * size + r.randint(-shake, shake)) for y in range(rows + 1)]
          for x in range(columns + 1)]
    pairs = [(at[x][y], at[x + 1][y]) for x in range(columns) for y in range(rows + 1)]
    pairs += [(at[x][y], at[x][y + 1]) for x in range(columns + 1) for y in range(rows)]
    for a, b in pairs:
        k = plan.wall(*((a, b) if r.random() < 0.5 else (b, a)), r.choice([60, 115, 175, 240, 365, 500]),
                      r.choice(["center", "center", "left", "right"]))
        length = int(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5)
        if r.random() < 0.4:
            width = r.randint(200, max(201, length // 2))
            plan.openings.append((k, r.randint(0, length - width), width))
    for x in range(columns):
        for y in range(rows):
            plan.room([at[x][y], at[x + 1][y], at[x + 1][y + 1], at[x][y + 1]])
    return plan


def plans() -> dict[str, Plan]:
    shapes = {
        "Rechteck": simple(box(0, 0, 5000, 4000), 300),
        "Rechteck, Achse links": simple(box(0, 0, 5000, 4000), 240, "left"),
        "Rechteck, Achse rechts": simple(box(0, 0, 5000, 4000), 365, "right"),
        "Winkel": simple([(0, 0), (6000, 0), (6000, 2500), (2500, 2500), (2500, 5000), (0, 5000)], 175),
        "Wände dicker als der Raum": simple(box(0, 0, 3000, 280), 300),
        "Engstelle": simple([(0, 0), (3000, 0), (3000, 1900), (4000, 1900), (4000, 0), (7000, 0), (7000, 4000),
                             (4000, 4000), (4000, 2100), (3000, 2100), (3000, 4000), (0, 4000)], 300),
        "Spitze": simple([(0, 0), (6000, 0), (0, 900)], 240),
        "Spitze nach innen": simple([(0, 0), (6000, 0), (6000, 4000), (3100, 700), (2900, 4000), (0, 4000)], 115),
    }
    shapes |= {f"Insel, {gap} mm bis zur Achse": island(gap) for gap in (1000, 260, 211, 210, 209, 200, 120)}
    shapes |= {f"Zwei Inseln, {gap} mm Abstand": two_islands(gap) for gap in (800, 121, 120, 100)}
    shapes |= {f"Knick {d} Grad, {a}/{b}, {side}": kinked(d, a, b, side)
               for d, a, b, side in ((-12, 365, 240, "center"), (-2, 365, 240, "center"), (0, 365, 240, "center"),
                                     (3.5, 300, 300, "center"), (5, 365, 115, "left"), (9, 240, 365, "right"))}
    return shapes | {f"Raster {seed}": grid(seed) for seed in range(60)}


def expected(level: Level) -> dict[str, Any]:
    building = Building(id="b", name="Referenz", levels=(level,))
    walls = footprints(level)
    regions = {s.id: inner_region(level, s) for s in level.spaces}
    return {
        # leer: Fläche nicht bestimmbar
        "regions": {i: [[list(p) for p in ring] for ring in region] for i, region in regions.items()},
        "areas": {i: region_area2(region) // 2 for i, region in regions.items()},
        "outlines": {f.wall.id: [[round(c, 2) for c in p] for p in f.outline()] for f in walls},
        "cuts": {c.opening.id: [round(c.start, 2), round(c.end, 2)] for f in walls for c in f.cuts},
        "clipped": sorted(o.id for f in walls for o in f.clipped),
        "dependents": {i.id: found for i in level.items() if (found := dependents(building, i.id))},
    }


def splits(level: Level, seed: int) -> list[dict[str, Any]]:
    """Wände an einer Stelle bis 5 mm neben der Achse geteilt, mit einem Mass zur nächsten Wand und Material je Raum."""
    r, found = Random(seed), []
    at = {n.id: n.position.value for n in level.nodes}

    def v(value: Any) -> dict[str, Any]:
        return {"value": value, **META}

    def side(wall: str) -> dict[str, Any]:
        return {"ref": "wall_side", "wallId": wall, "side": "left"}

    for k in r.sample(range(len(level.walls)), min(4, len(level.walls))):
        wall, other = level.walls[k], level.walls[r.randrange(len(level.walls))].id
        a, b = at[wall.start_node], at[wall.end_node]
        t = r.uniform(0.1, 0.9)
        near = Point(x=round(a.x + (b.x - a.x) * t) + r.randint(-3, 3), y=round(a.y + (b.y - a.y) * t) + r.randint(-3, 3))
        point = on_axis(near, a.xy, b.xy)
        measure = Measurement.model_validate_json(json.dumps({
            "type": "measurement", "id": "d", "existence": META, "kind": "distance", "first": side(wall.id),
            "second": side(other), "value": v(1000), "status": "active"}))
        materials = tuple(MaterialAssignment.model_validate_json(json.dumps({
            "type": "material", "id": f"m{i}", "existence": META, "slabId": None, "wallId": wall.id, "side": "left",
            "spaceId": s, "materialRef": v("x")})) for i, s in enumerate([None, *(s.id for s in level.spaces)]))
        node = level.nodes[0].model_copy(update={
            "id": "neu", "position": level.nodes[0].position.model_copy(update={"value": point})})
        whole = level.model_copy(update={"nodes": (*level.nodes, node), "measurements": (measure,), "materials": materials})
        case: dict[str, Any] = {"wall": int(wall.id[1:]), "other": other, "near": near.xy, "at": point.xy}
        try:
            after = Split(whole, wall, node, ("a", "b")).result()
        except CannotSplit:
            found.append(case | {"after": None})
            continue
        found.append(case | {"after": {
            "openings": {o.id: [o.host_wall, o.offset.value] for o in after.openings},
            "spaces": {s.id: [[[x.wall_id, x.side, x.from_node, x.to_node] for x in ring] for ring in s.boundary.value]
                       for s in after.spaces},
            "measurement": [r.wall_id for r in (after.measurements[0].first, after.measurements[0].second)],
            "materials": {m.id: m.wall_id for m in after.materials}}})
    return found


def content() -> str:
    cases = []
    for name, plan in plans().items():
        level = plan.level()
        if violations(Building(id="b", name="Referenz", levels=(level,))):
            continue  # so etwas nimmt das Building Model nicht an
        cases.append({"name": name, "nodes": plan.nodes, "walls": plan.walls, "openings": plan.openings,
                      "spaces": plan.spaces, "expected": expected(level), "splits": splits(level, len(cases))})
    whole = dump(catalog())
    keep = ("id", "shape", "mount", "width", "depth", "height", "underside", "seat", "light")
    items = [{k: i[k] for k in keep} for i in (*whole["items"], *whole["lights"])]
    lines = [f"{json.dumps(name)}: [\n" + ",\n".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in rows) + "\n]"
             for name, rows in (("cases", cases), ("catalog", items))]
    return "{\n" + ",\n".join(lines) + "\n}\n"


def main() -> None:
    text = content()
    if "--check" not in sys.argv:
        TARGET.write_text(text, encoding="utf-8")
        print(f"{TARGET.name}: {text.count(chr(10))} Zeilen")
    elif not TARGET.exists() or TARGET.read_text(encoding="utf-8") != text:
        sys.exit("apps/web/test/reference.json passt nicht zu packages/. Neu erzeugen und die Browserfassung angleichen.")


if __name__ == "__main__":
    main()
