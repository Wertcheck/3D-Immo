"""Analyse -> Operationen für einen Vorschlag. Immer eine neue Etage ohne Massstab."""

from __future__ import annotations

import hashlib
from math import cos, isqrt, radians, sin
from typing import Any

from pydantic import ValidationError

from immo_model import model as m
from immo_model.geometry import dist2, twice_area
from immo_model.invariants import violations
from immo_model.model import Building, element_ids, replace
from immo_model.operations import AddElement, Operation
from immo_model.tolerances import MAX_PROPOSAL_OPERATIONS

from .analysis import Analysis, PlanRejected

#: Zeicheneinheiten je Quelleinheit; Rundung bleibt damit klein gegen die Zeichengenauigkeit
UNITS = {"px": 10, "pt": 20}
#: Höhen stehen in keinem Grundriss: Annahmen in mm
ROOM_HEIGHT, DOOR_HEIGHT, WINDOW_HEIGHT, SILL_HEIGHT = 2500, 2010, 1300, 900


def positions(analysis: Analysis) -> list[tuple[int, int]]:
    """Knoten in Zeicheneinheiten: um die Seitenmitte gerade gerichtet, Ursprung unten links, y nach oben."""
    unit = UNITS[analysis.unit]
    c, s = cos(radians(analysis.rotation_deg)), sin(radians(analysis.rotation_deg))
    mx, my = analysis.width / 2, analysis.height / 2
    out = []
    for v in analysis.vertices:
        dx, dy = v.x - mx, v.y - my
        out.append((round((mx + c * dx + s * dy) * unit), round((my + s * dx - c * dy) * unit)))
    return out


def to_operations(analysis: Analysis, building: Building, level_id: str, source_id: str, *,
                  at: str, base_revision: str) -> tuple[Operation, ...]:
    """Vorschlag für die neue Etage `level_id`; leer, wenn keine Wand erkannt wurde.

    `at` ist der Zeitstempel der Herkunft, `base_revision` die Revision von `building`: beides kennt nur der Aufrufer.
    """
    if any(level.id == level_id for level in building.levels):
        raise PlanRejected("Etage besteht bereits; ein Grundriss ohne Massstab braucht eine neue Etage")
    if not any(s.id == source_id and s.status == "active" for s in building.sources):
        raise PlanRejected("Quelle ist im Gebäude nicht vorhanden")
    if not analysis.walls:
        return ()
    try:
        level = _consistent(building, _level(analysis, building, level_id, source_id, at))
        elements: list[m.Item | m.Level] = [replace(level, nodes=(), walls=(), openings=(), spaces=()),
                    *level.nodes, *level.walls, *level.openings, *level.spaces]
        if len(elements) > MAX_PROPOSAL_OPERATIONS:
            raise PlanRejected("Plan ergibt zu viele Elemente")
        return tuple(AddElement(author="pipeline", base_revision=base_revision, at=at, element=e,
                                level_id=None if isinstance(e, m.Level) else level_id) for e in elements)
    except ValidationError as error:
        raise PlanRejected("Ergebnis passt nicht in das Gebäudemodell") from error


def _consistent(building: Building, level: m.Level) -> m.Level:
    """Entfernt Räume, Öffnungen und zuletzt Wände, die eine Invariante verletzen."""
    others = {x.id for x in building.levels} | {i.id for x in building.levels for i in x.items()}
    for _ in range(len(level.spaces) + len(level.openings) + 3):
        found = {v.element_id for v in violations(replace(building, levels=(*building.levels, level)))} - others
        if not found:
            return level
        level = replace(level, spaces=tuple(s for s in level.spaces if s.id not in found),
                        openings=tuple(o for o in level.openings if o.id not in found))
        if found & {w.id for w in level.walls}:
            break
    raise PlanRejected("Ergebnis verletzt die Regeln des Gebäudemodells")


