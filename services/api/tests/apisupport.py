"""Testhilfen: eigene Schlüssel, Tokens, Testdaten."""

from __future__ import annotations

import asyncio
import atexit
import hashlib
import io
import os
import secrets
import tempfile
import time
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any
from urllib.parse import quote

import asyncpg  # type: ignore[import-untyped]
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from immo_api import keyring
from immo_api.config import Settings
from immo_api.migrate import MIGRATIONS
from immo_api.sealing import Vault, attach
from immo_floorplan import analyze_image
from immo_floorplan.analysis import VERSION
from PIL import Image, ImageDraw

PG_PORT = 54329
ISSUER = "https://idp.test.invalid"
AUDIENCE = "immo-api"
#: Datenschlüssel und Personenschlüssel aller Testdatenbanken; so können Tests Inhalte lesen und anlegen
DATA_KEY, PERSON_KEY = secrets.token_bytes(32), secrets.token_bytes(32)
VAULT = Vault([DATA_KEY], PERSON_KEY)
#: Migrationen vor der Verschlüsselung (0008)
PLAIN = [p.name for p in sorted(MIGRATIONS.glob("000[1-7]*.sql"))]
PASSPHRASE = "nur für tests geheim"


def write_ring(path: Path, settings: Settings, backup: bytes | None = None) -> None:
    """Schlüsselbund mit den Schlüsseln dieser Einstellungen."""
    master = secrets.token_bytes(32)
    path.parent.mkdir(exist_ok=True)
    path.unlink(missing_ok=True)
    keyring.Keyring(path, [DATA_KEY], [backup or secrets.token_bytes(32)], settings.journal_key, settings.storage_key,
                    PERSON_KEY, master, [_slot(master)]).save()


def _slot(master: bytes) -> dict[str, str]:
    return keyring._slot("passphrase", PASSPHRASE, master)


@cache
def passphrase_file() -> str:
    """Auf einem anderen Dateisystem als der Schlüsselbund, wie verlangt."""
    descriptor, name = tempfile.mkstemp(prefix="immo-test-", dir="/dev/shm")
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        file.write(PASSPHRASE + "\n")
    atexit.register(os.unlink, name)
    return name


def public_pem(key: Any) -> bytes:
    pem: bytes = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    return pem


def new_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def make_settings(url: str) -> tuple[Settings, rsa.RSAPrivateKey]:
    key = new_key()
    return Settings(database_url=url, issuer=ISSUER, audience=AUDIENCE, public_keys=(public_pem(key),),
                    storage_root=Path(tempfile.mkdtemp(prefix="immo-store-")), storage_key=secrets.token_bytes(32),
                    journal_file=Path(tempfile.mkdtemp(prefix="immo-journal-")) / "deletions.jsonl",
                    journal_key=secrets.token_bytes(32), vault=VAULT,
                    requests_per_minute=100_000, user_concurrency=16, max_organizations_per_user=1000,
                    # ohne eigenen Runner: Tests rufen `run_next` auf oder starten eine eigene App
                    floorplan_proposals=True, analysis_workers=0, analysis_poll_s=0.2), key


@dataclass(frozen=True)
class Database:
    host: str
    name: str

    def params(self, user: str, database: str | None = None) -> dict[str, Any]:
        return {"host": self.host, "port": PG_PORT, "user": user, "database": database or self.name}

    def url(self, user: str) -> str:
        return f"postgresql://{user}@/{self.name}?host={quote(self.host, safe='')}&port={PG_PORT}"

    def fetch(self, sql: str, *args: Any, user: str = "postgres") -> list[Any]:
        async def run() -> list[Any]:
            connection = await asyncpg.connect(**self.params(user))
            await attach(connection, VAULT)
            try:
                rows: list[Any] = await connection.fetch(sql, *args)
                return rows
            finally:
                await connection.close()

        return asyncio.run(run())


