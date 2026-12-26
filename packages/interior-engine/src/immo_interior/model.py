"""Scene Graph der Einrichtung: eigene Revisionen, Verweise auf das Building Model nur per ID."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from types import MappingProxyType
from typing import Annotated, Any, Literal

from immo_model.model import Building, Frozen, Id, Mm, NonNegMm, PosMm, Side, Text
from immo_model.serialization import model_hash
from pydantic import AfterValidator, Field, WrapSerializer, model_validator

from . import limits as lim
from .catalog import CATALOG_VERSION

Author = Literal["user", "assistant"]
# eine Nachkommastelle, 360 wird 0
Degrees = Annotated[float, Field(ge=0, lt=360), AfterValidator(lambda v: round(v, 1) % 360 + 0.0)]
Lumens = Annotated[int, Field(ge=1, le=20_000)]
Kelvin = Annotated[int, Field(ge=1800, le=6500)]


class InteriorRejected(Exception):
    def __init__(self, code: str, message: str, violations: tuple[Violation, ...] = ()) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.violations = violations


class Pose(Frozen):
    """Mitte der Grundfläche und Unterkante über dem Boden. Bei 0 Grad zeigt die Vorderseite nach -Y."""

    x: Mm
    y: Mm
    z: NonNegMm = 0
    rotation_deg: Degrees = 0.0


class FurnitureParams(Frozen):
    width: PosMm | None = None
    depth: PosMm | None = None
    height: PosMm | None = None
    material_id: Id | None = None


class FurnitureInstance(Frozen):
    id: Id
    item_id: Id
    catalog_version: Text = CATALOG_VERSION
    pose: Pose
    params: FurnitureParams = FurnitureParams()
    locked: bool = False


class LightFixture(Frozen):
    id: Id
    item_id: Id
    catalog_version: Text = CATALOG_VERSION
    pose: Pose
    lumens: Lumens
    kelvin: Kelvin


class SurfaceTarget(Frozen):
    """Wand mit wallId und side; Boden und Decke des Raums, wahlweise mit slabId."""

    surface: Literal["wall", "floor", "ceiling"]
    wall_id: Id | None = None
    side: Side | None = None
    slab_id: Id | None = None

    @model_validator(mode="after")
    def _shape(self) -> SurfaceTarget:
        wall = self.surface == "wall"
        if wall != (self.wall_id is not None) or wall != (self.side is not None) or (wall and self.slab_id):
            raise ValueError("Wandflächen brauchen wallId und side, andere Flächen haben beides nicht")
        return self


class SurfaceOverride(Frozen):
    """Gestaltungswunsch; das Bestandsmaterial im Building Model bleibt unberührt."""

    target: SurfaceTarget
    material_id: Id


class RoomDesign(Frozen):
    furniture: Annotated[tuple[FurnitureInstance, ...], Field(max_length=lim.MAX_FURNITURE_PER_ROOM)] = ()
    lights: Annotated[tuple[LightFixture, ...], Field(max_length=lim.MAX_LIGHTS_PER_ROOM)] = ()
    surfaces: Annotated[tuple[SurfaceOverride, ...], Field(max_length=lim.MAX_SURFACES_PER_ROOM)] = ()

    def objects(self) -> tuple[FurnitureInstance | LightFixture, ...]:
        return (*self.furniture, *self.lights)


class Budget(Frozen):
    limit: Annotated[int, Field(ge=1, le=lim.MAX_BUDGET)]
    currency: Literal["EUR"] = "EUR"


def _freeze(rooms: Mapping[str, RoomDesign]) -> Mapping[str, RoomDesign]:
    return MappingProxyType(dict(sorted(rooms.items())))


Rooms = Annotated[Mapping[Id, RoomDesign], Field(max_length=lim.MAX_ROOMS), AfterValidator(_freeze),
                  WrapSerializer(lambda rooms, handler: handler(dict(rooms)))]


class Variant(Frozen):
    schema_version: Literal["1.0"] = "1.0"
    id: Id
    name: Text
    building_id: Id
    building_revision_id: Id
    building_hash: Text
    """Hash des Modellstands, gegen den geprüft wurde; weicht er ab, ist RebaseVariant nötig."""
    revision: NonNegMm = 0
    budget: Budget | None = None
    rooms: Rooms = Field(default_factory=lambda: MappingProxyType({}))

    @model_validator(mode="after")
    def _objects(self) -> Variant:
        ids = [o.id for _, o in self.objects()]
        if len(ids) > lim.MAX_OBJECTS:
            raise ValueError("Zu viele Objekte in der Variante")
        if len(set(ids)) != len(ids):
            raise ValueError("Objekt-ID mehrfach vergeben")
        return self

    def objects(self) -> Iterator[tuple[str, FurnitureInstance | LightFixture]]:
        for space_id, room in self.rooms.items():
            for o in room.objects():
                yield space_id, o


def new_variant(variant_id: str, name: str, building: Building, building_revision_id: str) -> Variant:
    return Variant(id=variant_id, name=name, building_id=building.id, building_revision_id=building_revision_id,
                   building_hash=model_hash(building))


class WallAnchor(Frozen):
    """Mit dem Rücken an eine Wand; links und rechts aus Sicht eines Betrachters, der zur Wand schaut."""

    at: Literal["wall"] = "wall"
    wall_id: Id | None = None
    side: Side | None = None
    align: Literal["left", "center", "right", "corner"] = "center"
    opposite_to: Id | None = None
    """Bevorzugt die Wand gegenüber diesem Objekt."""


class CenterAnchor(Frozen):
    at: Literal["center"] = "center"


class BesideAnchor(Frozen):
    """Neben einem Objekt, Seiten aus Sicht eines Betrachters vor dessen Vorderseite."""

    at: Literal["beside"] = "beside"
    target: Id
    side: Literal["left", "right", "front", "behind"]
    gap: Annotated[int, Field(ge=0, le=5000)] = 0
    shift_percent: Annotated[int, Field(ge=-100, le=100)] = 0
    """Seitlicher Versatz in Prozent der Kante des Ziels."""
    facing: bool = False
    """Vorderseite zum Ziel."""
    tuck: bool = False
    """Sitz so weit wie möglich unter den Tisch schieben; nur mit facing, sonst ohne Wirkung."""


class OnAnchor(Frozen):
    """Gleiche Mitte: auf dem Ziel; Teppich darunter, Decken- und Wandobjekte darüber."""

    at: Literal["on"] = "on"
    target: Id


Anchor = Annotated[WallAnchor | CenterAnchor | BesideAnchor | OnAnchor, Field(discriminator="at")]

HardCode = Literal["not_calibrated", "outside_room", "too_high", "collides_wall", "collides_fixed", "collides_stair",
                   "collides_object", "door_swing"]
SoftCode = Literal["opening_blocked", "window_blocked", "access_blocked", "passage_narrow", "not_mounted", "budget"]


class Violation(Frozen):
    severity: Literal["hard", "soft"]
    code: HardCode | SoftCode
    space_id: Id | None = None
    instance_ids: tuple[Id, ...] = ()
    element_ids: tuple[Id, ...] = ()
    """Beteiligte Elemente des Building Models."""
    message: Text


class Orphan(Frozen):
    kind: Literal["space", "item", "material", "surface"]
    space_id: Id
    instance_id: Id | None = None
    reference: Text
    """Nicht mehr auflösbare ID."""


class BudgetReport(Frozen):
    status: Literal["none", "ok", "tight", "over", "locked"]
    """tight: nur die obere Preisspanne liegt über dem Rahmen. locked: Etage unkalibriert."""
    limit: int | None = None
    low: int | None = None
    high: int | None = None
    currency: Literal["EUR"] = "EUR"
    price_as_of: Text
    example_prices: Literal[True] = True


class Report(Frozen):
    valid: bool
    """Keine harten Verstösse, keine verwaisten Verweise, aktueller Modellstand."""
    stale: bool
    hard: tuple[Violation, ...] = ()
    soft: tuple[Violation, ...] = ()
    orphans: tuple[Orphan, ...] = ()
    budget: BudgetReport
    notes: tuple[Text, ...] = ()


def dump(model: Frozen) -> dict[str, Any]:
    out: dict[str, Any] = model.model_dump(mode="json", by_alias=True)
    return out
