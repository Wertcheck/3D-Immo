"""Benannte Operationen als reine Funktionen: (Building, Operation) -> Building."""

from __future__ import annotations

import hashlib
import json
from math import gcd
from typing import Annotated, Any, Literal

from pydantic import Field, ValidationError

from . import geometry as g
from .disclosure import open_hints
from .identity import (
    Run, TooManyComparisons, freeze, is_repeat, learn, match_deletion, observe, placement_of, returned,
)
from .invariants import Index, Violation, confirmed, measurement_fits, node_on_wall, violations, wall_length_floor
from .model import (
    COLLECTIONS, AnyElement, AttrValue, Author, Building, Conflict, Deletion, Frozen, Id, Item, Level, Measurement,
    Meta, Node, NodeRef, Opening, OpeningEdgeRef, Point, PosMm, Provenance, Ref, Sighting, Source, Sourced, Space, SurfaceRef, Text,
    Timestamp, Verification, Wall, WallSideRef, attributes, conflict_weight, element_ids, is_protected, replace, retired,
)
from .splitting import CannotSplit, Split, on_axis
from .tolerances import (
    MAX_CONFLICT_POINTS, MAX_CONFLICTS, MAX_LEVEL_POINTS, MAX_PROPOSAL_POINTS, MEASUREMENT_TOLERANCE_MM,
    RECHECK_COMPARISONS,
)


class OperationRejected(Exception):
    def __init__(self, reason: str, found: tuple[Violation, ...] = ()) -> None:
        super().__init__(reason if not found else f"{reason}: {found}")
        self.reason = reason
        self.violations = found


class OpBase(Frozen):
    author: Author
    """Von der API aus der authentifizierten Identität abzuleiten, nie vom Client."""
    base_revision: Text
    at: Timestamp
    user_id: Id | None = None
    confirm_supersede: bool = False
    """Ausdrückliche Bestätigung nach Invariante 7; nur bei author=user wirksam."""


class AddSource(OpBase):
    op: Literal["AddSource"] = "AddSource"
    source: Source


class DeleteSource(OpBase):
    op: Literal["DeleteSource"] = "DeleteSource"
    source_id: Id


class AddElement(OpBase):
    op: Literal["AddElement"] = "AddElement"
    level_id: Id | None = None
    """None nur beim Hinzufügen einer Etage."""
    element: AnyElement


class DeleteElement(OpBase):
    op: Literal["DeleteElement"] = "DeleteElement"
    element_id: Id


class DeleteLevel(OpBase):
    """Verwirft eine Etage mit allem darauf. Kein Löschvermerk je Element; frühere bleiben (ADR-0014)."""

    op: Literal["DeleteLevel"] = "DeleteLevel"
    level_id: Id


class SplitWall(OpBase):
    """Teilt eine Wand an einem Knoten. Beide Teile erben alles; gelöscht wird dabei nichts, also kein Löschvermerk."""

    op: Literal["SplitWall"] = "SplitWall"
    wall_id: Id
    node_id: Id
    position: Point | None = None
    """Gesetzt: der Knoten entsteht hier, auf die Wandachse gerundet. Sonst ein vorhandener Knoten auf der Achse."""
    new_wall_ids: tuple[Id, Id]
    """Teil am Startknoten, Teil am Endknoten."""


class SetAttribute(OpBase):
    op: Literal["SetAttribute"] = "SetAttribute"
    element_id: Id
    field: Text
    value: AttrValue
    meta: Meta | None = None
    """Herkunft bei pipeline/assistant. Bei Nutzern wird sie gesetzt, nicht übernommen."""


class MoveNode(OpBase):
    op: Literal["MoveNode"] = "MoveNode"
    node_id: Id
    position: Point
    meta: Meta | None = None


class ConfirmMeasurement(OpBase):
    op: Literal["ConfirmMeasurement"] = "ConfirmMeasurement"
    measurement_id: Id


class CalibrateScale(OpBase):
    op: Literal["CalibrateScale"] = "CalibrateScale"
    level_id: Id
    measurement_id: Id
    first: Ref
    second: Ref
    value: PosMm


class ResolveConflict(OpBase):
    op: Literal["ResolveConflict"] = "ResolveConflict"
    conflict_id: Id
    choice: Literal["keep_existing", "take_proposed"]


Operation = Annotated[
    AddSource | DeleteSource | AddElement | DeleteElement | DeleteLevel | SplitWall | SetAttribute | MoveNode
    | ConfirmMeasurement | CalibrateScale | ResolveConflict,
    Field(discriminator="op"),
]

#: AddSource: sonst könnte sich die Automatik die "andere Quelle" der Löschsperre selbst anlegen
USER_ONLY = (AddSource, DeleteSource, DeleteLevel, SplitWall, ConfirmMeasurement, CalibrateScale, ResolveConflict)


def find(building: Building, element_id: str) -> tuple[Level, Item | Level] | None:
    for level in building.levels:
        if level.id == element_id:
            return level, level
        for item in level.items():
            if item.id == element_id:
                return level, item
    return None


def _require(building: Building, element_id: str) -> tuple[Level, Item | Level]:
    found = find(building, element_id)
    if found is None:
        raise OperationRejected(f"Element {element_id} existiert nicht")
    return found


def _with_level(building: Building, level: Level) -> Building:
    return replace(building, levels=(*(x for x in building.levels if x.id != level.id), level))


