"""Schema 1.0: unveränderliche Entitäten."""

from __future__ import annotations

import hashlib
from base64 import b64decode, b64encode
from collections.abc import Iterable, Iterator
from functools import lru_cache
from typing import Annotated, Any, Generic, Literal, TypeVar

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

from . import tolerances as lim
from .tolerances import MAX_MM, MEASUREMENT_TOLERANCE_MM

SCHEMA_VERSION: Literal["1.0"] = "1.0"

Method = Literal[
    "manual", "user_measurement", "device_scan", "floorplan_annotation",
    "floorplan_extraction", "photogrammetry", "ai_estimate", "default_assumption",
]
Verification = Literal["unverified", "user_confirmed", "measured"]
Author = Literal["user", "pipeline", "assistant"]
ScaleStatus = Literal["calibrated", "uncalibrated"]
Side = Literal["left", "right"]
WallKind = Literal["exterior", "interior", "unknown"]
Alignment = Literal["center", "left", "right"]
OpeningKind = Literal["door", "window", "passage"]
Hinge = Literal["start_left", "start_right", "end_left", "end_right"]
SlabKind = Literal["floor", "ceiling"]
FixedKind = Literal["column", "shaft", "kitchen", "sanitary", "radiator", "other"]
Completeness = Literal["complete", "partial"]


class Frozen(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", strict=True, allow_inf_nan=False,
        alias_generator=to_camel, populate_by_name=True,
    )


Id = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")]
Timestamp = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,9})?Z$")]
Text = Annotated[str, Field(max_length=lim.MAX_TEXT)]
Mm = Annotated[int, Field(ge=-MAX_MM, le=MAX_MM)]
PosMm = Annotated[int, Field(gt=0, le=MAX_MM)]
NonNegMm = Annotated[int, Field(ge=0, le=MAX_MM)]
# -0.0 wird zu 0.0, damit gleiche Werte gleich serialisiert werden
Confidence = Annotated[float, Field(ge=0.0, le=1.0), AfterValidator(lambda v: v + 0.0)]


class Point(Frozen):
    x: Mm
    y: Mm

    @property
    def xy(self) -> tuple[int, int]:
        return (self.x, self.y)


class Provenance(Frozen):
    method: Method
    created_at: Timestamp
    source_id: Id | None = None
    pipeline_version: Text | None = None
    time_range_ms: tuple[NonNegMm, NonNegMm] | None = None


class Meta(Frozen):
    provenance: Provenance
    confidence: Confidence
    verification: Verification = "unverified"

    @property
    def protected(self) -> bool:
        """Für pipeline/assistant unantastbar (Invariante 6)."""
        return self.verification != "unverified" or self.provenance.method in ("manual", "user_measurement")


T = TypeVar("T")


class Sourced(Meta, Generic[T]):
    value: T


class BoundarySegment(Frozen):
    """Abschnitt einer Wandseite; von/bis sind Knoten auf der Wandachse."""

    wall_id: Id
    side: Side
    from_node: Id
    to_node: Id


Outline = Annotated[tuple[Point, ...], Field(max_length=lim.MAX_RING_POINTS)]
Ring = Annotated[tuple[BoundarySegment, ...], Field(max_length=lim.MAX_RING_POINTS)]
Rings = Annotated[tuple[Ring, ...], Field(max_length=lim.MAX_RINGS)]


class Element(Frozen):
    id: Id
    existence: Meta


class Node(Element):
    type: Literal["node"] = "node"
    position: Sourced[Point]


class Wall(Element):
    type: Literal["wall"] = "wall"
    start_node: Id
    end_node: Id
    thickness: Sourced[PosMm]
    height: Sourced[PosMm]
    alignment: Sourced[Alignment]
    kind: Sourced[WallKind]


class Opening(Element):
    type: Literal["opening"] = "opening"
    host_wall: Id
    kind: Sourced[OpeningKind]
    offset: Sourced[NonNegMm]
    width: Sourced[PosMm]
    height: Sourced[PosMm]
    sill_height: Sourced[NonNegMm]
    hinge: Sourced[Hinge] | None = None


class Space(Element):
    type: Literal["space"] = "space"
    name: Sourced[Text]
    usage: Sourced[Text]
    boundary: Sourced[Rings]
    """Erster Ring aussen (gegen den Uhrzeigersinn), weitere sind Löcher."""


class Slab(Element):
    type: Literal["slab"] = "slab"
    kind: Sourced[SlabKind]
    outline: Sourced[Outline]
    thickness: Sourced[PosMm]


class Stair(Element):
    type: Literal["stair"] = "stair"
    from_level: Id
    to_level: Id
    outline: Sourced[Outline]