@dataclass
class Env:
    client: TestClient
    app: FastAPI
    db: Database
    settings: Settings
    key: rsa.RSAPrivateKey
    numbers: Iterator[int]

    def token(self, subject: str, *, key: Any = None, algorithm: str = "RS256", **claims: Any) -> str:
        now = int(time.time())
        payload = {"iss": ISSUER, "aud": AUDIENCE, "sub": subject, "iat": now, "exp": now + 300, **claims}
        payload = {k: v for k, v in payload.items() if v is not None}
        return jwt.encode(payload, key or self.key, algorithm=algorithm)

    def auth(self, subject: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token(subject)}"}

    def call(self, subject: str, method: str, path: str, **kwargs: Any) -> Any:
        return self.client.request(method, path, headers=self.auth(subject), **kwargs)

    def ok(self, subject: str, method: str, path: str, **kwargs: Any) -> Any:
        response = self.call(subject, method, path, **kwargs)
        assert response.status_code < 300, (response.status_code, response.text)
        return response.json() if response.content else None

    def tenant(self) -> Tenant:
        """Neue Organisation mit Owner, Editor, Viewer, Projekt, Gebäude."""
        n = next(self.numbers)
        users = {role: f"{role}-{n}" for role in ("owner", "editor", "viewer")}
        org = self.ok(users["owner"], "POST", "/v1/organizations", json={"name": f"Geheim-Org {n}"})["id"]
        ids = {role: self.ok(sub, "GET", "/v1/me")["userId"] for role, sub in users.items()}
        for role in ("editor", "viewer"):
            self.ok(users["owner"], "PUT", f"/v1/organizations/{org}/members/{ids[role]}", json={"role": role})
        project = self.ok(users["owner"], "POST", f"/v1/organizations/{org}/projects",
                          json={"name": f"Geheim-Projekt {n}"})["id"]
        building = self.ok(users["owner"], "POST", f"/v1/projects/{project}/buildings",
                           json={"name": f"Geheim-Haus {n}"})
        return Tenant(users, ids, org, project, building["id"], building["revision"])


def join(env: Env, t: Tenant, subject: str, role: str = "editor") -> str:
    """Weiteres Mitglied."""
    member = env.ok(subject, "GET", "/v1/me")["userId"]
    env.ok(t.users["owner"], "PUT", f"/v1/organizations/{t.org}/members/{member}", json={"role": role})
    return subject


@dataclass(frozen=True)
class Tenant:
    users: dict[str, str]
    ids: dict[str, str]
    org: str
    project: str
    building: str
    revision: str
    extra: str = "00000000-0000-0000-0000-000000000000"
    """Weitere ID, von `Case.prepare` gesetzt."""


def picture(form: str = "PNG", size: tuple[int, int] = (300, 200), **options: Any) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, "red").save(out, form, **options)
    return out.getvalue()


