"""Ratenlimit, Parallelität und Rechenplätze. Zähler gelten je Prozess, nicht clusterweit."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Hashable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import Any, TypeVar
from uuid import UUID

import asyncpg  # type: ignore[import-untyped]

from .config import Settings
from .problems import Problem

T = TypeVar("T")


def _too_many(detail: str, retry_after: int) -> Problem:
    return Problem(429, detail, {"Retry-After": str(retry_after)})


class Limiter:
    def __init__(self, settings: Settings) -> None:
        self._rate, self._parallel = settings.requests_per_minute, settings.user_concurrency
        self._window = 0
        self._counts: dict[Hashable, int] = {}
        self._active: dict[Hashable, int] = {}
        self._computing: set[UUID] = set()
        self._slots = asyncio.Semaphore(settings.model_workers)
        self._executor = ThreadPoolExecutor(settings.model_workers, thread_name_prefix="model")

    def close(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)

    @contextmanager
    def request(self, key: Hashable) -> Iterator[None]:
        now = time.monotonic()
        if int(now // 60) != self._window:
            self._window, self._counts = int(now // 60), {}
        self._counts[key] = self._counts.get(key, 0) + 1
        if self._counts[key] > self._rate:
            raise _too_many("Ratenlimit erreicht", 60 - int(now % 60))
        if self._active.get(key, 0) >= self._parallel:
            raise _too_many("Zu viele gleichzeitige Anfragen", 1)
        self._active[key] = self._active.get(key, 0) + 1
        try:
            yield
        finally:
            self._active[key] -= 1
            if not self._active[key]:
                del self._active[key]

    async def compute(self, function: Callable[..., T], *args: Any, exclusive: UUID | None = None) -> T:
        """CPU-Arbeit ausserhalb des Event-Loops.

        Ein Thread ist nicht abbrechbar: Platz und Nutzersperre werden erst frei, wenn er fertig ist,
        auch wenn die Anfrage ihr Zeitbudget schon überschritten hat.
        """
        if exclusive is not None:
            if exclusive in self._computing:
                raise _too_many("Eine Berechnung dieses Nutzers läuft noch", 1)
            self._computing.add(exclusive)
        try:
            await self._slots.acquire()
        except BaseException:
            self._computing.discard(exclusive)
            raise

        def done(finished: asyncio.Future[T]) -> None:
            self._slots.release()
            self._computing.discard(exclusive)
            if not finished.cancelled():
                finished.exception()

        future = asyncio.get_running_loop().run_in_executor(self._executor, function, *args)
        future.add_done_callback(done)
        return await asyncio.shield(future)


async def quota(connection: asyncpg.Connection, scope: str, limit: int, count_sql: str, key: UUID) -> None:
    """Zählen unter Advisory-Lock bis Transaktionsende, damit parallele Anlagen nicht durchrutschen."""
    await connection.execute("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", f"{scope}:{key}")
    if await connection.fetchval(count_sql, key) >= limit:
        raise Problem(403, "Kontingent erreicht")
