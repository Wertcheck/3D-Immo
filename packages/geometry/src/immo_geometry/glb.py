"""glTF 2.0 (GLB) in Metern, Y oben."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from math import sqrt
from struct import pack, unpack
from typing import Any

from immo_model import Building

from .common import NotCalibrated, is_calibrated
from .mesh import Part, Triangle, Vec, level_mesh
from .objects import RGB, ObjectBox, checked

COLORS: dict[str, RGB] = {
    "wall_left": (236, 233, 226), "wall_right": (236, 233, 226), "wall_edge": (205, 201, 192),
    "opening": (222, 217, 207), "floor": (196, 170, 136), "ceiling": (246, 246, 244),
    "fixed": (176, 182, 188), "stair": (160, 140, 118),
}
#: Name des Knotens in der Datei; fachlich neutral, damit eine Ansicht z. B. Decken ausblenden kann
GROUPS = {"wall_left": "walls", "wall_right": "walls", "wall_edge": "walls", "opening": "walls", "floor": "floors",
          "ceiling": "ceilings", "fixed": "fixed", "stair": "stairs", "object": "objects"}


def _linear(value: int) -> float:
    v = value / 255
    return round(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4, 6)


def _place(v: Vec) -> Vec:
    """mm, Z oben -> m, Y oben."""
    return v[0] / 1000, v[2] / 1000, -v[1] / 1000 + 0.0


class _Primitive:
    """Dreiecke einer Farbe; Ecken mit gleicher Lage und Normale werden geteilt."""

    def __init__(self) -> None:
        self.vertices: dict[bytes, int] = {}
        self.indices: list[int] = []

    def add(self, triangle: Triangle) -> None:
        a, b, c = (_place(v) for v in triangle)
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        n = (uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx)
        size = sqrt(n[0] ** 2 + n[1] ** 2 + n[2] ** 2)
        if size == 0:
            return
        # gerundet, damit ebene Nachbardreiecke dieselbe Ecke ergeben
        normal = [round(x / size, 4) + 0.0 for x in n]
        for p in (a, b, c):
            self.indices.append(self.vertices.setdefault(pack("<6f", *p, *normal), len(self.vertices)))


def building_glb(building: Building, *, surfaces: Mapping[str, RGB] | None = None,
                 objects: Sequence[ObjectBox] = ()) -> bytes:
    """Ganzes Gebäude als GLB. Enthält keine Element- oder Quell-IDs, Namen oder Herkunft.

    `surfaces` färbt Oberflächen: `wall:<wallId>:<left|right>`, `floor:<spaceId>`, `ceiling:<spaceId>`. Schlüssel ohne
    Gegenstück bleiben ohne Wirkung. Eine Etage ohne Massstab sperrt den Export.
    """
    if not all(is_calibrated(level) for level in building.levels):
        raise NotCalibrated("Etage ohne Massstab: glTF ist metrisch und deshalb gesperrt")
    colors = {key: checked(value) for key, value in (surfaces or {}).items()}
    groups: dict[str, dict[RGB, _Primitive]] = {}

    def add(part: str, color: RGB, triangles: Iterable[Triangle]) -> None:
        target = groups.setdefault(GROUPS[part], {}).setdefault(color, _Primitive())
        for triangle in triangles:
            target.add(triangle)

    for level in building.levels:
        for piece in level_mesh(building, level.id).parts:
            add(piece.part, colors.get(_surface(piece), COLORS[piece.part]), piece.triangles)
    for item in objects:
        for color, triangles in item.solids():
            add("object", color, triangles)
    return _pack(groups)


def _surface(piece: Part) -> str:
    if piece.part in ("wall_left", "wall_right"):
        return f"wall:{piece.element_id}:{piece.part[5:]}"
    return f"{piece.part}:{piece.element_id}"


def _pack(groups: dict[str, dict[RGB, _Primitive]]) -> bytes:
    data = bytearray()
    views: list[dict[str, Any]] = []
    accessors: list[dict[str, Any]] = []
    materials: dict[RGB, int] = {}
    meshes: list[dict[str, Any]] = []

    def view(content: bytes, target: int, **extra: int) -> int:
        views.append({"buffer": 0, "byteOffset": len(data), "byteLength": len(content), "target": target, **extra})
        data.extend(content)
        return len(views) - 1

    for name, by_color in sorted(groups.items()):
        primitives = []
        for color, p in sorted(by_color.items()):
            if not p.indices:
                continue
            points = [unpack("<3f", v[:12]) for v in p.vertices]
            vertices = view(b"".join(p.vertices), 34962, byteStride=24)
            indices = view(pack(f"<{len(p.indices)}I", *p.indices), 34963)
            count = len(points)
            accessors.extend([
                {"bufferView": vertices, "byteOffset": 0, "componentType": 5126, "count": count, "type": "VEC3",
                 "min": [min(q[i] for q in points) for i in range(3)],
                 "max": [max(q[i] for q in points) for i in range(3)]},
                {"bufferView": vertices, "byteOffset": 12, "componentType": 5126, "count": count, "type": "VEC3"},
                {"bufferView": indices, "byteOffset": 0, "componentType": 5125, "count": len(p.indices),
                 "type": "SCALAR"}])
            k = len(accessors)
            primitives.append({"attributes": {"POSITION": k - 3, "NORMAL": k - 2}, "indices": k - 1,
                               "material": materials.setdefault(color, len(materials))})
        if primitives:
            meshes.append({"name": name, "primitives": primitives})
    scene: dict[str, Any] = {"name": "building"}
    document: dict[str, Any] = {"asset": {"version": "2.0", "generator": "immo_geometry"}, "scene": 0,
                                "scenes": [scene]}
    if meshes:  # leere Listen sind in glTF nicht zulässig
        scene["nodes"] = list(range(len(meshes)))
        document |= {
            "nodes": [{"name": m["name"], "mesh": k} for k, m in enumerate(meshes)], "meshes": meshes,
            "materials": [{"pbrMetallicRoughness": {
                "baseColorFactor": [*(_linear(v) for v in color), 1.0], "metallicFactor": 0.0,
                "roughnessFactor": 0.9}} for color in materials],
            "accessors": accessors, "bufferViews": views, "buffers": [{"byteLength": len(data)}]}
    text = json.dumps(document, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()
    chunks = [(b"JSON", text + b" " * (-len(text) % 4))]
    if data:
        chunks.append((b"BIN\0", bytes(data) + b"\0" * (-len(data) % 4)))
    body = b"".join(pack("<I", len(c)) + kind + c for kind, c in chunks)
    return b"glTF" + pack("<II", 2, 12 + len(body)) + body