@cache
def plan_png() -> bytes:
    """Grundriss mit zwei Räumen, einem Durchgang und einem Fenster; Wände gefüllt."""
    image = Image.new("RGB", (1000, 700), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((100, 100, 900, 600), outline="black", width=20)
    draw.rectangle((490, 100, 505, 600), fill="black")
    draw.rectangle((485, 300, 510, 380), fill="white")
    draw.rectangle((200, 100, 320, 119), fill="white")
    for y in (100, 109, 118):
        draw.line((200, y, 320, y), fill="black", width=2)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def pdf_plan() -> bytes:
    """Derselbe Plan als Bild in einer PDF-Seite von 1000 x 700 pt."""
    out = io.BytesIO()
    Image.open(io.BytesIO(plan_png())).save(out, "PDF", resolution=72)
    return out.getvalue()


@cache
def plan_analysis() -> str:
    return analyze_image(plan_png()).model_dump_json()


def with_analysis(env: Env, t: Tenant) -> Tenant:
    """Fertige Analyse ohne Rechenlauf; `extra` ist ihre ID."""
    asset = ready_asset(env, t, plan_png())["id"]
    row = env.db.fetch("INSERT INTO immo.analyses (tenant_id, asset_id, method, status, result, created_by, finished_at) "
                       "VALUES ($1, $2, $3, 'done', $4, $5, now()) RETURNING id::text",
                       t.org, asset, VERSION, plan_analysis(), t.ids["editor"])
    return replace(t, extra=row[0][0])


def with_hint(env: Env, t: Tenant) -> Tenant:
    """Hinweis ohne Rechenlauf; `extra` ist seine ID."""
    row = env.db.fetch(
        "INSERT INTO immo.hints (tenant_id, building_id, level_id, scale_stamp, deletion_id, element_type, "
        "deleted_level_id, candidates) VALUES ($1, $2, 'lvl1', '', 'd1', 'wall', 'lvl0', '{w0}') RETURNING id::text",
        t.org, t.building)
    return replace(t, extra=row[0][0])


def announce(env: Env, subject: str, project: str, data: bytes, content_type: str = "image/png",
             **changes: Any) -> Any:
    body = {"kind": "floorplan", "contentType": content_type, "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(), "name": "Geheim-Datei"} | changes
    return env.call(subject, "POST", f"/v1/projects/{project}/assets", json=body)


def send(env: Env, url: str, data: bytes, content_type: str = "image/png") -> Any:
    return env.client.put(url, content=data, headers={"Content-Type": content_type})


def ready_asset(env: Env, t: Tenant, data: bytes | None = None, content_type: str = "image/png") -> dict[str, Any]:
    data = data or picture()
    created = announce(env, t.users["editor"], t.project, data, content_type)
    assert created.status_code == 201, created.text
    sent = send(env, created.json()["uploadUrl"], data, content_type)
    assert sent.status_code == 204, sent.text
    asset: dict[str, Any] = env.ok(
        t.users["editor"], "POST", f"/v1/assets/{created.json()['asset']['id']}/complete")
    return asset


def objects(env: Env, tenant: str = "") -> list[Path]:
    return [p for p in (env.settings.storage_root / tenant).rglob("*") if p.is_file()]


def stored(env: Env, key: str) -> bytes:
    """Entschlüsselter Inhalt einer Datei der Ablage."""
    with (env.settings.storage_root / key).open("rb") as file:
        return b"".join(VAULT.read_file(key, file))


def hang(*_: Any) -> None:
    """Endlose Berechnung für den Rechenprozess."""
    while True:
        pass


def environment() -> list[str]:
    return list(os.environ)


def add_level(element_id: str = "lvl1") -> dict[str, Any]:
    stamp = {"provenance": {"method": "manual", "createdAt": "2026-01-01T00:00:00Z"}, "confidence": 1.0}

    def value(v: Any) -> dict[str, Any]:
        return {"value": v, **stamp}

    return {"op": "AddElement", "element": {
        "type": "level", "id": element_id, "existence": stamp, "index": value(0), "elevation": value(0),
        "defaultHeight": value(2500), "scaleStatus": value("calibrated"), "completeness": value("partial")}}


def room_operations(name: str = "Geheim-Raum") -> list[dict[str, Any]]:
    """Etage lvl1 mit einem Raum s1 von 5 x 4 m und einer Tür."""
    stamp = {"provenance": {"method": "manual", "createdAt": "2026-01-01T00:00:00Z"}, "confidence": 1.0}

    def element(type_: str, id_: str, values: dict[str, Any], **plain: Any) -> dict[str, Any]:
        return {"op": "AddElement", "levelId": "lvl1", "element": {
            "type": type_, "id": id_, "existence": stamp, **plain,
            **{k: {"value": v, **stamp} for k, v in values.items()}}}

    corners = ((0, 0), (5000, 0), (5000, 4000), (0, 4000))
    walls = [element("wall", f"w{i}", {"thickness": 200, "height": 2500, "alignment": "center", "kind": "exterior"},
                     startNode=f"n{i}", endNode=f"n{(i + 1) % 4}") for i in range(4)]
    boundary = [[{"wallId": f"w{i}", "side": "left", "fromNode": f"n{i}", "toNode": f"n{(i + 1) % 4}"}
                 for i in range(4)]]
    return [add_level(), *(element("node", f"n{i}", {"position": {"x": x, "y": y}}) for i, (x, y) in enumerate(corners)),
            *walls, element("opening", "o1", {"kind": "door", "offset": 3500, "width": 900, "height": 2000,
                                              "sillHeight": 0}, hostWall="w0"),
            element("space", "s1", {"name": name, "usage": "living", "boundary": boundary})]


def with_room(env: Env, t: Tenant) -> Tenant:
    changed = env.ok(t.users["owner"], "POST", f"/v1/buildings/{t.building}/operations",
                     json={"baseRevision": t.revision, "operations": room_operations()})
    return replace(t, revision=changed["revision"])


def with_variant(env: Env, t: Tenant) -> Tenant:
    t = with_room(env, t)
    created = env.ok(t.users["editor"], "POST", f"/v1/buildings/{t.building}/variants", json={"name": "Geheim-Variante"})
    return replace(t, extra=created["id"])


def share_body(t: Tenant, *items: dict[str, Any], **changes: Any) -> dict[str, Any]:
    plan = {"kind": "plan_svg", "buildingId": t.building, "levelId": "lvl1"}
    return {"name": "Für die Familie", "items": list(items) or [plan],
            "expiresAt": (datetime.now(UTC) + timedelta(days=7)).isoformat()} | changes
