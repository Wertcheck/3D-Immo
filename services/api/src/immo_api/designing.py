"""Einrichtung und Exporte im Rechenprozess (worker.py); reine Funktionen mit JSON-Werten."""

from __future__ import annotations

import json
from base64 import b64encode
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any, Literal

import immo_interior as interior
from immo_geometry import NotCalibrated, ObjectBox, UnknownElement, building_glb, plan_pdf, plan_svg
from immo_model.history import Revision
from immo_model.model import replace
from immo_model.serialization import model_hash
from pydantic import TypeAdapter, ValidationError

from .modeling import plain_errors
from .problems import Problem, not_found

_operation: TypeAdapter[interior.Operation] = TypeAdapter(interior.Operation)
#: Setzt ausschliesslich der Server.
SERVER_FIELDS = frozenset({"author", "buildingRevisionId", "building_revision_id"})
NOTICE = "unverbindlich, kein Aufmass"


@contextmanager
def _guarded() -> Iterator[None]:
    try:
        yield
    except interior.InteriorRejected as error:
        raise Problem(422, f"Abgewiesen: {error.message[:500]}", code=error.code,
                      violations=[interior.dump(v) for v in error.violations[:20]]) from None
    except NotCalibrated:
        raise Problem(422, "Etage ohne Massstab, Export gesperrt", code="not_calibrated") from None
    except UnknownElement:
        raise not_found() from None
    except ValidationError as error:
        raise Problem(422, "Ungültige Eingabe", errors=plain_errors(error)) from None


def _view(variant: interior.Variant, head: Revision) -> dict[str, Any]:
    building = head.snapshot
    return {"variant": interior.dump(variant), "resolved": interior.dump(interior.resolve(variant, building)),
            "report": interior.dump(interior.check(variant, building))}


def parts(variant: dict[str, Any]) -> dict[tuple[str, str], str]:
    """Teile einer Variante für das Löschjournal: Möbel und Leuchten (`item`), gesetzte Oberflächen (`surface`); jeweils
    mit Artikel oder Material."""
    out: dict[tuple[str, str], str] = {}
    for space, room in (variant.get("rooms") or {}).items():
        for item in (*room.get("furniture", ()), *room.get("lights", ())):
            out["item", item["id"]] = item["itemId"]
        for surface in room.get("surfaces", ()):
            out["surface", _surface(space, surface["target"])] = surface["materialId"]
    return out


def _surface(space: str, target: dict[str, Any]) -> str:
    return ":".join((space, target["surface"], *(str(target[k]) for k in ("wallId", "side", "slabId") if target.get(k))))


def removed(operations: Sequence[dict[str, Any]]) -> set[tuple[str, str]]:
    """Was die Operationen ausdrücklich entfernen, auch wenn unter derselben ID danach etwas Neues entsteht."""
    out: set[tuple[str, str]] = set()
    for raw in operations:
        if raw["type"] not in ("RemoveFurniture", "RemoveLight", "ClearSurface"):
            continue
        o = interior.dump(_operation.validate_json(json.dumps(
            {k: v for k, v in raw.items() if k not in SERVER_FIELDS} | {"author": "user"})))  # beide Schreibweisen
        if o["type"] != "ClearSurface":
            out.add(("item", o["id"]))
        else:
            out.add(("surface", _surface(o["spaceId"], o["target"])))
    return out


def parsed(document: str) -> dict[str, Any]:
    """Gespeicherte Variante, gegen das Schema geprüft."""
    return interior.dump(interior.Variant.model_validate_json(document))


def without(document: str, gone: set[tuple[str, str]]) -> dict[str, Any]:
    """Nächste Revision ohne die genannten Teile (Wiederherstellung mit Löschjournal)."""
    variant = interior.dump(interior.Variant.model_validate_json(document))
    for space, room in list(variant["rooms"].items()):
        for name in ("furniture", "lights", "surfaces"):
            room[name] = [x for x in room[name] if not gone & set(parts({"rooms": {space: {name: [x]}}}))]
        if not any(room[name] for name in ("furniture", "lights", "surfaces")):
            del variant["rooms"][space]
    variant["revision"] += 1
    return interior.dump(interior.Variant.model_validate_json(json.dumps(variant)))


