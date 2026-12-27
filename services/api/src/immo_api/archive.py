"""Verschlüsselte Backup-Datei: Kopf im Klartext, danach AES-256-GCM in Blöcken.

Jeder Block ist an Datei, Position und Ende gebunden. Geändertes, Vertauschtes, Angehängtes und Abgeschnittenes fällt
beim Lesen auf, bevor der betroffene Block verarbeitet wird. Inhalt: benannte Abschnitte, zuletzt das Manifest.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIC = b"IMMO-BACKUP\n"
FORMAT = 1
MANIFEST = "manifest.json"
_BLOCK = 1024 * 1024
_TAG = 16
_MAX_HEAD = 4096


class BackupError(Exception):
    """Verständlicher Grund, warum ein Backup nicht entstand oder nicht verwendbar ist."""


def _cipher(key: bytes, salt: bytes, head: bytes) -> AESGCM:
    if len(key) < 32:
        raise BackupError("Backup-Schlüssel braucht mindestens 32 Byte")
    return AESGCM(HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=b"immo-backup" + head).derive(key))


def _nonce(number: int, last: bool) -> bytes:
    return number.to_bytes(11, "big") + bytes([last])


class Writer:
    """Schreibt Abschnitte und führt deren Prüfsummen; ohne `close` ist die Datei unvollständig."""

    def __init__(self, file: BinaryIO, key: bytes, head: dict[str, Any]) -> None:
        salt = os.urandom(32)
        raw = json.dumps({**head, "format": FORMAT, "salt": salt.hex()}, sort_keys=True).encode()
        self._file, self._cipher = file, _cipher(key, salt, raw)
        self._buffer, self._number = bytearray(), 0
        self.sections: dict[str, dict[str, Any]] = {}
        self._name, self._digest, self._size = "", hashlib.sha256(), 0
        file.write(MAGIC + len(raw).to_bytes(4, "big") + raw)

    def _put(self, data: bytes) -> None:
        self._buffer += data
        while len(self._buffer) > _BLOCK:  # der letzte Block bleibt offen: er trägt das Ende-Kennzeichen
            self._seal(bytes(self._buffer[:_BLOCK]), False)
            del self._buffer[:_BLOCK]

    def _seal(self, data: bytes, last: bool) -> None:
        self._file.write(self._cipher.encrypt(_nonce(self._number, last), data, None))
        self._number += 1

    def begin(self, name: str) -> None:
        raw = name.encode()
        self._name, self._digest, self._size = name, hashlib.sha256(), 0
        self._put(len(raw).to_bytes(2, "big") + raw)

    def data(self, chunk: bytes) -> None:
        if chunk:
            self._digest.update(chunk)
            self._size += len(chunk)
            self._put(len(chunk).to_bytes(4, "big") + chunk)

    def end(self) -> dict[str, Any]:
        self._put(bytes(4))
        self.sections[self._name] = {"size": self._size, "sha256": self._digest.hexdigest()}
        return self.sections[self._name]

    def close(self, manifest: dict[str, Any]) -> None:
        sections = dict(self.sections)
        self.begin(MANIFEST)
        self.data(json.dumps({**manifest, "sections": sections}, sort_keys=True).encode())
        self.end()
        self._seal(bytes(self._buffer), True)


def read_head(file: BinaryIO) -> tuple[dict[str, Any], bytes]:
    """Kopf ohne Schlüssel lesbar: Kennung und Zeitpunkt, keine Inhalte. Echt ist er erst nach dem Entschlüsseln."""
    if file.read(len(MAGIC)) != MAGIC:
        raise BackupError("Keine Backup-Datei von 3D-Immo")
    length = int.from_bytes(file.read(4), "big")
    raw = file.read(length) if length <= _MAX_HEAD else b""
    try:
        head = json.loads(raw)
        if head["format"] != FORMAT:
            raise BackupError(f"Backup-Format {head['format']!s:.20} wird von dieser Programmversion nicht unterstützt")
        str(head["id"]), str(head["createdAt"]), bytes.fromhex(head["salt"])
    except (ValueError, KeyError, TypeError):
        raise BackupError("Backup-Datei ist beschädigt (Kopf)") from None
    return head, raw


class Reader:
    def __init__(self, path: Path, key: bytes | Sequence[bytes], identity: str | None = None) -> None:
        """`key`: einer oder mehrere, von denen einer passt. `identity`: Kennung des bereits geprüften Backups; ein
        ausgetauschtes wird abgewiesen."""
        try:
            self._file: BinaryIO = path.open("rb")
        except OSError as error:
            raise BackupError(f"Backup-Datei nicht lesbar: {error.strerror}") from None
        try:
            self.head, raw = read_head(self._file)
            if identity not in (None, self.head["id"]):
                raise BackupError("Die Backup-Datei wurde während des Vorgangs ausgetauscht")
            keys, salt = [key] if isinstance(key, bytes) else key, bytes.fromhex(self.head["salt"])
            self._cipher = self._fitting([_cipher(k, salt, raw) for k in keys])
        except BaseException:
            self._file.close()
            raise
        self._plain = self._blocks()
        self._buffer = b""

    def _fitting(self, ciphers: list[AESGCM]) -> AESGCM:
        """Nach einem Wechsel des Backup-Schlüssels öffnet der frühere die älteren Backups."""
        if len(ciphers) > 1:
            start = self._file.tell()
            block, more = self._file.read(_BLOCK + _TAG), self._file.read(1)
            self._file.seek(start)
            for cipher in ciphers:
                try:
                    cipher.decrypt(_nonce(0, not more), block, None)
                    return cipher
                except (InvalidTag, ValueError):
                    continue
        return ciphers[0]

    def __enter__(self) -> Reader:
        return self

    def __exit__(self, *_: object) -> None:
        self._file.close()

    def _blocks(self) -> Iterator[bytes]:
        number, block = 0, self._file.read(_BLOCK + _TAG)
        while True:
            following = self._file.read(_BLOCK + _TAG)
            try:
                yield self._cipher.decrypt(_nonce(number, not following), block, None)
            except InvalidTag:
                raise BackupError("Backup ist beschädigt, unvollständig, verändert oder mit einem anderen Schlüssel "
                                  f"erstellt (Block {number})") from None
            if not following:
                return
            number, block = number + 1, following

    def _take(self, size: int) -> bytes:
        while len(self._buffer) < size:
            block = next(self._plain, None)
            if block is None:
                raise BackupError("Backup ist unvollständig")
            self._buffer += block
        data, self._buffer = self._buffer[:size], self._buffer[size:]
        return data

    def sections(self) -> Iterator[tuple[str, Iterator[bytes]]]:
        """Der Reihe nach; nicht gelesene Reste eines Abschnitts werden übersprungen."""
        while True:
            if not self._buffer and (block := next(self._plain, None)) is not None:
                self._buffer = block
            if not self._buffer:
                return
            name = self._take(int.from_bytes(self._take(2), "big")).decode(errors="replace")
            content = self._content()
            yield name, content
            for _ in content:
                pass

    def _content(self) -> Iterator[bytes]:
        while length := int.from_bytes(self._take(4), "big"):
            if length > 64 * _BLOCK:
                raise BackupError("Backup ist beschädigt (Abschnitt)")
            yield self._take(length)


def authentic_head(path: Path, key: bytes | Sequence[bytes]) -> dict[str, Any]:
    """Kopf eines mit diesem Schlüssel erstellten Backups; entschlüsselt dafür nur den ersten Block."""
    with Reader(path, key) as reader:
        next(reader._plain)
        return reader.head


def verify(path: Path, key: bytes | Sequence[bytes]) -> dict[str, Any]:
    """Liest die ganze Datei, vergleicht jede Prüfsumme mit dem Manifest und liefert es."""
    found: dict[str, dict[str, Any]] = {}
    manifest: dict[str, Any] | None = None
    with Reader(path, key) as reader:
        for name, content in reader.sections():
            if manifest is not None or name in found:
                raise BackupError("Backup ist beschädigt (Reihenfolge)")
            if name == MANIFEST:
                try:
                    manifest = json.loads(b"".join(content))
                except ValueError:
                    raise BackupError("Backup ist beschädigt (Manifest)") from None
                continue
            digest, size = hashlib.sha256(), 0
            for chunk in content:
                digest.update(chunk)
                size += len(chunk)
            found[name] = {"size": size, "sha256": digest.hexdigest()}
        if manifest is None:
            raise BackupError("Backup ist unvollständig: Manifest fehlt")
        if manifest.get("id") != reader.head["id"] or manifest.get("createdAt") != reader.head["createdAt"]:
            raise BackupError("Backup ist beschädigt (Kennung)")
    expected = manifest.get("sections")
    if expected != found:
        wrong = sorted(n for n in {*found, *(expected or {})} if found.get(n) != (expected or {}).get(n))
        raise BackupError(f"Prüfsumme stimmt nicht: {', '.join(wrong[:5])}")
    return manifest