class FixedElement(Element):
    type: Literal["fixed_element"] = "fixed_element"
    kind: Sourced[FixedKind]
    outline: Sourced[Outline]
    height: Sourced[PosMm]
    base_height: Sourced[Mm]


class NodeRef(Frozen):
    ref: Literal["node"] = "node"
    node_id: Id


class WallSideRef(Frozen):
    ref: Literal["wall_side"] = "wall_side"
    wall_id: Id
    side: Side


class OpeningEdgeRef(Frozen):
    ref: Literal["opening_edge"] = "opening_edge"
    opening_id: Id
    edge: Literal["start", "end", "bottom", "top"]


class SurfaceRef(Frozen):
    ref: Literal["surface"] = "surface"
    surface: Literal["floor", "ceiling"]


Ref = Annotated[NodeRef | WallSideRef | OpeningEdgeRef | SurfaceRef, Field(discriminator="ref")]


class Measurement(Element):
    """Herkunft und Verifikation des Masses stehen an `value`."""

    type: Literal["measurement"] = "measurement"
    kind: Literal["distance", "height"]
    first: Ref
    second: Ref
    value: Sourced[PosMm]
    tolerance: Annotated[int, Field(ge=0, le=lim.MAX_TOLERANCE_MM)] = MEASUREMENT_TOLERANCE_MM
    status: Literal["active", "superseded"] = "active"


class MaterialAssignment(Element):
    """Zielfläche: entweder slab_id oder wall_id mit side."""

    type: Literal["material"] = "material"
    slab_id: Id | None = None
    wall_id: Id | None = None
    side: Side | None = None
    space_id: Id | None = None
    material_ref: Sourced[Text]


Item = Node | Wall | Opening | Space | Slab | Stair | FixedElement | Measurement | MaterialAssignment


def _by_id(items: tuple[Any, ...]) -> tuple[Any, ...]:
    return tuple(sorted(items, key=lambda i: i.id))


ById = AfterValidator(_by_id)


class Level(Element):
    type: Literal["level"] = "level"
    index: Sourced[Annotated[int, Field(ge=-1000, le=1000)]]
    elevation: Sourced[Mm]
    default_height: Sourced[PosMm]
    scale_status: Sourced[ScaleStatus]
    completeness: Sourced[Completeness]
    scale_stamp: Text = ""
    """Massstabsstand; nur CalibrateScale ändert ihn. Ältere Vorschläge werden gesperrt."""
    nodes: Annotated[tuple[Node, ...], Field(max_length=lim.MAX_NODES_PER_LEVEL), ById] = ()
    walls: Annotated[tuple[Wall, ...], Field(max_length=lim.MAX_WALLS_PER_LEVEL), ById] = ()
    openings: Annotated[tuple[Opening, ...], Field(max_length=lim.MAX_OPENINGS_PER_LEVEL), ById] = ()
    spaces: Annotated[tuple[Space, ...], Field(max_length=lim.MAX_SPACES_PER_LEVEL), ById] = ()
    slabs: Annotated[tuple[Slab, ...], Field(max_length=lim.MAX_SLABS_PER_LEVEL), ById] = ()
    stairs: Annotated[tuple[Stair, ...], Field(max_length=lim.MAX_STAIRS_PER_LEVEL), ById] = ()
    fixed_elements: Annotated[tuple[FixedElement, ...], Field(max_length=lim.MAX_FIXED_PER_LEVEL), ById] = ()
    measurements: Annotated[tuple[Measurement, ...], Field(max_length=lim.MAX_MEASUREMENTS_PER_LEVEL), ById] = ()
    materials: Annotated[tuple[MaterialAssignment, ...], Field(max_length=lim.MAX_MATERIALS_PER_LEVEL), ById] = ()

    def items(self) -> Iterator[Item]:
        for name in COLLECTIONS.values():
            yield from getattr(self, name)


#: Elementtyp -> Sammlung in Level
COLLECTIONS: dict[str, str] = {
    "node": "nodes", "wall": "walls", "opening": "openings", "space": "spaces",
    "slab": "slabs", "stair": "stairs", "fixed_element": "fixed_elements",
    "measurement": "measurements", "material": "materials",
}

AnyElement = Annotated[Item | Level, Field(discriminator="type")]


class Source(Frozen):
    id: Id
    kind: Literal["floorplan", "photo", "video", "scan", "document", "other"]
    status: Literal["active", "deleted"] = "active"


Ids = Annotated[tuple[Id, ...], Field(max_length=lim.MAX_LEVEL_POINTS)]


