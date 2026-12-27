"""Object Storage: Schnittstelle und Dateisystem-Adapter. S3 folgt nach Q-11 hinter derselben Schnittstelle.

Schlüssel: `{Mandant}/{Bereich}/{Zufall}`. Hochgeladen wird ausschliesslich in den Bereich `quarantine`.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import os
import re
import secrets
import time
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol
from urllib.parse import urlencode
from uuid import UUID

from .problems import Problem

URL_LIFETIME_S = 300
_CHUNK = 256 * 1024
_KEY = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}/(quarantine|original|preview|shared)/[0-9a-f]{64}")


def new_key(tenant_id: UUID, area: Literal["quarantine", "original", "preview", "shared"]) -> str:
    return f"{tenant_id}/{area}/{secrets.token_hex(32)}"


@dataclass(frozen=True)
class Upload:
    """Was genau hochgeladen werden darf; Teil der Signatur."""

    key: str
    user: str
    content_type: str
    size: int
    sha256: str
    expires: int


class ObjectStore(Protocol):
    def upload_url(self, upload: Upload) -> str: ...

    async def write(self, key: str, chunks: AsyncIterator[bytes]) -> None:
        """Atomar: bei einer Ausnahme aus `chunks` entsteht kein Objekt."""

    async def read(self, key: str) -> tuple[int, AsyncIterator[bytes]]: ...

    async def delete(self, keys: Iterable[str]) -> list[str]:
        """Liefert die Schlüssel, deren Löschung scheiterte. Fehlende Objekte sind kein Fehler."""


async def whole(store: ObjectStore, key: str) -> bytes:
    _, chunks = await store.read(key)
    return b"".join([chunk async for chunk in chunks])


def sync_folders(folder: Path, root: Path) -> None:
    """Auch die Verzeichniseinträge überstehen dann einen Stromausfall."""
    while True:
        descriptor = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        if folder == root:
            return
        folder = folder.parent


async def once(data: bytes) -> AsyncIterator[bytes]:
    yield data


class FileStore:
    """Dateien unter `root`; signierte Uploads nimmt die API selbst an (assets.upload)."""

    def __init__(self, root: Path, signing_key: bytes, public_url: str = "") -> None:
        if len(signing_key) < 32:
            raise ValueError("Signaturschlüssel braucht mindestens 32 Byte")
        self._root, self._signing_key, self._public_url = root, signing_key, public_url.rstrip("/")
        self._parts = root / "parts"
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._parts.mkdir(mode=0o700, exist_ok=True)

    def _path(self, key: str) -> Path:
        if not _KEY.fullmatch(key):
            raise ValueError("Ungültiger Objektschlüssel")
        return self._root / key

    def _signature(self, u: Upload) -> str:
        text = "\n".join(("PUT", u.key, u.user, u.content_type, str(u.size), u.sha256, str(u.expires)))
        return hmac.new(self._signing_key, text.encode(), hashlib.sha256).hexdigest()

    def upload_url(self, upload: Upload) -> str:
        tenant, _, name = upload.key.split("/")
        query = urlencode({"user": upload.user, "type": upload.content_type, "size": upload.size, "sha256": upload.sha256,
                           "expires": upload.expires, "signature": self._signature(upload)})
        return f"{self._public_url}/v1/uploads/{tenant}/{name}?{query}"

    def verify(self, upload: Upload, signature: str) -> None:
        valid = hmac.compare_digest(self._signature(upload).encode(), signature.encode())
        if not valid or upload.expires <= time.time():
            raise Problem(403, "Upload-Adresse ungültig oder abgelaufen")

    async def write(self, key: str, chunks: AsyncIterator[bytes]) -> None:
        path, part = self._path(key), self._parts / secrets.token_hex(16)
        descriptor = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(descriptor, "wb") as file:
                async for chunk in chunks:
                    await asyncio.to_thread(file.write, chunk)
                file.flush()
                await asyncio.to_thread(os.fsync, file.fileno())
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.replace(part, path)
            await asyncio.to_thread(sync_folders, path.parent, self._root)
        finally:
            part.unlink(missing_ok=True)

    async def read(self, key: str) -> tuple[int, AsyncIterator[bytes]]:
        file = open(self._path(key), "rb")  # noqa: SIM115 - der Generator schliesst

        async def chunks() -> AsyncIterator[bytes]:
            with file:
                while chunk := await asyncio.to_thread(file.read, _CHUNK):
                    yield chunk

        return os.fstat(file.fileno()).st_size, chunks()

    async def delete(self, keys: Iterable[str]) -> list[str]:
        def remove() -> list[str]:
            failed = []
            for key in keys:
                try:
                    self._path(key).unlink(missing_ok=True)
                except (OSError, ValueError):
                    failed.append(key)
            return failed

        return await asyncio.to_thread(remove)

    def drop_parts(self, age_s: float) -> None:
        """Reste abgebrochener Schreibvorgänge nach einem Absturz."""
        for part in self._parts.iterdir():
            try:
                if part.stat().st_mtime < time.time() - age_s:
                    part.unlink()
            except FileNotFoundError:
                pass