def create(variant_id: str, name: str, head_document: str) -> dict[str, Any]:
    head = Revision.model_validate_json(head_document)
    with _guarded():
        return interior.dump(interior.new_variant(variant_id, name, head.snapshot, head.id))


def duplicate(document: str, variant_id: str, name: str) -> dict[str, Any]:
    with _guarded():
        return interior.dump(replace(interior.Variant.model_validate_json(document),
                                     id=variant_id, name=name, revision=0))


def view(document: str, head_document: str) -> dict[str, Any]:
    return _view(interior.Variant.model_validate_json(document), Revision.model_validate_json(head_document))


def operate(document: str, head_document: str, operations: list[dict[str, Any]], assistant: bool) -> dict[str, Any]:
    head = Revision.model_validate_json(head_document)
    parsed = []
    with _guarded():
        for raw in operations:
            data = {k: v for k, v in raw.items() if k not in SERVER_FIELDS}
            data["author"] = "assistant" if assistant else "user"
            if data.get("type") == "RebaseVariant":
                data["buildingRevisionId"] = head.id
            parsed.append(_operation.validate_json(json.dumps(data)))
        variant = interior.apply(interior.Variant.model_validate_json(document), head.snapshot, *parsed)
    return _view(variant, head)


def restored(document: str, revision: int, head_document: str) -> dict[str, Any]:
    """Früherer Stand unter neuer Revisionsnummer, sonst unverändert."""
    return _view(replace(interior.Variant.model_validate_json(document), revision=revision),
                 Revision.model_validate_json(head_document))


def suggest(document: str, head_document: str, space_id: str, wishes: dict[str, Any]) -> dict[str, Any]:
    with _guarded():
        return interior.dump(interior.suggest(
            interior.Variant.model_validate_json(document), Revision.model_validate_json(head_document).snapshot,
            space_id, interior.Wishes.model_validate_json(json.dumps(wishes))))


def _surface_key(surface: dict[str, Any]) -> str:
    """Schlüssel von `immo_geometry.building_glb`."""
    if surface["surface"] == "wall":
        return f"wall:{surface['wallId']}:{surface['side']}"
    return f"{surface['surface']}:{surface['spaceId']}"


def _annotated(glb: bytes, revision: str) -> bytes:
    """Ergänzt Revision, Massstabsstatus und Hinweis im JSON-Teil (`asset.extras`)."""
    length = int.from_bytes(glb[12:16], "little")
    document = json.loads(glb[20:20 + length])
    document["asset"]["extras"] = {"revision": revision, "scale": "calibrated", "notice": NOTICE}
    text = json.dumps(document, separators=(",", ":"), sort_keys=True).encode()
    text += b" " * (-len(text) % 4)
    rest = glb[20 + length:]
    return (glb[:8] + (20 + len(text) + len(rest)).to_bytes(4, "little") + len(text).to_bytes(4, "little")
            + glb[16:20] + text + rest)


def render(kind: Literal["plan_svg", "plan_pdf", "model_glb"], head_document: str, level_id: str | None = None,
           document: str | None = None, title: str | None = None) -> str:
    """Abgeleitete Datei (Base64) ohne Element- und Quell-IDs. `title` ersetzt den Namen des Gebäudes."""
    head = Revision.model_validate_json(head_document)
    building = head.snapshot
    shown = building if title is None else replace(building, name=title)
    with _guarded():
        if kind == "model_glb":
            surfaces, objects = {}, []
            if document is not None:
                variant = interior.Variant.model_validate_json(document)
                if variant.building_hash != model_hash(building):
                    raise Problem(409, "Variante beruht auf einem älteren Modellstand, zuerst umstellen",
                                  code="stale_building")
                resolved = interior.resolve(variant, building)
                surfaces = {_surface_key(s): s["color"] for s in resolved.surfaces}
                objects = [ObjectBox(**o) for o in resolved.objects]
            data = _annotated(building_glb(shown, surfaces=surfaces, objects=objects), head.id)
        else:
            assert level_id is not None
            data = (plan_pdf(shown, level_id, revision=head.id) if kind == "plan_pdf"
                    else plan_svg(shown, level_id, revision=head.id).encode())
    return b64encode(data).decode()