class Placement(Frozen):
    """Wovon die Lage eines gelöschten Elements abhängt; sonst nichts vom Element."""

    nodes: Ids = ()
    walls: Ids = ()
    openings: Ids = ()
    slabs: Ids = ()
    scale_stamp: Text = ""
    offset: NonNegMm | None = None
    width: PosMm | None = None
    """Mit offset: Abschnitt auf der (einzigen) Wand."""

    def ids(self) -> set[str]:
        return {*self.nodes, *self.walls, *self.openings, *self.slabs}


FewPoints = Annotated[tuple[Point, ...], Field(max_length=2)]


class Sighting(Frozen):
    """Eine Beobachtung eines Elements, ohne dessen Inhalte."""

    element_type: Text
    level_id: Id
    calibrated: bool = False
    scale_stamp: Text = ""
    recalibrated: bool = False
    """War schon kalibriert und wurde umgerechnet: ein Lauf kann noch im früheren Massstab liegen."""
    geometry: FewPoints = ()
    """Knoten: Punkt. Wand, Öffnung, Mass: Endpunkte. Sonst achsparallele Hülle."""
    center: Point | None = None
    form: Annotated[tuple[NonNegMm, ...], Field(max_length=2)] = ()
    """Schwerpunkt der konvexen Hülle sowie ihr Durchmesser und Fläche je Durchmesser: unabhängig von der Drehung."""
    around: Annotated[tuple[Point, ...], Field(max_length=lim.AROUND_COMPARED)] = ()
    """Nächste Knoten der Umgebung im selben Koordinatensystem."""
    host: FewPoints = ()
    """Endpunkte der Wirtswand einer Öffnung."""
    size: PosMm | None = None
    edges: Annotated[tuple[Point, ...], Field(max_length=2 * lim.EDGES_STORED)] = ()
    """Treppe und festes Element: längste Aussenkanten als Punktpaare."""

    def weight(self) -> int:
        return len(self.geometry) + len(self.around) + len(self.host) + len(self.edges)


Certainty = Literal["certain", "likely", "uncertain"]
Reason = Literal[
    "same_id", "same_place", "same_surroundings", "few_surroundings", "moved", "same_host", "same_shape",
    "other_shape", "other_type", "on_edge", "other_scale", "same_level", "other_level", "same_source", "other_source",
    "unknown_source"]


class Deletion(Frozen):
    """Logische Identität eines gelöschten Elements über alle Läufe."""

    id: Id
    element_id: Id
    element_type: Text
    level_id: Id
    provenance: Provenance
    user_id: Id
    deleted_at: Timestamp
    placement: Placement | None = None
    """Daraus folgt die heutige Lage, wenn Wirtswand oder Knoten verschoben wurden."""
    sightings: Annotated[tuple[Sighting, ...], Field(max_length=lim.MAX_SIGHTINGS)] = ()
    """Die erste stammt vom Löschen, weitere aus Verschiebungen und abgelehnten Konflikten."""


AttrValue = Mm | Text | Point | Outline | Rings | None


class Conflict(Frozen):
    id: Id
    kind: Literal["value", "existence"]
    element_id: Id
    element_type: Text
    level_id: Id | None = None
    field: Text | None = None
    existing_element: AnyElement | None = None
    """Stand des Elements, dessen Löschung vorgeschlagen wurde."""
    existing: Sourced[AttrValue] | None = None
    proposed: Sourced[AttrValue] | None = None
    proposed_element: AnyElement | None = None
    deletion_id: Id | None = None
    """Löschvermerk, dem die vorgeschlagene Neuanlage widerspricht oder widersprechen könnte."""
    certainty: Certainty | None = None
    reasons: tuple[Reason, ...] = ()
    sighting: Sighting | None = None
    scale_stamp: Text | None = None
    """Massstabsstand der Etage, in dem der Vorschlag steht."""
    resolution: Literal["keep_existing", "take_proposed"] | None = None
    status: Literal["open", "resolved"] = "open"


class Georeference(Frozen):
    latitude: Annotated[float, Field(ge=-90, le=90), AfterValidator(lambda v: v + 0.0)]
    longitude: Annotated[float, Field(ge=-180, le=180), AfterValidator(lambda v: v + 0.0)]
    north_angle_deg: Annotated[float, Field(ge=0, lt=360), AfterValidator(lambda v: v + 0.0)]


@lru_cache(maxsize=4)
def _hashes(packed: str) -> frozenset[bytes]:
    raw, size = b64decode(packed, validate=True), lim.RETIRED_BYTES
    if len(raw) % size:
        raise ValueError("Unvollständige Prüfsumme")
    return frozenset(raw[k:k + size] for k in range(0, len(raw), size))


def _packed(value: str) -> str:
    _hashes(value)
    return value


