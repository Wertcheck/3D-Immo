"""Ergebnis der Analyse: Koordinaten der Quelle (px oder pt), Ursprung oben links, y nach unten."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

VERSION = "fp-0.1.0"

MAX_WALLS = 600
MAX_OPENINGS = 400
MAX_ROOMS = 100
MAX_RING = 200
MAX_ROOM_POINTS = 600
MAX_COORDINATE = 100_000.0


class PlanRejected(ValueError):
    """Die Datei wird nicht ausgewertet. Der Text ist für Nutzer bestimmt und enthält keine Planinhalte."""


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


Coordinate = Annotated[float, Field(ge=-MAX_COORDINATE, le=MAX_COORDINATE)]
Length = Annotated[float, Field(gt=0, le=MAX_COORDINATE)]
Score = Annotated[float, Field(ge=0, le=1)]
Number = Annotated[int, Field(ge=0)]


class Vertex(_Frozen):
    x: Coordinate
    y: Coordinate


class Wall(_Frozen):
    """Gerade Wand zwischen zwei benachbarten Knoten (Achse); an jedem Abzweig endet eine Wand."""

    start: Number
    end: Number
    thickness: Length
    exterior: bool | None
    """None: nicht entscheidbar, weil kein angrenzender Raum geschlossen ist."""
    confidence: Score


class Opening(_Frozen):
    wall: Number
    kind: Literal["door", "window", "passage"]
    offset: Annotated[float, Field(ge=0, le=MAX_COORDINATE)]
    width: Length
    confidence: Score


class Room(_Frozen):
    """Ringe aus Knotennummern; der erste ist aussen, weitere sind Löcher."""

    rings: Annotated[tuple[Annotated[tuple[Number, ...], Field(min_length=3, max_length=MAX_RING)], ...],
                     Field(min_length=1, max_length=16)]
    confidence: Score


class ScaleHint(_Frozen):
    """Im Plan gelesene Massstabsangabe. Nur ein Hinweis, wird nirgends angewendet."""

    ratio: Annotated[int, Field(ge=1, le=10_000)]
    mm_per_unit: Length


class Analysis(_Frozen):
    version: Annotated[str, Field(max_length=40)] = VERSION
    unit: Literal["px", "pt"]
    width: Length
    height: Length
    rotation_deg: Annotated[float, Field(ge=-45, le=45)] = 0.0
    """Erkannte Schräglage der Vorlage (im Uhrzeigersinn); `to_operations` richtet sie gerade."""
    vertices: Annotated[tuple[Vertex, ...], Field(max_length=2 * MAX_WALLS)] = ()
    walls: Annotated[tuple[Wall, ...], Field(max_length=MAX_WALLS)] = ()
    openings: Annotated[tuple[Opening, ...], Field(max_length=MAX_OPENINGS)] = ()
    rooms: Annotated[tuple[Room, ...], Field(max_length=MAX_ROOMS)] = ()
    scale_hints: Annotated[tuple[ScaleHint, ...], Field(max_length=8)] = ()
    warnings: Annotated[tuple[Annotated[str, Field(max_length=200)], ...], Field(max_length=16)] = ()

    @model_validator(mode="after")
    def _references(self) -> Analysis:
        count = len(self.vertices)
        if any(max(w.start, w.end) >= count or w.start == w.end for w in self.walls):
            raise ValueError("Wand verweist auf unbekannte Knoten")
        if any(o.wall >= len(self.walls) for o in self.openings):
            raise ValueError("Öffnung verweist auf unbekannte Wand")
        if any(v >= count for r in self.rooms for ring in r.rings for v in ring):
            raise ValueError("Raum verweist auf unbekannte Knoten")
        if sum(len(ring) for r in self.rooms for ring in r.rings) > MAX_ROOM_POINTS:
            raise ValueError("Zu viele Raumpunkte")
        return self
