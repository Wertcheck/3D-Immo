"""CPU-Runner der Analysen: holt Aufträge aus der Datenbank und rechnet in der Sandbox.

Läuft in der API oder als eigener Prozess: `python -m immo_api.jobs` (dann API mit IMMO_ANALYSIS_WORKERS=0).
Die Datei wird erst mit einem übernommenen Auftrag geladen; während der Rechnung ist keine Transaktion offen.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import asyncpg  # type: ignore[import-untyped]
from immo_floorplan import Analysis
from immo_floorplan.analysis import VERSION
from pydantic import BaseModel, ConfigDict

from .access import Action, Scope, audit, permitted
from .config import from_env
from .db import create_pool, set_tenant, transaction
from .limits import reserve_bytes
from .problems import Problem
from .storage import FileStore, whole
from .worker import analyze_plan

_log = logging.getLogger(__name__)
ATTEMPTS = 2
#: Einzige Texte, die aus dem Kindprozess weitergegeben werden: ein Plan kann so nichts ausgeben (Test gleicht ab)
KNOWN_TEXTS = frozenset({
    "Nur die erste Seite wurde ausgewertet", "Keine Wände erkannt", "Kein geschlossener Raum erkannt",
    "PDF enthält ein Bild statt Vektoren; Ergebnis wie bei einem Rasterplan", "Keine Tür mit Aufschlag erkannt",
    "Datei ist zu gross", "Nur PNG und JPEG werden ausgewertet", "Bild hat zu viele Pixel",
    "Bild ist zu klein für eine Auswertung", "Bild ist zu aufwendig", "Bild ist defekt oder nicht unterstützt",
    "Keine PDF-Datei", "Seitenzahl nicht zulässig", "Seitengrösse nicht zulässig", "Seite hat zu viele Objekte",
    "PDF ist zu aufwendig", "PDF ist defekt, verschlüsselt oder nicht unterstützt",
    "Seite ist zu schmal für eine Auswertung", "Plan ist zu aufwendig", "Vorlage ist überwiegend dunkel",
    "Plan hat zu viele Linien", "Plan hat zu viele Räume", "Plan hat zu viele Wandstücke",
    "Plan hat zu viele Wände oder Öffnungen", "Plan hat zu viele parallele Linien",
    "Plan hat zu viele unterbrochene Linien",
})


@asynccontextmanager
async def _scope(state: Any, job: asyncpg.Record) -> AsyncIterator[Scope]:
    """Transaktion im Namen der Person, die den Auftrag gab; ihr Recht gilt beim Laden und beim Speichern."""
    async with transaction(state.pool, state.settings.acquire_timeout_s) as connection:
        await set_tenant(connection, job["tenant_id"])
        try:
            role = await permitted(connection, job["tenant_id"], job["created_by"], Action.EDIT_MODEL)
        except Problem:
            raise Problem(403, "Wer die Analyse angefordert hat, hat kein Recht mehr") from None
        yield Scope(connection, job["tenant_id"], job["created_by"], role)


async def _finish(connection: asyncpg.Connection, job: asyncpg.Record, status: str, *, reason: str | None = None,
                  result: str | None = None) -> None:
    """Wirkt nur mit gültiger Lease; ist die Datei gelöscht, gibt es keine Zeile mehr."""
    await connection.execute(
        "UPDATE immo.analyses SET status = $4, reason = $5, result = $6, lease = NULL, "
        "finished_at = CASE WHEN $4 = 'queued' THEN NULL ELSE now() END "
        "WHERE tenant_id = $1 AND id = $2 AND lease = $3", job["tenant_id"], job["id"], job["lease"],
        status, reason, result)


async def _held(state: Any, job: asyncpg.Record) -> bool:
    async with transaction(state.pool, state.settings.acquire_timeout_s) as connection:
        await set_tenant(connection, job["tenant_id"])
        return bool(await connection.fetchval("SELECT 1 FROM immo.analyses WHERE tenant_id = $1 AND id = $2 "
                                              "AND lease = $3", job["tenant_id"], job["id"], job["lease"]))


async def _while_held(state: Any, job: asyncpg.Record, work: Awaitable[bytes]) -> bytes | None:
    """Bricht die Rechnung ab, sobald der Auftrag gelöscht ist."""
    task = asyncio.ensure_future(work)
    try:
        while not (await asyncio.wait({task}, timeout=state.settings.analysis_poll_s))[0]:
            if not await _held(state, job):
                return None
        return task.result()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


class _Rejected(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    rejected: str


def checked(output: bytes) -> str:
    """Ergebnis des nicht vertrauenswürdigen Kindprozesses: gültige `Analysis`, sonst eine Ausnahme.

    Problem heisst: der Plan ist abgewiesen. Jede andere Ausnahme gilt wie ein Absturz.
    """
    if output.startswith(b'{"rejected"'):
        text = _Rejected.model_validate_json(output).rejected
        raise Problem(422, text if text in KNOWN_TEXTS else "Plan lässt sich nicht auswerten")
    found = Analysis.model_validate_json(output)
    if found.version != VERSION:
        raise ValueError
    return found.model_copy(
        update={"warnings": tuple(w for w in found.warnings if w in KNOWN_TEXTS)}).model_dump_json()


async def _work(state: Any, job: asyncpg.Record) -> None:
    async with _scope(state, job) as scope:
        row = await scope.connection.fetchrow("SELECT original_key FROM immo.assets WHERE tenant_id = $1 AND id = $2 "
                                              "AND status = 'ready'", job["tenant_id"], job["asset_id"])
        if row is None:
            return  # gelöscht, der Auftrag damit auch
        await audit(scope, "asset.analyzed", job["asset_id"])
    try:
        data = await whole(state.store, row["original_key"])
    except FileNotFoundError:
        raise Problem(422, "Datei fehlt") from None
    output = await _while_held(state, job, analyze_plan(data, state.settings.analysis_timeout_s))
    del data
    if output is None:
        return
    result = checked(output)
    async with _scope(state, job) as scope:
        await reserve_bytes(scope.connection, job["tenant_id"], len(result.encode()),
                            state.settings.max_bytes_per_organization)
        await _finish(scope.connection, job, "done", result=result)


async def run_next(state: Any) -> bool:
    """Bearbeitet einen Auftrag; False, wenn keiner wartet. Stirbt dieser Prozess, endet der Auftrag mit der Lease."""
    settings = state.settings
    async with state.pool.acquire(timeout=settings.acquire_timeout_s) as connection:
        job = await connection.fetchrow("SELECT * FROM immo.claim_analysis($1, $2)",
                                        timedelta(seconds=settings.analysis_lease_s), ATTEMPTS)
    if job is None:
        return False
    status, reason = "failed", "Analyse abgebrochen"
    try:
        async with asyncio.timeout(settings.analysis_lease_s * 0.8):  # nie über die Lease hinaus
            await _work(state, job)
        return True
    except Problem as problem:
        reason = str(problem.detail)
    except Exception as error:  # noqa: BLE001 - Kindprozess abgestürzt, lieferte Unsinn, oder eine Störung hier
        _log.warning("Analyse gescheitert: %s", type(error).__name__)
        if job["attempts"] < ATTEMPTS:
            status = "queued"
    async with transaction(state.pool, settings.acquire_timeout_s) as connection:
        await set_tenant(connection, job["tenant_id"])
        await _finish(connection, job, status, reason=reason if status == "failed" else None)
    return True


async def run_forever(state: Any) -> None:
    while True:
        try:
            if await run_next(state):
                continue
        except Exception as error:  # noqa: BLE001 - die Lease läuft ab, danach neuer Versuch
            _log.warning("Analyse unterbrochen: %s", type(error).__name__)
        try:
            async with asyncio.timeout(state.settings.analysis_poll_s):
                await state.analysis_wake.wait()
        except TimeoutError:
            pass
        state.analysis_wake.clear()


async def _main() -> None:
    settings = from_env()
    if not settings.floorplan_proposals:
        raise SystemExit("IMMO_FLOORPLAN_PROPOSALS ist aus")
    state = SimpleNamespace(settings=settings, pool=await create_pool(settings.database_url, settings.vault),
                            store=FileStore(settings.storage_root, settings.storage_key, settings.vault),
                            analysis_wake=asyncio.Event())
    state.store.check()
    await asyncio.gather(*(run_forever(state) for _ in range(max(1, settings.analysis_workers))))


if __name__ == "__main__":
    os.umask(0o077)
    asyncio.run(_main())