class Building(Frozen):
    schema_version: Literal["1.0"] = SCHEMA_VERSION
    id: Id
    name: Text
    georeference: Sourced[Georeference] | None = None
    levels: Annotated[tuple[Level, ...], Field(max_length=lim.MAX_LEVELS), ById] = ()
    sources: Annotated[tuple[Source, ...], Field(max_length=lim.MAX_SOURCES), ById] = ()
    deletions: Annotated[tuple[Deletion, ...], Field(max_length=lim.MAX_DELETIONS), ById] = ()
    conflicts: Annotated[tuple[Conflict, ...], Field(max_length=lim.MAX_CONFLICTS), ById] = ()
    retired_ids: Annotated[tuple[Id, ...], Field(max_length=lim.MAX_RETIRED_IDS), AfterValidator(lambda v: tuple(sorted(set(v))))] = ()
    """Entfernte Element-IDs; werden nie für etwas anderes wiederverwendet. Prüfen mit `is_retired`."""
    retired_hashes: Annotated[str, Field(max_length=4 * -(-lim.MAX_RETIRED_HASHES * lim.RETIRED_BYTES // 3),
                                         pattern=r"^[A-Za-z0-9+/]*={0,2}$"), AfterValidator(_packed)] = ""
    """Ältere entfernte IDs, verdichtet: sortierte Anfänge ihrer SHA-256-Summen, Base64."""

    def is_retired(self, element_id: str) -> bool:
        return element_id in self.retired_ids or _retired_hash(element_id) in _hashes(self.retired_hashes)

    @model_validator(mode="after")
    def _totals(self) -> Building:
        """Summengrenzen; greifen vor jeder Geometrieprüfung."""
        elements = total = 0
        for level in self.levels:
            elements += sum(len(getattr(level, name)) for name in COLLECTIONS.values())
            points = sum(len(ring) for s in level.spaces for ring in s.boundary.value)
            outlined: tuple[Slab | Stair | FixedElement, ...] = (*level.slabs, *level.stairs, *level.fixed_elements)
            points += sum(len(x.outline.value) for x in outlined)
            if points > lim.MAX_LEVEL_POINTS:
                raise ValueError("Zu viele Begrenzungs- und Umrisspunkte in einer Etage")
            total += points
        if elements > lim.MAX_ELEMENTS:
            raise ValueError("Zu viele Elemente im Gebäude")
        if total > lim.MAX_BUILDING_POINTS:
            raise ValueError("Zu viele Begrenzungs- und Umrisspunkte im Gebäude")
        if sum(conflict_weight(c) for c in self.conflicts) > lim.MAX_CONFLICT_POINTS:
            raise ValueError("Zu viele Punkte in Konflikten")
        if sum(sum(s.weight() for s in d.sightings) + (len(d.placement.ids()) if d.placement else 0)
               for d in self.deletions) > lim.MAX_DELETION_POINTS:
            raise ValueError("Zu viele Punkte und Bezüge in Löschvermerken")
        return self


def _retired_hash(element_id: str) -> bytes:
    return hashlib.sha256(element_id.encode()).digest()[:lim.RETIRED_BYTES]


def retired(building: Building, more: Iterable[str]) -> dict[str, Any]:
    """Felder von `building` mit weiteren gesperrten IDs. Passen sie nicht mehr im Klartext, werden alle verdichtet."""
    names = {*building.retired_ids, *more}
    if len(names) <= lim.MAX_RETIRED_IDS:
        return {"retired_ids": tuple(names), "retired_hashes": building.retired_hashes}
    packed = b"".join(sorted(_hashes(building.retired_hashes) | set(map(_retired_hash, names))))
    return {"retired_ids": (), "retired_hashes": b64encode(packed).decode()}


def points_of(value: Any) -> int:
    match value:
        case Space():
            return points_of(value.boundary.value)
        case Slab() | Stair() | FixedElement():
            return len(value.outline.value)
        case tuple():
            return sum(points_of(v) if isinstance(v, tuple) else 1 for v in value)
    return 0


def conflict_weight(c: Conflict) -> int:
    return (points_of(c.existing_element) + points_of(c.proposed_element)
            + (points_of(c.existing.value) if c.existing else 0) + (points_of(c.proposed.value) if c.proposed else 0))


def element_ids(building: Building) -> set[str]:
    return {e.id for level in building.levels for e in (level, *level.items())}


M = TypeVar("M", bound=BaseModel)


def replace(obj: M, **changes: Any) -> M:
    """Kopie mit Änderungen, vollständig neu validiert (anders als model_copy)."""
    return type(obj).model_validate({**dict(obj), **changes})


def attributes(element: Element) -> Iterator[tuple[str, Sourced[Any]]]:
    for name in type(element).model_fields:
        value = getattr(element, name)
        if isinstance(value, Sourced):
            yield name, value


def is_protected(element: Element) -> bool:
    return element.existence.protected or any(v.protected for _, v in attributes(element))