def _put(building: Building, level_id: str, element: Item | Level) -> Building:
    """Ersetzt oder ergänzt ein Element."""
    if isinstance(element, Level):
        return _with_level(building, element)
    level = next((x for x in building.levels if x.id == level_id), None)
    if level is None:
        raise OperationRejected(f"Etage {level_id} existiert nicht")
    name = COLLECTIONS[element.type]
    others = tuple(x for x in getattr(level, name) if x.id != element.id)
    return _with_level(building, replace(level, **{name: (*others, element)}))


def _user_meta(op: OpBase, measurement: bool = False) -> dict[str, Any]:
    method: Literal["manual", "user_measurement"] = "user_measurement" if measurement else "manual"
    verification: Verification = "measured" if measurement else "user_confirmed"
    return {
        "provenance": Provenance(method=method, created_at=op.at),
        "confidence": 1.0,
        "verification": verification,
    }


def _check_automated_meta(meta: Meta) -> None:
    if meta.protected:
        raise OperationRejected("pipeline/assistant dürfen weder Verifikation noch manuelle Methoden setzen")


def _stamp(op: OpBase, element: Item | Level) -> Item | Level:
    """Nutzer: Herkunft wird gesetzt. Automatik: Herkunft wird nur geprüft."""
    if op.author != "user":
        for meta in (element.existence, *(v for _, v in attributes(element))):
            _check_automated_meta(meta)
        return element
    measurement = isinstance(element, Measurement)
    changes: dict[str, Any] = {"existence": Meta(**_user_meta(op, measurement))}
    for name, current in attributes(element):
        changes[name] = type(current)(value=current.value, **_user_meta(op, measurement))
    return replace(element, **changes)


def _parallel(a: Level, b: Level) -> bool:
    """Gleicher Index oder überlappende Höhe: dasselbe physische Geschoss."""
    return a.index.value == b.index.value or (
        a.elevation.value < b.elevation.value + b.default_height.value
        and b.elevation.value < a.elevation.value + a.default_height.value
    )


def deletion_id(element_id: str, base_revision: str, taken: set[str]) -> str:
    """Über den ganzen Verlauf eindeutig: jede Revision hat genau eine Nachfolgerin, die darauf aufbaut."""
    number = 0
    while (candidate := "del:{}:{}".format(element_id[:80], hashlib.sha256(json.dumps(
            [element_id, base_revision, number]).encode()).hexdigest()[:16])) in taken:
        number += 1
    return candidate


def _full(others: tuple[Conflict, ...], new: Conflict) -> bool:
    return len(others) >= MAX_CONFLICTS or sum(map(conflict_weight, (*others, new))) > MAX_CONFLICT_POINTS


