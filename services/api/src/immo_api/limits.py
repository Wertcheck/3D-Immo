"""Ratenlimit, Parallelität und Rechenplätze. Zähler gelten je Prozess, nicht clusterweit."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Hashable, Iterator, Sequence
from contextlib import asynccontextmanager, contextmanager
from typing import Any
from uuid import UUID
from weakref import WeakValueDictionary

import asyncpg  # type: ignore[import-untyped]
from fastapi import Request

from .config import Settings
from .problems import Problem
from .worker import ModelProcess, inspect_file

#: Lädt die Argumente einer Berechnung, mit eigener kurzer Transaktion samt Rechteprüfung
Load = Callable[[], Awaitable[Sequence[Any]]]
#: Schlüssel des Zeitbudgets im ASGI-Scope
BUDGET = "immo.budget"


def extend_budget(request: Request, seconds: float) -> None:
    """Längeres Zeitbudget ab jetzt; erst nach der Anmeldung oder Signaturprüfung aufrufen."""
    budget: asyncio.Timeout = request.scope[BUDGET]
    budget.reschedule(asyncio.get_running_loop().time() + seconds)


class Slots:
    """Plätze mit begrenzter Warteschlange. Grosse Eingaben erst nach Erhalt des Platzes laden."""

    def __init__(self, count: int, waiting: int) -> None:
        self._free, self._waiting, self._max = asyncio.Semaphore(count), 0, waiting

    @asynccontextmanager
    async def hold(self) -> AsyncIterator[None]:
        if self._free.locked() and self._waiting >= self._max:
            raise Problem(503, "Überlastet", {"Retry-After": "5"})
        self._waiting += 1
        try:
            await self._free.acquire()
        finally:
            self._waiting -= 1
        try:
            yield
        finally:
            self._free.release()


def _too_many(detail: str, retry_after: int) -> Problem:
    return Problem(429, detail, {"Retry-After": str(retry_after)})


class Limiter:
    def __init__(self, settings: Settings) -> None:
        self._rate, self._parallel = settings.requests_per_minute, settings.user_concurrency
        self._window = 0
        self._counts: dict[Hashable, int] = {}
        self._active: dict[Hashable, int] = {}
        self._busy: set[Hashable] = set()
        self._slots = Slots(settings.model_workers, settings.max_waiting)
        self._idle: list[ModelProcess] = []
        self._workers = settings.model_workers
        self._compute_timeout_s = settings.request_timeout_s
        self._turns: WeakValueDictionary[UUID, asyncio.Lock] = WeakValueDictionary()
        self._file_slots = Slots(settings.file_workers, settings.max_waiting)
        self._inspection_timeout_s = settings.inspection_timeout_s
        self._accept_slots = Slots(settings.apply_workers, settings.max_waiting)
        self._accept_timeout_s = settings.apply_timeout_s
        self._calibrate_slots = Slots(settings.calibrate_workers, settings.max_waiting)
        self._calibrating: WeakValueDictionary[UUID, Slots] = WeakValueDictionary()
        self._max_waiting = settings.max_waiting

    async def start(self) -> None:
        self._idle = [await ModelProcess.start() for _ in range(self._workers)]

    async def close(self) -> None:
        while self._idle:
            await self._idle.pop().stop()

    @contextmanager
    def request(self, key: Hashable, rate: int | None = None) -> Iterator[None]:
        now = time.monotonic()
        if int(now // 60) != self._window:
            self._window, self._counts = int(now // 60), {}
        self._counts[key] = self._counts.get(key, 0) + 1
        if self._counts[key] > (rate or self._rate):
            raise _too_many("Ratenlimit erreicht", 60 - int(now % 60))
        with self.capped(key, self._parallel):
            yield

    @contextmanager
    def capped(self, key: Hashable, limit: int) -> Iterator[None]:
        """Höchstens `limit` gleichzeitige Vorgänge je Schlüssel, unabhängig vom Nutzer."""
        if self._active.get(key, 0) >= limit:
            raise _too_many("Zu viele gleichzeitige Anfragen", 5)
        self._active[key] = self._active.get(key, 0) + 1
        try:
            yield
        finally:
            self._active[key] -= 1
            if not self._active[key]:
                del self._active[key]

    @contextmanager
    def alone(self, key: Hashable) -> Iterator[None]:
        """Höchstens ein gleichzeitiger Vorgang je Schlüssel."""
        if key in self._busy:
            raise _too_many("Ein gleichartiger Vorgang läuft noch", 1)
        self._busy.add(key)
        try:
            yield
        finally:
            self._busy.discard(key)

    async def read(self, user_id: UUID, function: Callable[..., Any], load: Load) -> Any:
        """Berechnung ohne Änderung: wartet, statt mit 429 zu antworten. Je Nutzer rechnet immer nur eine.

        `load` liefert die Argumente und läuft erst mit Rechenplatz: Wartende halten keine Modelle im Speicher.
        """
        turn = self._turns.setdefault(user_id, asyncio.Lock())
        async with turn:
            return await self._run(function, load)

    async def compute(self, user_id: UUID, function: Callable[..., Any], load: Load) -> Any:
        """Änderung am Modell: eine zweite gleichzeitige desselben Nutzers wird sofort abgewiesen."""
        with self.alone(("compute", user_id)):
            return await self.read(user_id, function, load)

    async def _run(self, function: Callable[..., Any], load: Load) -> Any:
        """Läuft im eigenen Prozess; ein Abbruch oder das Zeitbudget beendet ihn.

        Nie innerhalb einer Datenbanktransaktion aufrufen: Wartende hielten sonst Verbindungen und Sperren.
        """
        async with self._slots.hold():
            args = await load()
            async with asyncio.timeout(self._compute_timeout_s):
                process = self._idle.pop() if self._idle else await ModelProcess.start()
                if not process.alive:
                    process = await ModelProcess.start()
                try:
                    result = await process.call(function, *args)
                except Problem:
                    self._idle.append(process)
                    raise
                except BaseException as error:
                    await asyncio.shield(process.stop())
                    if isinstance(error, (EOFError, ConnectionError)):
                        raise Problem(503, "Berechnung abgebrochen", {"Retry-After": "1"}) from None
                    raise
                self._idle.append(process)
                return result

    async def accept(self, user_id: UUID, tenant_id: UUID, function: Callable[..., Any], load: Load) -> Any:
        """Übernahme eines Vorschlags: eigene Plätze und eigener Prozess, damit sie das Bearbeiten nicht aufhält.

        Höchstens eine je Person und je Organisation.
        """
        with self.alone(("compute", user_id)), self.alone(("accept", tenant_id)):
            async with self._accept_slots.hold():
                return await self._long("Übernahme", function, load)

    async def calibrate(self, user_id: UUID, tenant_id: UUID, function: Callable[..., Any], load: Load) -> Any:
        """Kalibrieren mit eigenen Plätzen. Höchstens eines je Person, ein zweites wird abgewiesen.

        Kollegen warten aufeinander, statt 429 zu erhalten: so belegt eine Organisation höchstens einen Platz.
        """
        with self.alone(("compute", user_id)):
            own = self._calibrating.setdefault(tenant_id, Slots(1, self._max_waiting))
            async with own.hold(), self._calibrate_slots.hold():
                return await self._long("Kalibrieren", function, load)

    async def _long(self, name: str, function: Callable[..., Any], load: Load) -> Any:
        """Eigener Prozess mit längerem Zeitlimit; nur mit Platz aufrufen."""
        args = await load()
        process = await ModelProcess.start()
        try:
            async with asyncio.timeout(self._accept_timeout_s):
                return await process.call(function, *args)
        except TimeoutError:
            raise Problem(503, f"{name} dauert zu lange, nichts wurde geändert") from None
        except (EOFError, ConnectionError):
            raise Problem(503, f"{name} abgebrochen, nichts wurde geändert", {"Retry-After": "1"}) from None
        finally:
            await asyncio.shield(process.stop())

    async def inspect(self, content_type: str, load: Callable[[], Awaitable[bytes]],
                      ) -> tuple[dict[str, Any], bytes, bytes]:
        async with self._file_slots.hold():
            return await inspect_file(content_type, await load(), self._inspection_timeout_s)


async def quota(connection: asyncpg.Connection, scope: str, limit: int, count_sql: str, key: UUID) -> None:
    """Zählen unter Advisory-Lock bis Transaktionsende, damit parallele Anlagen nicht durchrutschen."""
    await connection.execute("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", f"{scope}:{key}")
    if await connection.fetchval(count_sql, key) >= limit:
        raise Problem(403, "Kontingent erreicht")


async def reserve_bytes(connection: asyncpg.Connection, tenant_id: UUID, added: int, limit: int) -> None:
    """Byte-Kontingent der Organisation; die Sperre hält bis Transaktionsende.

    Sperrreihenfolge: vor allen Zeilensperren der Transaktion aufrufen, sonst droht ein Deadlock mit Löschungen.
    """
    await connection.execute("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", f"bytes:{tenant_id}")
    used = await connection.fetchval(
        "SELECT (SELECT coalesce(sum(bytes), 0) FROM immo.buildings WHERE tenant_id = $1) "
        "+ (SELECT coalesce(sum(size + preview_size), 0) FROM immo.assets WHERE tenant_id = $1) "
        "+ (SELECT coalesce(sum(bytes + immo.plain_size(document)), 0) FROM immo.variants WHERE tenant_id = $1) "
        "+ (SELECT coalesce(sum(size), 0) FROM immo.share_items WHERE tenant_id = $1) "
        "+ (SELECT coalesce(sum(immo.plain_size(result)), 0) FROM immo.analyses WHERE tenant_id = $1)", tenant_id)
    if used + added > limit:
        raise Problem(403, "Speicherkontingent erreicht")
