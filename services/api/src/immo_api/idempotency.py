"""`Idempotency-Key` für das Anlegen: Eine Wiederholung liefert das schon Angelegte, statt es doppelt anzulegen.

Gespeichert werden nur HMAC-Werte von Schlüssel und Anfrage und die ID des Angelegten, nie eine Antwort. Die Antwort
entsteht bei jeder Wiederholung neu aus dem aktuellen Stand. Schlüssel gelten je Person und Organisation.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Header, Request

from .access import Scope
from .config import Settings
from .problems import Problem
from .schemas import Schema

IdempotencyKey = Annotated[str | None, Header(
    alias="Idempotency-Key", pattern=r"^[A-Za-z0-9_-]{16,128}$",
    description="Zufällig je Vorgang (z. B. UUID); eine Wiederholung legt nichts doppelt an. Gilt mindestens 24 h.")]


@dataclass(frozen=True)
class Attempt:
    table: str
    key: str | None
    request: str
    limit: int

    async def earlier(self, scope: Scope) -> UUID | None:
        """ID des schon Angelegten; für einen neuen Schlüssel 429, wenn die Person zu viele gespeichert hat.

        Sperrt die Schlüssel der Person bis Transaktionsende; vor allen Kontingenten aufrufen.
        """
        if self.key is None:
            return None
        connection = scope.connection
        await connection.execute("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
                                 f"idempotency:{scope.tenant_id}:{scope.user_id}")
        row = await connection.fetchrow(
            "SELECT request, target_id FROM immo.idempotency_keys WHERE tenant_id = $1 AND user_id = $2 AND key = $3",
            scope.tenant_id, scope.user_id, self.key)
        if row is None:
            # ablehnen statt ohne Merken anlegen: sonst legte eine Wiederholung unbemerkt doppelt an
            if await connection.fetchval("SELECT count(*) FROM immo.idempotency_keys WHERE tenant_id = $1 AND user_id = $2",
                                         scope.tenant_id, scope.user_id) >= self.limit:
                raise Problem(429, "Zu viele Idempotency-Keys in den letzten 24 Stunden", {"Retry-After": "3600"},
                              code="idempotency_key_limit")
            return None
        if row["request"] != self.request:
            raise Problem(422, "Idempotency-Key gehört zu einer anderen Anfrage", code="idempotency_key_reused")
        target: UUID = row["target_id"]
        if not await connection.fetchval(f"SELECT 1 FROM immo.{self.table} WHERE tenant_id = $1 AND id = $2",
                                         scope.tenant_id, target):
            raise Problem(409, "Das damit Angelegte wurde inzwischen gelöscht", code="idempotency_target_deleted")
        return target

    async def remember(self, scope: Scope, target: UUID) -> None:
        """In derselben Transaktion wie das Anlegen."""
        if self.key is not None:
            await scope.connection.execute(
                "INSERT INTO immo.idempotency_keys (tenant_id, user_id, key, request, target_id) "
                "VALUES ($1, $2, $3, $4, $5)", scope.tenant_id, scope.user_id, self.key, self.request, target)


def attempt(request: Request, table: Literal["projects", "buildings", "assets", "variants", "shares"], key: str | None,
            parent: UUID, body: Schema) -> Attempt:
    settings: Settings = request.app.state.settings
    secret = settings.storage_key

    def digest(*parts: str) -> str:
        return hmac.new(secret, "\n".join(("idempotency", *parts)).encode(), hashlib.sha256).hexdigest()

    return Attempt(table, key and digest("key", key),
                   digest("request", table, str(parent), body.model_dump_json()) if key else "",
                   settings.max_idempotency_keys_per_user)
