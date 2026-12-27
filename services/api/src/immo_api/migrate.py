"""Vorwärts-Migrationen: `python -m immo_api.migrate` mit IMMO_MIGRATION_DATABASE_URL (Rolle immo_owner)."""

from __future__ import annotations

import asyncio
import hashlib
import os
from collections.abc import Collection
from pathlib import Path

import asyncpg  # type: ignore[import-untyped]

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"


async def migrate(connection: asyncpg.Connection, directory: Path = MIGRATIONS,
                  only: Collection[str] | None = None) -> list[str]:
    """Wendet fehlende Migrationen an; eine geänderte angewendete Datei ist ein Fehler.

    `only`: nur diese, für das Laden eines Backups im damaligen Schema.
    """
    applied_now: list[str] = []
    async with connection.transaction():
        await connection.execute("SELECT pg_advisory_xact_lock(hashtext('immo.migrate'))")
        await connection.execute("CREATE TABLE IF NOT EXISTS public.immo_migrations "
                                 "(name text PRIMARY KEY, sha256 text NOT NULL)")
        done = {r["name"]: r["sha256"] for r in await connection.fetch("SELECT * FROM public.immo_migrations")}
        for path in sorted(directory.glob("[0-9]*.sql")):
            if only is not None and path.name not in only:
                continue
            sql = path.read_text(encoding="utf-8")
            checksum = hashlib.sha256(sql.encode()).hexdigest()
            if path.name in done:
                if done[path.name] != checksum:
                    raise RuntimeError(f"Migration {path.name} wurde nachträglich geändert")
                continue
            await connection.execute(sql)
            await connection.execute("INSERT INTO public.immo_migrations VALUES ($1, $2)", path.name, checksum)
            applied_now.append(path.name)
    return applied_now


async def _main() -> None:
    connection = await asyncpg.connect(os.environ["IMMO_MIGRATION_DATABASE_URL"])
    try:
        print(await migrate(connection))
    finally:
        await connection.close()


if __name__ == "__main__":
    asyncio.run(_main())
