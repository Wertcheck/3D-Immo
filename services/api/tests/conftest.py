"""Temporärer PostgreSQL-Cluster (nur Unix-Socket) für die Testsitzung.

Eigenes mkdtemp-Verzeichnis direkt unter /tmp, danach gelöscht.
Als root läuft der Server als `nobody` ohne zusätzliche Capabilities.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from itertools import count
from pathlib import Path

import asyncpg  # type: ignore[import-untyped]
import pytest
from apisupport import PG_PORT, Database, Env, make_settings
from fastapi.testclient import TestClient
from immo_api.app import create_app
from immo_api.migrate import migrate

PG_BIN = Path(os.environ.get("IMMO_TEST_PG_BIN", "/usr/lib/postgresql/16/bin"))
ROLES = Path(__file__).resolve().parents[1] / "migrations" / "bootstrap_roles.sql"


def _unprivileged() -> list[str]:
    if os.geteuid() != 0:
        return []
    return ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups", "--"]


@pytest.fixture(scope="session")
def cluster() -> Iterator[str]:
    """Verzeichnis mit dem Socket des laufenden Servers."""
    root = Path(tempfile.mkdtemp(prefix="immo-pg-", dir="/tmp"))
    if os.geteuid() == 0:
        os.chown(root, 65534, 65534)
    data = root / "data"

    def run(*command: str) -> None:
        subprocess.run([*_unprivileged(), *command], cwd=root, check=True, stdout=subprocess.DEVNULL)

    try:
        run(str(PG_BIN / "initdb"), "-D", str(data), "-U", "postgres", "-A", "trust", "-E", "UTF8", "--no-sync")
        run(str(PG_BIN / "pg_ctl"), "-D", str(data), "-l", str(root / "log"), "-w", "start",
            "-o", f"-k {root} -p {PG_PORT} -c listen_addresses='' -c fsync=off")
        try:
            yield str(root)
        finally:
            run(str(PG_BIN / "pg_ctl"), "-D", str(data), "-m", "immediate", "-w", "stop")
    finally:
        shutil.rmtree(root, ignore_errors=True)


_numbers = count()


@pytest.fixture(scope="session")
def database(cluster: str) -> Database:
    """Frische, migrierte Datenbank."""
    db = Database(cluster, "immo")

    async def setup() -> None:
        admin = await asyncpg.connect(**db.params("postgres", "postgres"))
        await admin.execute(ROLES.read_text(encoding="utf-8"))
        await admin.execute("CREATE DATABASE immo OWNER immo_owner")
        await admin.close()
        owner = await asyncpg.connect(**db.params("immo_owner"))
        await migrate(owner)
        await owner.close()

    asyncio.run(setup())
    return db


@pytest.fixture(scope="session")
def env(database: Database) -> Iterator[Env]:
    settings, private_key = make_settings(database.url("immo_app"))
    app = create_app(settings)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield Env(client, app, database, settings, private_key, _numbers)
    shutil.rmtree(settings.storage_root)