def _level(analysis: Analysis, building: Building, level_id: str, source_id: str, at: str) -> m.Level:
    taken = element_ids(building) | {d.element_id for d in building.deletions}

    def name(kind: str, number: int) -> str:
        """Gleiche Eingabe, gleiche ID; bereits vergebene IDs werden nie wiederverwendet."""
        attempt = 0
        while True:
            key = f"{level_id}|{source_id}|{analysis.version}|{kind}|{number}|{attempt}"
            found = f"fp_{kind}_{hashlib.sha256(key.encode()).hexdigest()[:24]}"
            if found not in taken and not building.is_retired(found):
                return found
            attempt += 1

    def seen(confidence: float) -> dict[str, Any]:
        return {"provenance": m.Provenance(method="floorplan_extraction", created_at=at, source_id=source_id,
                                           pipeline_version=analysis.version), "confidence": confidence}

    def assumed() -> dict[str, Any]:
        return {"provenance": m.Provenance(method="default_assumption", created_at=at, source_id=source_id,
                                           pipeline_version=analysis.version), "confidence": 0.0}

    unit = UNITS[analysis.unit]
    points = positions(analysis)
    walls = {k: w for k, w in enumerate(analysis.walls) if points[w.start] != points[w.end]}
    node_ids = {v: name("node", v) for w in walls.values() for v in (w.start, w.end)}
    wall_ids = {k: name("wall", k) for k in walls}
    sure: dict[int, float] = {}
    for w in walls.values():
        for v in (w.start, w.end):
            sure[v] = max(sure.get(v, 0.0), w.confidence)
    nodes = tuple(m.Node(id=i, existence=m.Meta(**seen(sure[v])), position=m.Sourced[m.Point](
        value=m.Point(x=points[v][0], y=points[v][1]), **seen(sure[v]))) for v, i in node_ids.items())
    kinds: dict[bool | None, m.WallKind] = {True: "exterior", False: "interior", None: "unknown"}
    model_walls = tuple(m.Wall(
        id=wall_ids[k], existence=m.Meta(**seen(w.confidence)), start_node=node_ids[w.start], end_node=node_ids[w.end],
        thickness=m.Sourced[m.PosMm](value=max(1, round(w.thickness * unit)), **seen(w.confidence)),
        height=m.Sourced[m.PosMm](value=ROOM_HEIGHT, **assumed()),
        alignment=m.Sourced[m.Alignment](value="center", **seen(w.confidence)),
        kind=m.Sourced[m.WallKind](value=kinds[w.exterior], **seen(0.0 if w.exterior is None else w.confidence)),
    ) for k, w in walls.items())

    openings, reached = [], dict.fromkeys(walls, 0)
    for number, o in sorted(enumerate(analysis.openings), key=lambda item: (item[1].wall, item[1].offset)):
        if o.wall not in walls:
            continue
        w = walls[o.wall]
        start = max(reached[o.wall], round(o.offset * unit))
        end = min(isqrt(dist2(points[w.start], points[w.end])), round((o.offset + o.width) * unit))
        if end <= start:
            continue
        reached[o.wall] = end
        height, sill = (WINDOW_HEIGHT, SILL_HEIGHT) if o.kind == "window" else (DOOR_HEIGHT, 0)
        openings.append(m.Opening(
            id=name("opening", number), existence=m.Meta(**seen(o.confidence)), host_wall=wall_ids[o.wall],
            kind=m.Sourced[m.OpeningKind](value=o.kind, **seen(o.confidence)),
            offset=m.Sourced[m.NonNegMm](value=start, **seen(o.confidence)),
            width=m.Sourced[m.PosMm](value=end - start, **seen(o.confidence)),
            height=m.Sourced[m.PosMm](value=height, **assumed()),
            sill_height=m.Sourced[m.NonNegMm](value=sill, **assumed())))

    by_nodes = {(w.start, w.end): k for k, w in walls.items()}
    spaces = []
    for number, room in enumerate(analysis.rooms):
        rings = []
        for position, ring in enumerate(room.rings):
            if (twice_area([points[v] for v in ring]) > 0) != (position == 0):
                ring = ring[::-1]
            steps = [(v, ring[(k + 1) % len(ring)]) for k, v in enumerate(ring)]
            if any(s not in by_nodes and s[::-1] not in by_nodes for s in steps):
                break
            rings.append(tuple(m.BoundarySegment(
                wall_id=wall_ids[by_nodes[s] if s in by_nodes else by_nodes[s[::-1]]],
                side="left" if s in by_nodes else "right", from_node=node_ids[s[0]], to_node=node_ids[s[1]])
                for s in steps))
        if len(rings) == len(room.rings):
            spaces.append(m.Space(
                id=name("space", number), existence=m.Meta(**seen(room.confidence)),
                name=m.Sourced[m.Text](value=f"Raum {number + 1}", **assumed()),
                usage=m.Sourced[m.Text](value="unknown", **assumed()),
                boundary=m.Sourced[m.Rings](value=tuple(rings), **seen(room.confidence))))

    # über den vorhandenen Etagen, damit keine davon als dasselbe Geschoss gilt; die Lage ordnet der Nutzer zu
    index = max((x.index.value for x in building.levels), default=-1) + 1
    elevation = max((x.elevation.value + x.default_height.value for x in building.levels), default=0)
    return m.Level(
        id=level_id, existence=m.Meta(**seen(1.0)), index=m.Sourced[int](value=index, **assumed()),
        elevation=m.Sourced[m.Mm](value=elevation, **assumed()),
        default_height=m.Sourced[m.PosMm](value=ROOM_HEIGHT, **assumed()),
        scale_status=m.Sourced[m.ScaleStatus](value="uncalibrated", **seen(1.0)),
        completeness=m.Sourced[m.Completeness](value="partial", **seen(1.0)),
        nodes=nodes, walls=model_walls, openings=tuple(openings), spaces=tuple(spaces))
