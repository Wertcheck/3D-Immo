"""Kanonische JSON-Form und Hash."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from .invariants import violations
from .model import Building


def canonical(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(data: Any) -> str:
    return hashlib.sha256(canonical(data).encode("utf-8")).hexdigest()


def to_canonical_json(building: Building) -> str:
    return canonical(building.model_dump(mode="json", by_alias=True))


def model_hash(building: Building) -> str:
    return hashlib.sha256(to_canonical_json(building).encode("utf-8")).hexdigest()


def from_json(text: str) -> Building:
    """Lädt Schema 1.0; andere Versionen und invariantenverletzende Dokumente werden abgewiesen."""
    building = Building.model_validate_json(text)
    found = violations(building)
    if found:
        raise ValueError(f"Invariante verletzt: {found}")
    return building
