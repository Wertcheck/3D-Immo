"""Neutrale Ausgabe für Viewer und Export; kennt weder Mesh noch Renderer."""

from __future__ import annotations

from typing import Any

from immo_model.model import Building, Frozen, Id

from .catalog import items_by_id, materials_by_id
from .model import Variant
from .room import Rooms, body_of
from .rules import bodies_in, hard_violations, surface_exists


class ResolvedInstance(Frozen):
    """Gehört zum Eintrag gleicher Position in `objects`."""

    id: Id
    space_id: Id
    level_id: Id
    item_id: Id
    material_id: Id
    valid: bool


class Resolved(Frozen):
    objects: tuple[dict[str, Any], ...]
    """Schlüssel genau wie immo_geometry.ObjectBox; x, y = Mitte, z = Unterkante über Gebäudenull."""
    instances: tuple[ResolvedInstance, ...]
    surfaces: tuple[dict[str, Any], ...]
    lights: tuple[dict[str, Any], ...]
    omitted: tuple[Id, ...]
    """Verwaiste Objekte und solche auf unkalibrierten Etagen."""


def resolve(variant: Variant, building: Building) -> Resolved:
    rooms = Rooms(building)
    objects, instances, surfaces, lights, omitted = [], [], [], [], []
    for space_id, design in variant.rooms.items():
        room = rooms.get(space_id)
        if room is None:
            omitted += [o.id for o in design.objects()]
            continue
        bad = {i for v in hard_violations(room, bodies_in(variant, space_id)) for i in v.instance_ids}
        floor = room.level.elevation.value
        for o in design.objects():
            body = body_of(o)
            if body is None or not room.calibrated:
                omitted.append(o.id)
                continue
            wanted = o.params.material_id if hasattr(o, "params") else None
            material = materials_by_id().get(wanted or "") or materials_by_id()[body.item.styles["modern"]]
            objects.append({
                "x": o.pose.x, "y": o.pose.y, "z": floor + o.pose.z, "width": body.width, "depth": body.depth,
                "height": body.height, "rotation_deg": o.pose.rotation_deg, "color": material.rgb,
                "shape": body.item.shape})
            instances.append(ResolvedInstance(id=o.id, space_id=space_id, level_id=room.level.id, item_id=o.item_id,
                                              material_id=material.id, valid=o.id not in bad))
        if room.calibrated:
            lights += [{"id": x.id, "spaceId": space_id, "x": x.pose.x, "y": x.pose.y,
                        "z": floor + x.pose.z + items_by_id()[x.item_id].height.default // 2,
                        "lumens": x.lumens, "kelvin": x.kelvin}
                       for x in design.lights if x.item_id in items_by_id()]
        for s in design.surfaces:
            chosen = materials_by_id().get(s.material_id)
            if chosen is not None and surface_exists(room, s.target):
                surfaces.append({
                    "spaceId": space_id, "surface": s.target.surface, "wallId": s.target.wall_id,
                    "side": s.target.side, "slabId": s.target.slab_id, "materialId": chosen.id, "color": chosen.rgb,
                    "roughness": chosen.roughness, "metalness": chosen.metalness})
    return Resolved(objects=tuple(objects), instances=tuple(instances), surfaces=tuple(surfaces),
                    lights=tuple(lights), omitted=tuple(omitted))
