"""Konfiguration; Werte kommen aus Umgebungsvariablen, nie aus dem Repository."""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import keyring
from .sealing import Vault

_JWKS = re.compile(r"(https://[A-Za-z0-9.-]+|http://(localhost|127\.0\.0\.1))(:\d+)?/[^\s#@]*")
_ORIGIN = re.compile(r"https://[a-z0-9.-]+(:\d+)?|http://(localhost|127\.0\.0\.1)(:\d+)?")


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    issuer: str
    audience: str
    public_keys: tuple[bytes, ...]
    """PEM, nur öffentliche Schlüssel; darf leer sein, wenn `jwks_url` gesetzt ist."""
    storage_root: Path
    storage_key: bytes = field(repr=False)
    """Signiert Upload-Adressen; mindestens 32 zufällige Byte."""
    journal_file: Path
    """Löschjournal; muss ausserhalb der Dateiablage und der Datenbank liegen (journal.py)."""
    journal_key: bytes = field(repr=False)
    """Verkettet die Einträge des Löschjournals; mindestens 32 zufällige Byte."""
    vault: Vault = field(repr=False)
    """Verschlüsselt Datenbankfelder und Dateien; ohne ihn gibt es keinen Betrieb."""
    public_url: str = ""
    """Vorsatz der Upload-Adressen; leer: relativ zur API."""
    cors_origins: tuple[str, ...] = ()
    jwks_url: str = ""
    """Schlüssel des Identity-Providers, regelmässig neu geladen; nur diese Adresse, nie eine aus einem Token."""
    jwks_bridge_s: float = 3600.0
    """So lange gelten die zuletzt geladenen Schlüssel weiter, wenn der Identity-Provider nicht antwortet."""
    max_token_lifetime_s: int = 3600
    max_body_bytes: int = 1_000_000
    max_model_bytes: int = 5_000_000
    # Vorgabewerte, nicht bestätigt (README)
    max_upload_bytes: int = 40_000_000
    request_timeout_s: float = 15.0
    transfer_timeout_s: float = 900.0
    """Upload, Dateiprüfung, Download, Export und Erstellen von Freigaben; gilt erst nach der Anmeldung."""
    deletion_timeout_s: float = 600.0
    cleanup_timeout_s: float = 5.0
    """So lange wartet eine Antwort auf das Löschen von Objekten und beendeten Freigaben; den Rest holt `sweep`."""
    inspection_timeout_s: float = 20.0
    floorplan_proposals: bool = False
    """Analyse von Grundrissen und Übernahme als Etage; ohne diesen Schalter gibt es die Routen nicht."""
    analysis_workers: int = 1
    """Gleichzeitige Analysen in diesem Prozess; 0, wenn `immo_api.jobs` eigens läuft."""
    analysis_timeout_s: float = 60.0
    analysis_lease_s: float = 180.0
    """Danach gilt ein Auftrag als abgestürzt; muss länger sein als Laden und Analyse zusammen."""
    analysis_poll_s: float = 2.0
    active_analyses_per_user: int = 3
    active_analyses_per_organization: int = 6
    daily_analyses_per_user: int = 50
    daily_analyses_per_organization: int = 200
    apply_workers: int = 2
    apply_timeout_s: float = 60.0
    """Je Übernahme und je Kalibrieren."""
    calibrate_workers: int = 2
    acquire_timeout_s: float = 5.0
    requests_per_minute: int = 300
    user_concurrency: int = 4
    model_workers: int = 2
    file_workers: int = 2
    max_waiting: int = 16
    """Wartende je Art von Rechenplatz; weitere erhalten 503."""
    uploads_per_user: int = 3
    uploads_per_organization: int = 4
    max_uploads: int = 32
    requests_per_share: int = 4
    shared_requests_per_organization: int = 8
    shared_requests_per_account: int = 12
    """Über alle Organisationen, die dasselbe Konto angelegt hat."""
    max_shared_requests: int = 256
    """Gleichzeitige Uploads und Token-Abrufe, jeweils bis zum Ende der Übertragung."""
    min_transfer_bytes_per_s: int = 100_000
    """Bestimmt das Zeitbudget einer Übertragung aus ihrer Grösse."""
    sweep_interval_s: float = 600.0
    idempotency_expiry_s: float = 86400.0
    max_idempotency_keys_per_user: int = 1000
    """Je Person und Organisation innerhalb der Aufbewahrung."""
    upload_expiry_s: float = 3600.0
    """Danach verfallen nicht abgeschlossene und abgewiesene Uploads."""
    max_organizations_per_user: int = 5
    max_projects_per_organization: int = 100
    max_buildings_per_project: int = 20
    max_revisions_per_building: int = 1000
    max_assets_per_project: int = 200
    max_variants_per_building: int = 20
    max_variant_bytes: int = 1_000_000
    max_revisions_per_variant: int = 1000
    max_shares_per_project: int = 50
    max_shares_per_creator: int = 100
    max_shares_per_organization: int = 300
    max_share_days: int = 30
    """Vorläufig (Q-18)."""
    share_retention_s: float = 7 * 86400.0
    """So lange bleibt eine abgelaufene Freigabe in der Liste; abrufbar ist sie nicht mehr."""
    shared_requests_per_minute: int = 120
    """Token-Abrufe je Client-Adresse und je Freigabe."""
    max_bytes_per_organization: int = 5_000_000_000

    def transfer_budget_s(self, size: int) -> float:
        return min(self.transfer_timeout_s, 30 + size / self.min_transfer_bytes_per_s)

    def __post_init__(self) -> None:
        if not all(_ORIGIN.fullmatch(origin) for origin in self.cors_origins):
            raise ValueError("CORS: nur einzelne https-Ursprünge oder http://localhost")
        if self.jwks_url and not _JWKS.fullmatch(self.jwks_url):
            raise ValueError("JWKS: nur https oder http://localhost")
        if not 900 <= self.jwks_bridge_s <= 86400:  # kürzer liefe sie zwischen zwei Abrufen ab
            raise ValueError("JWKS-Überbrückung: 900 bis 86400 Sekunden")
        if self.journal_file.resolve().is_relative_to(self.storage_root.resolve()):
            raise ValueError("Löschjournal: nicht innerhalb der Dateiablage")
        if self.analysis_lease_s * 0.8 < self.analysis_timeout_s + 15:
            raise ValueError("Lease ist kürzer als eine Analyse")


