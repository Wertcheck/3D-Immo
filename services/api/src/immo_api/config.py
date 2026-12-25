"""Konfiguration; Werte kommen aus Umgebungsvariablen, nie aus dem Repository."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_url: str
    issuer: str
    audience: str
    public_keys: tuple[bytes, ...]
    """PEM, nur öffentliche Schlüssel."""
    max_token_lifetime_s: int = 3600
    max_body_bytes: int = 1_000_000
    max_model_bytes: int = 5_000_000
    # Vorgabewerte, nicht bestätigt (README)
    request_timeout_s: float = 15.0
    acquire_timeout_s: float = 5.0
    requests_per_minute: int = 300
    user_concurrency: int = 4
    model_workers: int = 2
    max_organizations_per_user: int = 5
    max_projects_per_organization: int = 100
    max_buildings_per_project: int = 20
    max_revisions_per_building: int = 1000


def from_env() -> Settings:
    files = os.environ["IMMO_OIDC_PUBLIC_KEY_FILES"].split(",")
    return Settings(
        database_url=os.environ["IMMO_DATABASE_URL"],
        issuer=os.environ["IMMO_OIDC_ISSUER"],
        audience=os.environ["IMMO_OIDC_AUDIENCE"],
        public_keys=tuple(Path(f.strip()).read_bytes() for f in files),
    )