def _conflict(building: Building, run: Run, **fields: Any) -> Building:
    level = next((x for x in building.levels if x.id == fields.get("level_id")), None)
    fields["scale_stamp"] = None if level is None else level.scale_stamp
    draft = Conflict(id="pending", **fields)
    payload = draft.model_dump(mode="json", exclude={
        "id", "status", "deletion_id", "certainty", "reasons", "sighting", "scale_stamp", "resolution"})

    def timeless(value: Any) -> Any:
        # Zeitstempel zählen nicht: derselbe Widerspruch soll nur einmal entstehen
        if isinstance(value, dict):
            return {k: timeless(v) for k, v in value.items() if k != "created_at"}
        return [timeless(v) for v in value] if isinstance(value, list) else value

    if draft.existing is not None:
        # nur der Wert: eine Bestätigung des Bestands macht denselben Widerspruch nicht neu
        payload["existing"] = payload["existing"]["value"]
    text = json.dumps(timeless(payload), sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(text.encode()).hexdigest()[:32]
    conflict = replace(draft, id=f"cfl_{digest}")
    present = next((c for c in building.conflicts if c.id == conflict.id), None)
    earlier = present or run.known.get(conflict.id)
    if earlier is not None and (earlier.status == "open" or earlier.deletion_id is None):
        run.repeated = conflict.id
        return building
    weight = conflict_weight(conflict)
    # so gross passt der Vorschlag auf keine Etage; er wäre nie annehmbar
    if weight - conflict_weight(replace(conflict, proposed=None, proposed_element=None)) > MAX_LEVEL_POINTS:
        raise OperationRejected("Vorgeschlagener Inhalt hat zu viele Punkte")
    if run.conflict_points + weight > MAX_PROPOSAL_POINTS:
        raise OperationRejected("Konflikte dieses Vorschlags haben zusammen zu viele Punkte")
    run.conflict_points += weight
    run.raised = conflict.id
    others = tuple(c for c in building.conflicts if c.id != conflict.id)
    if run.overflow is not None and _full(others, conflict):
        # gelöste machen Platz; sie bleiben in der Revision
        run.overflow += [c for c in others if c.status == "resolved"]
        others = tuple(c for c in others if c.status == "open")
    if run.overflow is not None and _full(others, conflict):
        run.overflow.append(conflict)  # der Stand ist voll: vollständig in die Revision statt verwerfen
        result = replace(building, conflicts=others)
    else:
        result = replace(building, conflicts=(*others, conflict))
    run.remember(conflict)
    return result


def _reusable(building: Building, element: Item | Level) -> bool:
    """Eine entfernte ID nur für dasselbe, mit Löschvermerk belegte Element."""
    return not building.is_retired(element.id) or any(
        d.element_id == element.id and d.element_type == element.type for d in building.deletions)


def _face_key(index: Index, ref: WallSideRef) -> tuple[Any, ...]:
    wall = index.walls[ref.wall_id]
    p, q = index.axis(wall)
    step = gcd(q[0] - p[0], q[1] - p[1])
    u = ((q[0] - p[0]) // step, (q[1] - p[1]) // step)
    sign = 1
    if u < (0, 0):
        u, sign = (-u[0], -u[1]), -1
    half = {"center": (1, -1), "left": (2, 0), "right": (0, -2)}[wall.alignment.value]
    shift = half[0 if ref.side == "left" else 1] * wall.thickness.value * sign
    offset = u[0] * p[1] - u[1] * p[0]
    if 0 in u:  # achsparallel: Fläche exakt als eine Zahl
        return ("face", u, 2 * offset + shift)
    return ("face", u, offset, shift)


def _ref_key(level: Level, index: Index, ref: Ref) -> str:
    """Gleiche Stelle in der Geometrie -> gleicher Schlüssel."""
    def point(x: int, y: int) -> str:
        return repr(("point", x, y))

    if isinstance(ref, NodeRef) and ref.node_id in index.nodes:
        return point(*index.nodes[ref.node_id].position.value.xy)
    if isinstance(ref, WallSideRef) and ref.wall_id in index.walls:
        return repr(_face_key(index, ref))
    if isinstance(ref, SurfaceRef):
        return repr(("z", 0 if ref.surface == "floor" else level.default_height.value))
    if isinstance(ref, OpeningEdgeRef) and ref.opening_id in index.openings:
        o = index.openings[ref.opening_id]
        if ref.edge in ("bottom", "top"):
            z = o.sill_height.value + (o.height.value if ref.edge == "top" else 0)
            if z in (0, level.default_height.value):
                return repr(("z", z))
        else:
            p, q = index.axis(index.walls[o.host_wall])
            along = o.offset.value + (o.width.value if ref.edge == "end" else 0)
            if along == 0:
                return point(*p)
            if p[0] == q[0] or p[1] == q[1]:
                length = abs(q[0] - p[0]) + abs(q[1] - p[1])
                return point(p[0] + (q[0] - p[0]) // length * along, p[1] + (q[1] - p[1]) // length * along)
    return repr(ref)


def _add(building: Building, op: AddElement, run: Run) -> Building:
    element = op.element
    if find(building, element.id) is not None:
        raise OperationRejected(f"ID {element.id} ist vergeben")
    level: Level | None = None
    if isinstance(element, Level):
        if op.level_id is not None or any(True for _ in element.items()) or element.scale_stamp:
            raise OperationRejected("Etagen werden leer, ohne level_id und ohne Massstabsstand angelegt")
    else:
        level = next((x for x in building.levels if x.id == op.level_id), None)
        if level is None:
            raise OperationRejected("Etage existiert nicht")
    if isinstance(element, Measurement):
        if element.status != "active":
            raise OperationRejected("Neue Masse sind active")
        assert level is not None
        if op.author != "user" and element.tolerance > MEASUREMENT_TOLERANCE_MM:
            raise OperationRejected("Toleranz eines automatischen Masses ist begrenzt")
        if op.author == "user" and level.scale_status.value != "calibrated":
            raise OperationRejected("Ohne Massstab nur CalibrateScale")
    element = _stamp(op, element)
    if isinstance(element, Measurement):
        assert level is not None
        if (level.scale_status.value == "calibrated"
                and measurement_fits(level, Index(level), element) is None):
            raise OperationRejected("Bezüge nicht auflösbar oder nicht unterstützt")

    if not _reusable(building, element) or (op.author == "user" and building.is_retired(element.id)):
        raise OperationRejected("Entfernte ID nicht wiederverwenden")
    parallel = (op.author != "user" and isinstance(element, Level)
                and any(_parallel(x, element) for x in building.levels))
    try:
        match = None if op.author == "user" else match_deletion(building, level, element, run)
    except TooManyComparisons:
        raise OperationRejected("Zu viele Vergleiche mit Gelöschtem in einem Vorschlag; bitte aufteilen") from None
    if match is not None:
        seen = None if level is None or isinstance(element, Level) else observe(level, run.index(level), element)
        for earlier in run.of_deletion(match.deletion_id):
            # derselbe Fund wurde schon vorgelegt; eine angenommene Neuanlage zählt nur, solange sie besteht
            if seen is not None and is_repeat(earlier, match.deletion_id, element, seen) and (
                    earlier.resolution != "take_proposed" or find(building, earlier.element_id) is not None):
                run.repeated = earlier.id
                return building
        return _conflict(building, run, kind="existence", element_id=element.id, element_type=element.type,
                         level_id=op.level_id, proposed_element=element, deletion_id=match.deletion_id,
                         certainty=match.certainty, reasons=match.reasons, sighting=seen)
    if parallel:
        return _conflict(building, run, kind="existence", element_id=element.id, element_type=element.type,
                         level_id=op.level_id, proposed_element=element)

    if op.author != "user" and isinstance(element, Measurement):
        assert level is not None
        index = Index(level)
        refs = sorted(_ref_key(level, index, r) for r in (element.first, element.second))
        for other in level.measurements:
            if (other.status == "active" and other.kind == element.kind
                    and sorted(_ref_key(level, index, r) for r in (other.first, other.second)) == refs
                    and abs(other.value.value - element.value.value) > other.tolerance):
                return _conflict(
                    building, run, kind="value", element_id=other.id, element_type=other.type,
                    level_id=level.id, field="value",
                    existing=_untyped(other.value), proposed=_untyped(element.value),
                )
    return _put(building, op.level_id or element.id, element)


def _untyped(value: Sourced[Any]) -> Sourced[AttrValue]:
    return Sourced[AttrValue](**dict(value))


def _references(level: Level, element_id: str) -> list[str]:
    """Elemente, die vor dem Löschen entfernt werden müssen (Masse ausgenommen)."""
    out = [w.id for w in level.walls if element_id in (w.start_node, w.end_node)]
    out += [o.id for o in level.openings if o.host_wall == element_id]
    out += [s.id for s in level.spaces
            if any(element_id in (x.wall_id, x.from_node, x.to_node) for r in s.boundary.value for x in r)]
    out += [m.id for m in level.materials if element_id in (m.slab_id, m.wall_id, m.space_id)]
    return out


def _measures(m: Measurement, element_id: str) -> bool:
    return any(
        element_id in (getattr(r, "node_id", None), getattr(r, "wall_id", None), getattr(r, "opening_id", None))
        for r in (m.first, m.second)
    )


def freeze_some(building: Building, gone: set[str] | None, level_id: str | None = None) -> tuple[Deletion, ...]:
    """Alle Vermerke; wessen Bezüge verschwinden (`gone` oder die ganze Etage), mit der heutigen Lage."""
    def affected(d: Deletion) -> bool:
        return d.placement is not None and (d.level_id == level_id if gone is None else bool(gone & d.placement.ids()))

    frozen = {d.id: d for d in freeze(building, filter(affected, building.deletions))}
    return tuple(frozen.get(d.id, d) for d in building.deletions)


def _delete(building: Building, op: DeleteElement, run: Run) -> Building:
    level, element = _require(building, op.element_id)
    if isinstance(element, Level):
        raise OperationRejected("Etagen nur mit DeleteLevel löschen")
    if op.author != "user":
        # Automatisches Löschen ist immer ein Konflikt
        return _conflict(building, run, kind="existence", element_id=element.id, element_type=element.type,
                         level_id=level.id, existing_element=element)
    refs = _references(level, element.id)
    if refs:
        raise OperationRejected(f"Noch referenziert von {refs}")
    dependents = [m for m in level.measurements if m.id != element.id and _measures(m, element.id)]
    # auch bereits gelöschte Knoten gehören zur Umgebung, sonst verliert sie sich beim Löschen eines Raums
    gone = [p for d in building.deletions if d.element_type == "node"
            for x in d.sightings if (x.level_id, x.scale_stamp) == (level.id, level.scale_stamp) for p in x.geometry]
    seen = observe(level, Index(level), element, extra=gone)
    at = placement_of(element)
    name = COLLECTIONS[element.type]
    changes: dict[str, Any] = {name: tuple(x for x in getattr(level, name) if x.id != element.id)}
    if dependents:
        if any(confirmed(m) for m in dependents) and not op.confirm_supersede:
            raise OperationRejected("Bestätigtes Mass betroffen; Bestätigung erforderlich")
        ids = {m.id for m in dependents}
        changes["measurements"] = tuple(
            replace(m, status="superseded") if m.id in ids else m for m in level.measurements
        )
    result = _with_level(building, replace(level, **changes))
    assert op.user_id is not None
    kept = freeze_some(building, {element.id})
    deletion = Deletion(
        id=deletion_id(element.id, op.base_revision, {d.id for d in kept}), element_id=element.id,
        element_type=element.type,
        level_id=level.id, provenance=element.existence.provenance, user_id=op.user_id, deleted_at=op.at,
        placement=None if at is None else replace(at, scale_stamp=level.scale_stamp), sightings=(seen,),
    )
    return replace(result, deletions=(*kept, deletion))


def moot(conflict: Conflict, level_id: str) -> bool:
    """Offen, aber mit dieser Etage gegenstandslos."""
    return conflict.status == "open" and conflict.level_id == level_id


def _delete_level(building: Building, op: DeleteLevel) -> Building:
    level = next((x for x in building.levels if x.id == op.level_id), None)
    if level is None:
        raise OperationRejected(f"Etage {op.level_id} existiert nicht")
    stairs = [s.id for x in building.levels if x is not level for s in x.stairs if level.id in (s.from_level, s.to_level)]
    if stairs:
        raise OperationRejected(f"Treppen anderer Etagen führen dorthin: {stairs[:20]}")
    kept = [x.id for x in (level, *level.items()) if is_protected(x)]
    if kept and not op.confirm_supersede:
        raise OperationRejected(
            f"Auf der Etage liegt Bestätigtes ({len(kept)}): {kept[:20]}; Bestätigung erforderlich")
    return replace(
        building, levels=tuple(x for x in building.levels if x is not level),
        # mit der Etage verschwinden die Bezüge der früheren Vermerke: vorher die heutige Lage festhalten
        deletions=freeze_some(building, None, level.id),
        # erledigt ohne Entscheidung (`resolution` bleibt leer)
        conflicts=tuple(replace(c, status="resolved") if moot(c, level.id) else c for c in building.conflicts))


def _split(building: Building, op: SplitWall, run: Run) -> Building:
    level, wall = _require(building, op.wall_id)
    if not isinstance(wall, Wall):
        raise OperationRejected(f"{op.wall_id} ist keine Wand")
    fresh = [*op.new_wall_ids, *([op.node_id] if op.position is not None else [])]
    if len({*op.new_wall_ids, op.node_id}) != 3:
        raise OperationRejected("Neue Wände und Knoten brauchen verschiedene IDs")
    for i in fresh:
        if find(building, i) is not None:
            raise OperationRejected(f"ID {i} ist vergeben")
        if building.is_retired(i):
            raise OperationRejected("Entfernte ID nicht wiederverwenden")
    a, b = Index(level).axis(wall)
    if op.position is not None:
        point = on_axis(op.position, a, b) if node_on_wall(op.position.xy, a, b) else op.position
        node = Node(id=op.node_id, existence=Meta(**_user_meta(op)), position=Sourced[Point](value=point, **_user_meta(op)))
        level = replace(level, nodes=(*level.nodes, node))
    else:
        known = next((n for n in level.nodes if n.id == op.node_id), None)
        if known is None:
            raise OperationRejected(f"Knoten {op.node_id} gibt es auf dieser Etage nicht")
        node = known
    at = node.position.value.xy
    if not node_on_wall(at, a, b):
        raise OperationRejected("Teilungsstelle liegt nicht auf der Wandachse")
    if node.id in (wall.start_node, wall.end_node) or at in (a, b):
        raise OperationRejected("Teilungsstelle ist ein Ende der Wand")
    split = Split(level, wall, node, op.new_wall_ids)
    try:
        after = split.result()
    except CannotSplit as error:
        raise OperationRejected(str(error)) from None
    result = _with_level(building, after)

    # Frühere Löschvermerke folgen ihrer Wand; wessen Stelle zerfällt, behält ihre letzte Lage fest
    marks = []
    for d, frozen in zip(building.deletions, freeze_some(building, {wall.id})):
        current = d.placement is not None and d.placement.scale_stamp == level.scale_stamp and d.level_id == level.id
        moved = split.placement(d.placement) if current and d.placement is not None else d.placement
        marks.append(frozen if moved is None else replace(d, placement=moved))
    result = replace(result, deletions=tuple(marks))
    return _split_conflicts(building, result, split, run)


def _split_conflicts(before: Building, building: Building, split: Split, run: Run) -> Building:
    """Offene Konflikte folgen ihrem Element. Betrifft einer die Wand selbst, gilt die Frage danach für beide Teile:
    sonst liesse sich eine offene Rückfrage durch Teilen loswerden."""
    level = next(x for x in building.levels if x.id == split.level.id)
    old = {x.id: x for x in split.level.items()}
    new = {x.id: x for x in level.items()}

    def element(x: AnyElement | None) -> AnyElement | None:
        if x is None or isinstance(x, Level):
            return x
        if x.id in new and old.get(x.id) == x:
            return new[x.id]
        match x:
            case Opening():
                place = split.on_wall(x.offset.value, x.width.value) if x.host_wall == split.wall.id else None
                return x if place is None else replace(x, host_wall=place[0], offset=replace(x.offset, value=place[1]))
            case Space():
                return split.space(x)
            case Measurement():
                return split.measurement(x)
        return x

    def value(c: Conflict) -> dict[str, Any]:
        if c.field == "boundary":
            return {name: replace(v, value=split.rings(v.value)) for name in ("existing", "proposed")
                    if (v := getattr(c, name)) is not None}
        host, now = old.get(c.element_id), new.get(c.element_id)
        if (c.field == "offset" and isinstance(host, Opening) and isinstance(now, Opening)
                and host.host_wall == split.wall.id and c.existing and c.proposed
                and isinstance(c.proposed.value, int)):
            shift = now.offset.value - host.offset.value
            moved = c.proposed.value + shift
            if c.existing.value == host.offset.value and moved >= 0:
                return {"existing": replace(c.existing, value=now.offset.value), "proposed": replace(c.proposed, value=moved)}
        return {}  # passt nicht auf den Teil: der Konflikt ist danach veraltet

    state = {c.id for c in before.conflicts}
    outside = [c for c in run.known.values() if c.id not in state] if run.overflow is not None else []
    for c in (*before.conflicts, *outside):
        returned_wall = c.element_id == split.wall.id and c.existing_element is not None and c.deletion_id is not None
        if c.status != "open" or c.level_id != level.id or (
                c.scale_stamp != level.scale_stamp and not returned_wall):  # veraltete Vorschläge bleiben veraltet
            continue
        changes: dict[str, Any] = {"existing_element": element(c.existing_element),
                                   "proposed_element": element(c.proposed_element), **value(c)}
        if c.element_id == split.wall.id:
            one, two = split.halves
            changes["element_id"] = one.id
            same = returned_wall or c.existing_element == split.wall
            if same:
                changes["existing_element"] = one
            building = _conflict(building, run, **{
                **{k: v for k, v in dict(c).items() if k not in ("id", "scale_stamp")},
                "element_id": two.id, **({"existing_element": two} if same else {})})
        followed = replace(c, **changes)
        if followed == c:
            continue
        if c.id in state:
            building = replace(building, conflicts=tuple(followed if x.id == c.id else x for x in building.conflicts))
        if run.overflow is not None and all(x.id != c.id for x in building.conflicts):
            run.overflow[:] = [*(x for x in run.overflow if x.id != c.id), followed]
    run.raised = run.repeated = None
    return building


def _set(building: Building, op: OpBase, element_id: str, field: str, value: AttrValue, meta: Meta | None,
         run: Run) -> Building:
    level, element = _require(building, element_id)
    if isinstance(element, Measurement) and field == "value":
        if op.author == "user":
            if level.scale_status.value != "calibrated":
                raise OperationRejected("Ohne Massstab nur CalibrateScale")
    info = type(element).model_fields.get(field)
    current = getattr(element, field, None) if info is not None else None
    settable = isinstance(current, Sourced) or (field == "hinge" and element.type == "opening")
    if not settable or field == "scale_status":
        raise OperationRejected(f"Feld {field} ist nicht setzbar")

    measurement = isinstance(element, Measurement)
    if op.author == "user":
        new_meta: dict[str, Any] = _user_meta(op, measurement)
    else:
        if meta is None:
            raise OperationRejected("Herkunft fehlt")
        _check_automated_meta(meta)
        new_meta = dict(meta)
    # Typprüfung über erneute Validierung des ganzen Elements
    changed = replace(element, **{field: {"value": value, **new_meta}})

    if op.author != "user":
        if current is not None and current.value == getattr(changed, field).value:
            return building
        return _conflict(
            building, run, kind="value", element_id=element.id, element_type=element.type,
            level_id=level.id, field=field,
            existing=None if current is None else _untyped(current),
            proposed=_untyped(getattr(changed, field)),
        )
    result = _put(building, level.id, changed)
    if isinstance(changed, Measurement) and field == "value":
        new_level = next(x for x in result.levels if x.id == level.id)
        if not measurement_fits(new_level, Index(new_level), changed):
            raise OperationRejected("Geometrie erfüllt das neue Mass nicht")
    return result


def _confirm(building: Building, op: ConfirmMeasurement) -> Building:
    level, element = _require(building, op.measurement_id)
    if not isinstance(element, Measurement):
        raise OperationRejected("Kein Mass")
    if level.scale_status.value != "calibrated":
        raise OperationRejected("Ohne Massstab nicht bestätigbar")
    if not measurement_fits(level, Index(level), element):
        raise OperationRejected("Geometrie erfüllt das Mass nicht")
    verification: Verification = "measured" if element.value.verification == "measured" else "user_confirmed"
    value = replace(element.value, verification=verification)
    return _put(building, level.id, replace(element, value=value, status="active"))


def _calibrate(building: Building, op: CalibrateScale, run: Run) -> Building:
    level = next((x for x in building.levels if x.id == op.level_id), None)
    if level is None:
        raise OperationRejected("Etage existiert nicht")
    if find(building, op.measurement_id) is not None or building.is_retired(op.measurement_id):
        raise OperationRejected("Mass-ID ist vergeben")
    index = Index(level)
    a, b = op.first, op.second
    if isinstance(a, NodeRef) and isinstance(b, NodeRef) and {a.node_id, b.node_id} <= index.nodes.keys():
        current2 = g.dist2(index.nodes[a.node_id].position.value.xy, index.nodes[b.node_id].position.value.xy)
    elif (isinstance(a, OpeningEdgeRef) and isinstance(b, OpeningEdgeRef) and a.opening_id == b.opening_id
          and {a.edge, b.edge} == {"start", "end"} and a.opening_id in index.openings):
        current2 = index.openings[a.opening_id].width.value ** 2
    else:
        raise OperationRejected("Referenz: zwei Knoten oder beide Kanten einer Öffnung")
    if current2 == 0:
        raise OperationRejected("Referenzstrecke hat keine Länge")

    def num(v: int) -> int:
        return g.scale_round(v, op.value, current2)

    def pt(p: Point) -> Point:
        return Point(x=num(p.x), y=num(p.y))

    def scaled(s: Sourced[Any], value: Any) -> Any:
        return replace(s, value=value)  # Herkunft und Verifikation bleiben

    def outline(element: Any) -> Any:
        return replace(element, outline=scaled(element.outline, tuple(pt(p) for p in element.outline.value)))

    nodes = tuple(replace(n, position=scaled(n.position, pt(n.position.value))) for n in level.nodes)
    walls = tuple(replace(w, thickness=scaled(w.thickness, num(w.thickness.value))) for w in level.walls)
    new_index = Index(replace(level, nodes=nodes, walls=walls))
    openings = []
    for o in level.openings:
        limit = wall_length_floor(new_index, new_index.walls[o.host_wall])
        start = num(o.offset.value)
        # Rundung darf eine passende Öffnung nicht aus der Wand schieben
        end = min(num(o.offset.value + o.width.value), limit)
        openings.append(replace(o, offset=scaled(o.offset, start), width=scaled(o.width, end - start)))
    new_level = replace(
        level,
        nodes=nodes,
        walls=walls,
        openings=tuple(openings),
        slabs=tuple(outline(x) for x in level.slabs),
        stairs=tuple(outline(x) for x in level.stairs),
        fixed_elements=tuple(outline(x) for x in level.fixed_elements),
        scale_stamp=hashlib.sha256(json.dumps(
            [level.scale_stamp, op.measurement_id, op.value, current2]).encode()).hexdigest()[:32],
        scale_status=Sourced[Literal["calibrated", "uncalibrated"]](value="calibrated", **_user_meta(op)),
    )
    reference = Measurement(
        id=op.measurement_id, existence=Meta(**_user_meta(op, True)), kind="distance", first=a, second=b,
        value=Sourced[PosMm](value=op.value, **_user_meta(op, True)),
    )
    final_index = Index(new_level)
    if not measurement_fits(new_level, final_index, reference):
        raise OperationRejected("Referenzmass nach Rundung nicht erfüllbar")
    measurements = tuple(
        replace(m, status="superseded")
        if confirmed(m) and not measurement_fits(new_level, final_index, m) else m
        for m in new_level.measurements
    )
    new_level = replace(new_level, measurements=(*measurements, reference))
    result = _with_level(building, new_level)
    def seen(x: Sighting) -> Sighting:
        if (x.level_id, x.scale_stamp) != (level.id, level.scale_stamp):
            return x
        return replace(x, geometry=tuple(pt(p) for p in x.geometry), around=tuple(pt(p) for p in x.around),
                       center=None if x.center is None else pt(x.center), form=tuple(num(v) for v in x.form),
                       host=tuple(pt(p) for p in x.host), edges=tuple(pt(p) for p in x.edges),
                       recalibrated=x.calibrated, calibrated=True, scale_stamp=new_level.scale_stamp)

    def rescaled(d: Deletion) -> Deletion:
        at = d.placement
        if at is not None and d.level_id == level.id and at.scale_stamp == level.scale_stamp:
            at = replace(at, scale_stamp=new_level.scale_stamp)
            if at.offset is not None and at.width is not None:
                at = replace(at, offset=num(at.offset), width=max(1, num(at.width)))
        return replace(d, placement=at, sightings=tuple(seen(x) for x in d.sightings))

    newly = frozenset(d.id for d in result.deletions if any(
        not x.calibrated and (x.level_id, x.scale_stamp) == (level.id, level.scale_stamp) for x in d.sightings))
    return _recheck(replace(result, deletions=tuple(rescaled(d) for d in result.deletions)), level.id, newly, run)


def _recheck(building: Building, level_id: str, newly: frozenset[str], run: Run) -> Building:
    """Mit Massstab lässt sich mehr vergleichen als bei der Übernahme. Treffer werden offene Konflikte am
    bestehenden Element; nichts verschwindet und das Kalibrieren wird deswegen nie abgewiesen."""
    if run.overflow is None:
        run.overflow = []
    found, skipped = returned(building, level_id, newly, RECHECK_COMPARISONS)
    for item in found:
        if any(c.status == "open" and c.existing_element is not None and c.element_id == item.element.id
               for c in run.of_deletion(item.match.deletion_id)):
            continue
        # die Punkte aller Etagen zusammen bleiben unter der Grenze, an der _conflict abweist
        building = _conflict(
            building, run, kind="existence", element_id=item.element.id, element_type=item.element.type,
            level_id=item.level.id, existing_element=item.element, deletion_id=item.match.deletion_id,
            certainty=item.match.certainty, reasons=item.match.reasons, sighting=item.sighting)
    run.raised = run.repeated = None  # gehört zu keiner Neuanlage
    level = next(x for x in building.levels if x.id == level_id)
    settled = {}
    for d in building.deletions:
        asked = {c.element_id for c in run.of_deletion(d.id) if c.existing_element is not None}
        if asked:  # was daran hängt, verschwindet mit ihm
            settled[d.id] = asked.union(*(dependents(building, i) for i in asked))
    hints = open_hints(building, level_id, {x.id for x in level.items() if not x.existence.protected}, settled,
                       limit=RECHECK_COMPARISONS, recheck=True)
    named = {h.deletion.id: h.candidates for h in hints}
    # auf anderen Etagen, die dieses Kalibrieren vergleichbar macht, zählt nur Budgetmangel; ihre Hinweise bestehen
    for d in building.deletions:
        if d.id in skipped and d.id in newly:
            named.setdefault(d.id, ())
    run.unchecked = tuple(sorted(named.items()))
    return building


def dependents(building: Building, element_id: str) -> tuple[str, ...]:
    """Was ohne dieses Element nicht bestehen kann (Öffnungen, Räume, Material, bei Knoten auch Wände).
    Verschwindet mit ihm, wenn ein Konflikt nach dem Kalibrieren mit "bleibt gelöscht" gelöst wird."""
    found = find(building, element_id)
    if found is None or isinstance(found[1], Level):
        return ()
    out: list[str] = []
    todo = [element_id]
    while todo:
        for i in _references(found[0], todo.pop()):
            if i not in out:
                out.append(i)
                todo.append(i)
    return tuple(sorted(out))


def _stays_deleted(building: Building, conflict: Conflict, op: ResolveConflict) -> Building:
    """Entfernt das wiedergekehrte Element samt dem, was nur automatisch daran hängt. Es bleibt derselbe
    Löschvermerk; er lernt die Fundstelle."""
    found = find(building, conflict.element_id)
    seen = conflict.sighting
    if found is not None and not isinstance(found[1], Level):
        level, element = found[0], found[1]
        gone = {element.id, *dependents(building, element.id)}
        kept = [x.id for x in level.items() if x.id in gone and x.id != element.id and is_protected(x)]
        if kept:
            raise OperationRejected(f"Daran hängt Bestätigtes: {kept[:20]}")
        measures = {m.id for m in level.measurements if m.id not in gone and any(_measures(m, i) for i in gone)}
        if any(m.id in measures and confirmed(m) for m in level.measurements) and not op.confirm_supersede:
            raise OperationRejected("Bestätigtes Mass betroffen; Bestätigung erforderlich")
        seen = observe(level, Index(level), element)
        smaller = replace(level, **{
            name: tuple(x for x in getattr(level, name) if x.id not in gone) for name in COLLECTIONS.values()})
        smaller = replace(smaller, measurements=tuple(
            replace(m, status="superseded") if m.id in measures else m for m in smaller.measurements))
        building = replace(_with_level(building, smaller), **retired(building, gone), deletions=freeze_some(building, gone))
    if seen is None:
        return building
    return replace(building, deletions=tuple(
        learn(d, seen) if d.id == conflict.deletion_id else d for d in building.deletions))


def _raise_to_confirmed(meta: Meta) -> Any:
    return meta if meta.verification == "measured" else replace(meta, verification="user_confirmed")


def _resolve(building: Building, op: ResolveConflict, run: Run) -> Building:
    conflict = next((c for c in building.conflicts if c.id == op.conflict_id), None)
    if conflict is None or conflict.status != "open":
        raise OperationRejected("Konflikt nicht offen")
    take = op.choice == "take_proposed"
    result = building
    level = next((x for x in building.levels if x.id == conflict.level_id), None)
    if (take and conflict.scale_stamp is not None and (conflict.proposed or conflict.proposed_element)
            and (level is None or level.scale_stamp != conflict.scale_stamp)):
        raise OperationRejected("Konflikt ist veraltet: Etage oder Massstab geändert")
    if conflict.kind == "value":
        assert conflict.field is not None and conflict.proposed is not None
        found = find(building, conflict.element_id)
        if found is not None and found[1].type != conflict.element_type:
            raise OperationRejected("Konflikt ist veraltet: anderer Elementtyp")
        current = getattr(found[1], conflict.field) if found else None
        unchanged = found is not None and (
            (current is None and conflict.existing is None)
            or (current is not None and conflict.existing is not None and current.value == conflict.existing.value)
        )
        if take:
            if found is None or not unchanged:
                raise OperationRejected("Konflikt ist veraltet")
            chosen = _raise_to_confirmed(conflict.proposed)
            result = _put(building, found[0].id, replace(found[1], **{conflict.field: dict(chosen)}))
        elif found is not None and unchanged and current is not None:
            result = _put(building, found[0].id,
                          replace(found[1], **{conflict.field: _raise_to_confirmed(current)}))
    elif conflict.proposed_element is not None:  # vorgeschlagene Neuanlage
        if take:
            element = conflict.proposed_element
            if find(building, element.id) is not None or not (run.accepted_before or _reusable(building, element)):
                raise OperationRejected("ID inzwischen vergeben")
            element = replace(element, existence=_raise_to_confirmed(element.existence))
            result = _put(building, conflict.level_id or element.id, element)
        elif conflict.deletion_id is not None and conflict.sighting is not None:
            # "bleibt gelöscht" gilt auch für diese Sichtung: spätere Läufe treffen sie direkt
            result = replace(building, deletions=tuple(
                learn(d, conflict.sighting) if d.id == conflict.deletion_id else d for d in building.deletions))
    elif take and conflict.deletion_id is not None:  # nach dem Kalibrieren als Gelöschtes erkannt
        result = _stays_deleted(building, conflict, op)
    else:  # vorgeschlagene Löschung
        found = find(building, conflict.element_id)
        if take:
            if found is None or found[1] != conflict.existing_element:
                raise OperationRejected("Konflikt ist veraltet")
            result = _delete(building, DeleteElement(
                author="user", base_revision=op.base_revision, at=op.at, user_id=op.user_id,
                confirm_supersede=op.confirm_supersede, element_id=conflict.element_id,
            ), run)
        elif found is not None:
            element = found[1]
            result = _put(building, found[0].id,
                          replace(element, existence=_raise_to_confirmed(element.existence)))
    conflicts = tuple(replace(c, status="resolved", resolution=op.choice) if c.id == conflict.id else c
                      for c in result.conflicts)
    return replace(result, conflicts=conflicts)


def _dispatch(building: Building, op: Operation, run: Run) -> Building:
    match op:
        case AddSource():
            if any(s.id == op.source.id for s in building.sources) or op.source.status != "active":
                raise OperationRejected("Quelle vorhanden oder nicht active")
            return replace(building, sources=(*building.sources, op.source))
        case DeleteSource():
            if not any(s.id == op.source_id for s in building.sources):
                raise OperationRejected("Quelle existiert nicht")
            return replace(building, sources=tuple(
                replace(s, status="deleted") if s.id == op.source_id else s for s in building.sources))
        case AddElement():
            return _add(building, op, run)
        case DeleteElement():
            return _delete(building, op, run)
        case DeleteLevel():
            return _delete_level(building, op)
        case SplitWall():
            return _split(building, op, run)
        case SetAttribute():
            return _set(building, op, op.element_id, op.field, op.value, op.meta, run)
        case MoveNode():
            found = find(building, op.node_id)
            if found is None or found[1].type != "node":
                raise OperationRejected("Knoten existiert nicht")
            return _set(building, op, op.node_id, "position", op.position, op.meta, run)
        case ConfirmMeasurement():
            return _confirm(building, op)
        case CalibrateScale():
            return _calibrate(building, op, run)
        case ResolveConflict():
            return _resolve(building, op, run)


def apply_operation(building: Building, op: Operation, run: Run | None = None) -> Building:
    """Wendet eine Operation an oder wirft OperationRejected. `building` bleibt unverändert.

    Die Basisrevision prüft `history`. Ergebnis für pipeline/assistant kann ein
    Building sein, das nur einen neuen Conflict enthält. `run` trägt den Zusammenhang
    eines ganzen Vorschlags; ohne ihn zählt nur der aktuelle Stand.
    """
    run = Run() if run is None else run
    run.raised = run.repeated = None
    for conflict in building.conflicts if not run.known else ():
        run.remember(conflict)
    if op.author == "user" and op.user_id is None:
        raise OperationRejected("Nutzeroperation ohne user_id")
    if op.author != "user" and (isinstance(op, USER_ONLY) or op.confirm_supersede):
        raise OperationRejected("Nur als Nutzeraktion zulässig")
    try:
        result = _dispatch(building, op, run)
        found = violations(result, building)
        broken = [v for v in found if v.invariant == 7]
        if broken and op.author == "user" and op.confirm_supersede and isinstance(
                op, (SetAttribute, MoveNode, ResolveConflict, SplitWall)):
            ids = {v.element_id for v in broken}
            # nur bereits bestehende Masse dürfen ungültig werden
            old = {m.id for level in building.levels for m in level.measurements}
            if ids <= old:
                for level in result.levels:
                    result = _with_level(result, replace(level, measurements=tuple(
                        replace(m, status="superseded") if m.id in ids else m for m in level.measurements)))
                found = violations(result, building)
        removed = element_ids(building) - element_ids(result)
        if removed:
            result = replace(result, **retired(result, removed))
    except ValidationError as error:
        raise OperationRejected(f"Schemaverletzung: {error}") from error
    if found:
        raise OperationRejected("Invariante verletzt", tuple(found))
    return result