def from_env() -> Settings:
    def items(name: str) -> tuple[str, ...]:
        return tuple(part.strip() for part in os.environ.get(name, "").split(",") if part.strip())

    def switch(name: str) -> bool:
        value = os.environ.get(name, "") or "0"
        if value not in ("0", "1"):
            raise ValueError(f"{name}: 0 oder 1")
        return value == "1"

    root, ring = Path(os.environ["IMMO_STORAGE_ROOT"]), keyring.from_env()
    if ring.path.resolve().is_relative_to(root.resolve()):
        raise ValueError("Schlüsselbund: nicht innerhalb der Dateiablage")
    if len(ring.data) > 1:
        logging.getLogger(__name__).warning("Schlüsselwechsel unterbrochen: Ein früherer Datenschlüssel ist noch in "
                                            "Gebrauch. API beenden und `rotate` erneut ausführen")
    return Settings(
        database_url=os.environ["IMMO_DATABASE_URL"],
        issuer=os.environ["IMMO_OIDC_ISSUER"],
        audience=os.environ["IMMO_OIDC_AUDIENCE"],
        public_keys=tuple(Path(f).read_bytes() for f in items("IMMO_OIDC_PUBLIC_KEY_FILES")),
        jwks_url=os.environ.get("IMMO_OIDC_JWKS_URL", ""),
        jwks_bridge_s=float(os.environ.get("IMMO_OIDC_JWKS_BRIDGE_S", "") or 3600),
        storage_root=root,
        storage_key=ring.upload,
        journal_file=Path(os.environ["IMMO_JOURNAL_FILE"]),
        journal_key=ring.journal,
        vault=ring.vault(),
        public_url=os.environ.get("IMMO_PUBLIC_URL", ""),
        cors_origins=items("IMMO_CORS_ORIGINS"),
        floorplan_proposals=switch("IMMO_FLOORPLAN_PROPOSALS"),
        analysis_workers=int(os.environ.get("IMMO_ANALYSIS_WORKERS", "") or 1),
    )
