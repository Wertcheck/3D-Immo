"""Testhilfen: eigene Schlüssel, Tokens, Testdaten."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import asyncpg  # type: ignore[import-untyped]
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from immo_api.config import Settings

PG_PORT = 54329
ISSUER = "https://idp.test.invalid"
AUDIENCE = "immo-api"


def public_pem(key: Any) -> bytes:
    pem: bytes = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    return pem


def new_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def make_settings(url: str) -> tuple[Settings, rsa.RSAPrivateKey]:
    key = new_key()
    return Settings(database_url=url, issuer=ISSUER, audience=AUDIENCE, public_keys=(public_pem(key),),
                    requests_per_minute=100_000, user_concurrency=16, max_organizations_per_user=1000), key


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


@dataclass(frozen=True)
class Tenant:
    users: dict[str, str]
    ids: dict[str, str]
    org: str
    project: str
    building: str
    revision: str


def add_level(element_id: str = "lvl1") -> dict[str, Any]:
    stamp = {"provenance": {"method": "manual", "createdAt": "2026-01-01T00:00:00Z"}, "confidence": 1.0}

    def value(v: Any) -> dict[str, Any]:
        return {"value": v, **stamp}

    return {"op": "AddElement", "element": {
        "type": "level", "id": element_id, "existence": stamp, "index": value(0), "elevation": value(0),
        "defaultHeight": value(2500), "scaleStatus": value("calibrated"), "completeness": value("partial")}}
