"""Operationen auf einer Variante. Reine Funktionen; das Building Model wird nur gelesen."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Annotated, Any, Literal

from immo_model.model import Building, Frozen, Id, replace
from immo_model.serialization import model_hash
from pydantic import Field, ValidationError, model_validator

from . import limits as lim
from .catalog import CATALOG_VERSION, CatalogItem, items_by_id, materials_by_id
from .model import (
    Anchor, Author, Budget, Degrees, FurnitureInstance, FurnitureParams, InteriorRejected, Kelvin, LightFixture,
    Lumens, Pose, RoomDesign, SurfaceOverride, SurfaceTarget, Variant,
)
from .room import Room, Rooms, make_body, sizes
from .rules import bodies_in, fits, hard_violations, surface_exists
from .solver import base_height, poses


class OpBase(Frozen):
    author: Author
    """Setzt der Server aus der Identität, nie der Client."""


class Placing(OpBase):
    """Genau eines: feste Lage oder Anker, den der Solver auflöst."""

    pose: Pose | None = None
    anchor: Anchor | None = None

    @model_validator(mode="after")
    def _one(self) -> Placing:
        if (self.pose is None) == (self.anchor is None):
            raise ValueError("Genau eines von pose und anchor angeben")
        return self


class AddFurniture(Placing):
    type: Literal["AddFurniture"] = "AddFurniture"
    id: Id
    space_id: Id
    item_id: Id
    params: FurnitureParams = FurnitureParams()


class RemoveFurniture(OpBase):
    type: Literal["RemoveFurniture"] = "RemoveFurniture"
    id: Id


class MoveFurniture(Placing):
    type: Literal["MoveFurniture"] = "MoveFurniture"
    id: Id
    space_id: Id | None = None
    """Nur beim Wechsel in einen anderen Raum."""


class RotateFurniture(OpBase):
    type: Literal["RotateFurniture"] = "RotateFurniture"
    id: Id
    rotation_deg: Degrees


class SetFurnitureParams(OpBase):
    type: Literal["SetFurnitureParams"] = "SetFurnitureParams"
    id: Id
    params: FurnitureParams
    """Ersetzt alle Parameter."""


class LockFurniture(OpBase):
    type: Literal["LockFurniture"] = "LockFurniture"
    id: Id
    locked: bool


class SetSurface(OpBase):
    type: Literal["SetSurface"] = "SetSurface"
    space_id: Id
    target: SurfaceTarget
    material_id: Id


class ClearSurface(OpBase):
    type: Literal["ClearSurface"] = "ClearSurface"
    space_id: Id
    target: SurfaceTarget


class AddLight(Placing):
    type: Literal["AddLight"] = "AddLight"
    id: Id
    space_id: Id
    item_id: Id
    lumens: Lumens | None = None
    kelvin: Kelvin | None = None


class RemoveLight(OpBase):
    type: Literal["RemoveLight"] = "RemoveLight"
    id: Id


class SetLight(OpBase):
    type: Literal["SetLight"] = "SetLight"
    id: Id
    lumens: Lumens | None = None
    kelvin: Kelvin | None = None


class SetBudget(OpBase):
    type: Literal["SetBudget"] = "SetBudget"
    budget: Budget | None


class RebaseVariant(OpBase):
    """Auf den übergebenen Modellstand umstellen; muss die erste Operation sein."""

    type: Literal["RebaseVariant"] = "RebaseVariant"
    building_revision_id: Id


Operation = Annotated[
    AddFurniture | RemoveFurniture | MoveFurniture | RotateFurniture | SetFurnitureParams | LockFurniture
    | SetSurface | ClearSurface | AddLight | RemoveLight | SetLight | SetBudget | RebaseVariant,
    Field(discriminator="type"),
]
USER_ONLY = (LockFurniture, SetBudget, RebaseVariant)


def _reject(code: str, message: str) -> InteriorRejected:
    return InteriorRejected(code, message)


class _Run:
    def __init__(self, variant: Variant, building: Building) -> None:
        self.variant = variant
        self.building = building
        self.spaces = Rooms(building)
        self.touched: dict[str, str] = {}
        """Neu platzierte Objekte -> Raum."""

    def room(self, space_id: str, placing: bool = True) -> Room:
        room = self.spaces.get(space_id)
        if room is None:
            raise _reject("unknown_space", "Raum gibt es in diesem Modellstand nicht")
        if placing and not room.calibrated:
            raise _reject("not_calibrated", "Etage ist nicht kalibriert, Platzierung gesperrt")
        return room

    def design(self, space_id: str) -> RoomDesign:
        return self.variant.rooms.get(space_id, RoomDesign())

    def put(self, space_id: str, **changes: Any) -> None:
        design = replace(self.design(space_id), **changes)
        rooms = {**self.variant.rooms, space_id: design}
        if design == RoomDesign():
            del rooms[space_id]
        self.variant = replace(self.variant, rooms=rooms)

    def furniture(self, name: str, author: Author) -> tuple[str, FurnitureInstance]:
        for space_id, o in self.variant.objects():
            if o.id == name and isinstance(o, FurnitureInstance):
                if o.locked and author == "assistant":
                    raise _reject("locked", "Objekt ist gesperrt")
                return space_id, o
        raise _reject("unknown_object", "Möbel nicht gefunden")

    def light(self, name: str) -> tuple[str, LightFixture]:
        for space_id, o in self.variant.objects():
            if o.id == name and isinstance(o, LightFixture):
                return space_id, o
        raise _reject("unknown_object", "Leuchte nicht gefunden")

    def set_furniture(self, space_id: str, new: FurnitureInstance) -> None:
        self.put(space_id, furniture=tuple(new if f.id == new.id else f for f in self.design(space_id).furniture))

    def item(self, item_id: str, light: bool) -> CatalogItem:
        item = items_by_id().get(item_id)
        if item is None or (item.light is not None) != light:
            raise _reject("unknown_item", "Kein passender Katalogeintrag")
        return item

    def params(self, item: CatalogItem, params: FurnitureParams) -> None:
        for value, span in ((params.width, item.width), (params.depth, item.depth), (params.height, item.height)):
            if value is not None and not span.min <= value <= span.max:
                raise _reject("invalid_params", "Mass liegt ausserhalb des zulässigen Bereichs")
        self.material(params.material_id, "furniture")

    def material(self, material_id: str | None, use: str) -> None:
        if material_id is not None:
            material = materials_by_id().get(material_id)
            if material is None or use not in material.surfaces:
                raise _reject("unknown_material", "Kein passendes Material")

    def pose(self, op: Placing, name: str, space_id: str, item: CatalogItem, params: FurnitureParams | None) -> Pose:
        room = self.room(space_id)
        self.touched[name] = space_id
        if op.anchor is None:
            assert op.pose is not None
            if op.pose.z == 0 and "z" not in op.pose.model_fields_set and item.mount != "floor":
                return replace(op.pose, z=base_height(room, item, sizes(item, params)[2]))
            return op.pose
        others = {b.id: b for b in bodies_in(self.variant, space_id) if b.id != name}
        target = getattr(op.anchor, "target", None) or getattr(op.anchor, "opposite_to", None)
        if target is not None and target not in others:
            raise _reject("unknown_object", "Bezugsobjekt steht nicht in diesem Raum")
        for pose in poses(room, item, params, op.anchor, others):
            if fits(room, make_body(name, item, pose, params), list(others.values())):
                return pose
        raise _reject("no_space", "Am Anker ist kein zulässiger Platz")


def _apply(run: _Run, op: Operation) -> None:
    if op.author == "assistant" and isinstance(op, USER_ONLY):
        raise _reject("forbidden", "Nur für Nutzer")
    match op:
        case AddFurniture():
            item = run.item(op.item_id, light=False)
            run.params(item, op.params)
            pose = run.pose(op, op.id, op.space_id, item, op.params)
            new = FurnitureInstance(id=op.id, item_id=op.item_id, pose=pose, params=op.params)
            run.put(op.space_id, furniture=(*run.design(op.space_id).furniture, new))
        case RemoveFurniture():
            space_id, old = run.furniture(op.id, op.author)
            run.put(space_id, furniture=tuple(f for f in run.design(space_id).furniture if f.id != op.id))
            run.touched.pop(op.id, None)
        case MoveFurniture():
            space_id, old = run.furniture(op.id, op.author)
            target = op.space_id or space_id
            pose = run.pose(op, op.id, target, run.item(old.item_id, light=False), old.params)
            moved = replace(old, pose=pose)
            if target == space_id:
                run.set_furniture(space_id, moved)
            else:
                run.put(space_id, furniture=tuple(f for f in run.design(space_id).furniture if f.id != op.id))
                run.put(target, furniture=(*run.design(target).furniture, moved))
        case RotateFurniture():
            space_id, old = run.furniture(op.id, op.author)
            run.room(space_id)
            run.touched[op.id] = space_id
            run.set_furniture(space_id, replace(old, pose=replace(old.pose, rotation_deg=op.rotation_deg)))
        case SetFurnitureParams():
            space_id, old = run.furniture(op.id, op.author)
            run.room(space_id)
            run.params(run.item(old.item_id, light=False), op.params)
            run.touched[op.id] = space_id
            run.set_furniture(space_id, replace(old, params=op.params, catalog_version=CATALOG_VERSION))
        case LockFurniture():
            space_id, old = run.furniture(op.id, op.author)
            run.set_furniture(space_id, replace(old, locked=op.locked))
        case SetSurface():
            if not surface_exists(run.room(op.space_id, placing=False), op.target):
                raise _reject("unknown_surface", "Fläche gehört nicht zu diesem Raum")
            run.material(op.material_id, op.target.surface)
            rest = tuple(s for s in run.design(op.space_id).surfaces if s.target != op.target)
            run.put(op.space_id, surfaces=(*rest, SurfaceOverride(target=op.target, material_id=op.material_id)))
        case ClearSurface():
            surfaces = run.design(op.space_id).surfaces
            if all(s.target != op.target for s in surfaces):
                raise _reject("unknown_surface", "Für diese Fläche ist nichts gesetzt")
            run.put(op.space_id, surfaces=tuple(s for s in surfaces if s.target != op.target))
        case AddLight():
            item = run.item(op.item_id, light=True)
            assert item.light is not None
            pose = run.pose(op, op.id, op.space_id, item, None)
            light = LightFixture(id=op.id, item_id=op.item_id, pose=pose, lumens=op.lumens or item.light.lumens,
                                 kelvin=op.kelvin or item.light.kelvin)
            if light.lumens > item.light.max_lumens:
                raise _reject("invalid_params", "Lichtstrom zu hoch für diese Leuchte")
            run.put(op.space_id, lights=(*run.design(op.space_id).lights, light))
        case RemoveLight():
            space_id, _ = run.light(op.id)
            run.put(space_id, lights=tuple(x for x in run.design(space_id).lights if x.id != op.id))
            run.touched.pop(op.id, None)
        case SetLight():
            space_id, lamp = run.light(op.id)
            spec = run.item(lamp.item_id, light=True).light
            new_light = replace(lamp, lumens=op.lumens or lamp.lumens, kelvin=op.kelvin or lamp.kelvin)
            if spec is None or new_light.lumens > spec.max_lumens:
                raise _reject("invalid_params", "Lichtstrom zu hoch für diese Leuchte")
            run.put(space_id, lights=tuple(new_light if x.id == op.id else x for x in run.design(space_id).lights))
        case SetBudget():
            if op.budget is not None and not budget_open(run.variant, run.building):
                raise _reject("not_calibrated", "Etage ist nicht kalibriert, Budget gesperrt")
            run.variant = replace(run.variant, budget=op.budget)
        case RebaseVariant():
            raise _reject("invalid_operation", "RebaseVariant muss die erste Operation sein")


def budget_open(variant: Variant, building: Building) -> bool:
    """Gesperrt, solange keine Etage kalibriert ist oder Möbel auf einer unkalibrierten stehen."""
    status = {s.id: level.scale_status.value == "calibrated" for level in building.levels for s in level.spaces}
    return (any(level.scale_status.value == "calibrated" for level in building.levels)
            and all(status.get(space_id, True) for space_id, _ in variant.objects()))


def require_current(variant: Variant, building: Building) -> None:
    if building.id != variant.building_id or model_hash(building) != variant.building_hash:
        raise _reject("stale_building", "Modellstand hat sich geändert, zuerst RebaseVariant")


def _rebased(variant: Variant, building: Building, revision_id: str) -> Variant:
    if building.id != variant.building_id:
        raise _reject("wrong_building", "Variante gehört zu einem anderen Gebäude")
    return replace(variant, building_revision_id=revision_id, building_hash=model_hash(building))


def rebase(variant: Variant, building: Building, building_revision_id: str) -> Variant:
    """Umstellen ohne Verlust: Ungültiges und Verwaistes bleibt erhalten und steht danach in `check`."""
    return apply(variant, building, RebaseVariant(author="user", building_revision_id=building_revision_id))


def apply(variant: Variant, building: Building, *ops: Operation) -> Variant:
    """Alles oder nichts. Kein angefasstes Objekt darf am Ende hart verstossen."""
    if not ops:
        return variant
    if len(ops) > lim.MAX_OPERATIONS:
        raise _reject("too_many_operations", f"Höchstens {lim.MAX_OPERATIONS} Operationen")
    rest: Iterable[Operation] = ops
    if isinstance(ops[0], RebaseVariant):
        if ops[0].author != "user":
            raise _reject("forbidden", "Nur für Nutzer")
        variant, rest = _rebased(variant, building, ops[0].building_revision_id), ops[1:]
    else:
        require_current(variant, building)
    run = _Run(variant, building)
    try:
        for op in rest:
            _apply(run, op)
        result = replace(run.variant, revision=variant.revision + 1)
    except ValidationError as error:
        # ohne Eingabewerte, damit keine Nutzertexte in Meldungen landen
        raise _reject("invalid", "; ".join(e["msg"] for e in error.errors()[:3])) from None
    _require_valid(result, run.spaces, run.touched)
    return result


def _require_valid(variant: Variant, rooms: Rooms, touched: Mapping[str, str]) -> None:
    for space_id in sorted(set(touched.values())):
        room = rooms.get(space_id)
        assert room is not None
        found = hard_violations(room, bodies_in(variant, space_id), {k for k, v in touched.items() if v == space_id})
        if found:
            raise InteriorRejected("rule_violation", found[0].message, tuple(found))
