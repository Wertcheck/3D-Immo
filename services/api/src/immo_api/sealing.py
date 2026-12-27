"""Verschlüsselung gespeicherter Inhalte (P-02, ADR-0018): Datenbankfelder und Dateien, AES-256-GCM.

Ein Wert oder eine Datei nennt vorn den verwendeten Schlüssel. Was sich nicht prüfen lässt, ist ein Fehler; es gibt
keinen Weg, der dann Unverschlüsseltes liest oder schreibt.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
from collections.abc import Iterator, Sequence
from typing import Any, BinaryIO

import asyncpg  # type: ignore[import-untyped]
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIC = b"IMMOENC1"
_ID, _SALT, _NONCE, _TAG = 4, 32, 12, 16
HEAD = len(MAGIC) + _ID + _SALT
BLOCK = 256 * 1024
#: Kennung einer Person in `users.subject`: eine Prüfsumme mit Schlüssel statt der Kennung des Anmeldeanbieters
PERSON = re.compile(r"h1:[0-9a-f]{64}")


class SealError(Exception):
    """Gespeichertes ist nicht lesbar: beschädigt, verändert, unverschlüsselt oder mit unbekanntem Schlüssel."""


def _derive(key: bytes, info: bytes, length: int = 32, salt: bytes | None = None) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(key)


def key_id(key: bytes) -> bytes:
    """Kennung eines Schlüssels; verrät nichts über ihn."""
    return _derive(key, b"immo-key-id", _ID)


class Vault:
    """Datenschlüssel: Der erste verschlüsselt, alle entschlüsseln."""

    def __init__(self, keys: Sequence[bytes], person_key: bytes) -> None:
        if not keys or min(len(k) for k in (*keys, person_key)) < 32:
            raise SealError("Datenschlüssel fehlt oder ist zu kurz")
        self.active = key_id(keys[0])
        self._fields = {key_id(k): AESGCM(_derive(k, b"immo-field")) for k in keys}
        self._files = {key_id(k): _derive(k, b"immo-file") for k in keys}
        self._person = person_key

    def person(self, issuer: str, subject: str) -> str:
        return "h1:" + hmac.new(self._person, f"{issuer}\n{subject}".encode(), hashlib.sha256).hexdigest()

    def seal(self, text: str) -> bytes:
        head, nonce = b"\x01" + self.active, os.urandom(_NONCE)
        return head + nonce + self._fields[self.active].encrypt(nonce, text.encode(), b"immo-field" + head)

    def unseal(self, data: bytes) -> str:
        head, nonce = bytes(data[:1 + _ID]), bytes(data[1 + _ID:1 + _ID + _NONCE])
        cipher = self._fields.get(head[1:])
        if cipher is None or head[:1] != b"\x01":
            raise SealError("Ein Datenbankfeld ist unverschlüsselt, beschädigt oder gehört zu einem anderen Schlüssel")
        try:
            return cipher.decrypt(nonce, bytes(data[1 + _ID + _NONCE:]), b"immo-field" + head).decode()
        except (InvalidTag, ValueError):
            raise SealError("Ein Datenbankfeld ist beschädigt oder verändert") from None

    def _cipher(self, name: str, head: bytes) -> AESGCM:
        key = self._files.get(head[len(MAGIC):len(MAGIC) + _ID])
        if len(head) != HEAD or not head.startswith(MAGIC) or key is None:
            raise SealError("Eine Datei der Ablage ist unverschlüsselt, beschädigt oder gehört zu einem anderen Schlüssel")
        # an ihren Namen gebunden: vertauschte Dateien fallen auf
        return AESGCM(_derive(key, b"immo-file" + head[:-_SALT] + name.encode(), salt=head[-_SALT:]))

    def file_writer(self, name: str, file: BinaryIO) -> FileWriter:
        head = MAGIC + self.active + os.urandom(_SALT)
        file.write(head)
        return FileWriter(self._cipher(name, head), file)

    def read_file(self, name: str, file: BinaryIO) -> Iterator[bytes]:
        """Geprüfte Blöcke; bei einer Veränderung eine Ausnahme statt des betroffenen Blocks."""
        cipher = self._cipher(name, file.read(HEAD))
        number, block = 0, file.read(BLOCK + _TAG)
        while True:
            following = file.read(BLOCK + _TAG)
            try:
                yield cipher.decrypt(_counter(number, not following), block, None)
            except (InvalidTag, ValueError):
                raise SealError("Eine Datei der Ablage ist beschädigt, unvollständig oder verändert") from None
            if not following:
                return
            number, block = number + 1, following

    def key_of_file(self, file: BinaryIO) -> bytes | None:
        """Kennung des bekannten Schlüssels, sonst None; prüft nicht den Inhalt."""
        head = file.read(HEAD)
        identity = head[len(MAGIC):len(MAGIC) + _ID]
        return identity if len(head) == HEAD and head.startswith(MAGIC) and identity in self._files else None


def _counter(number: int, last: bool) -> bytes:
    return number.to_bytes(11, "big") + bytes([last])


class FileWriter:
    """Ohne `close` fehlt der letzte Block, und die Datei gilt als unvollständig."""

    def __init__(self, cipher: AESGCM, file: BinaryIO) -> None:
        self._cipher, self._file, self._buffer, self._number = cipher, file, bytearray(), 0

    def write(self, chunk: bytes) -> None:
        self._buffer += chunk
        while len(self._buffer) > BLOCK:
            self._put(bytes(self._buffer[:BLOCK]), False)
            del self._buffer[:BLOCK]

    def close(self) -> None:
        self._put(bytes(self._buffer), True)

    def _put(self, data: bytes, last: bool) -> None:
        self._file.write(self._cipher.encrypt(_counter(self._number, last), data, None))
        self._number += 1


def plain_size(stored: int) -> int:
    body = stored - HEAD
    return max(0, body - _TAG * -(-body // (BLOCK + _TAG)))


async def attach(connection: asyncpg.Connection, vault: Vault) -> None:
    """Jede `bytea`-Spalte ist ein verschlüsselter Text (0008): Python sieht nur Text, die Datenbank nur Bytes.

    Eine Abfrage kann die Verschlüsselung damit nicht vergessen.
    """
    await connection.set_type_codec("bytea", schema="pg_catalog", encoder=vault.seal, decoder=vault.unseal,
                                    format="binary")


async def sealed_columns(connection: asyncpg.Connection) -> dict[str, list[str]]:
    """Tabelle -> verschlüsselte Spalten."""
    out: dict[str, list[str]] = {}
    for row in await connection.fetch(
            "SELECT c.relname, a.attname FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid "
            "WHERE c.relnamespace = 'immo'::regnamespace AND c.relkind = 'r' AND a.attnum > 0 AND NOT a.attisdropped "
            "AND a.atttypid = 'bytea'::regtype ORDER BY c.relname, a.attnum"):
        out.setdefault(row["relname"], []).append(row["attname"])
    return out


UNENCRYPTED = ("Die Datenbank ist nicht verschlüsselt; so startet die Anwendung nicht. Bestand übernehmen: "
               "docs/architecture/ENCRYPTION.md, Abschnitt Umstellung")


async def check_database(connection: asyncpg.Connection) -> None:
    """Verschlüsseltes Schema, und der Schlüssel passt zu dieser Datenbank."""
    if await connection.fetchval("SELECT to_regprocedure('immo.key_check(bytea)') IS NULL"):
        raise SealError(UNENCRYPTED)
    if await connection.fetchval("SELECT immo.key_check($1)", "3d-immo") != "3d-immo":
        raise SealError("Prüfwert der Datenbank fehlt; sie ist unvollständig oder verändert")


# COPY-Textformat: Backups enthalten Klartext in eigener Verschlüsselung und hängen so nicht am Datenschlüssel

_ESCAPES = {b"\\": b"\\\\", b"\b": b"\\b", b"\f": b"\\f", b"\n": b"\\n", b"\r": b"\\r", b"\t": b"\\t", b"\v": b"\\v"}
_PLAIN = {v[1:]: k for k, v in _ESCAPES.items()}
NULL = b"\\N"


def to_copy(text: str) -> bytes:
    return re.sub(rb"[\\\x08\x0c\n\r\t\x0b]", lambda m: _ESCAPES[m[0]], text.encode())


def from_copy(field: bytes) -> str:
    return re.sub(rb"\\(.)", lambda m: _PLAIN[m[1]], field, flags=re.DOTALL).decode()


class Rows:
    """Rechnet Spalten eines COPY-Stroms im Textformat um, Zeile für Zeile."""

    def __init__(self, names: Sequence[str], convert: dict[str, Any]) -> None:
        """`convert`: Spalte -> Funktion (Feld, ganze Zeile als Spalte -> Feld); NULL bleibt NULL."""
        self._names, self._convert, self._rest = list(names), convert, bytearray()

    def feed(self, chunk: bytes) -> bytes:
        if not self._convert:
            return chunk
        start = len(self._rest)
        self._rest += chunk
        end = self._rest.rfind(b"\n", start) + 1
        if not end:
            return b""
        lines = bytes(self._rest[:end])
        del self._rest[:end]
        return b"".join(self._line(line) + b"\n" for line in lines[:-1].split(b"\n"))

    def _line(self, line: bytes) -> bytes:
        row = dict(zip(self._names, line.split(b"\t"), strict=True))
        for name, function in self._convert.items():
            if row[name] != NULL:
                row[name] = function(row[name], row)
        return b"\t".join(row.values())

    def end(self) -> None:
        if self._rest:
            raise SealError("Tabelle ist unvollständig")


def opening(vault: Vault, names: Sequence[str], sealed: Sequence[str]) -> Rows:
    """Aus der Datenbank ins Backup."""
    return Rows(names, {n: lambda field, _: to_copy(vault.unseal(bytes.fromhex(field[3:].decode()))) for n in sealed})


def closing(vault: Vault, table: str, names: Sequence[str], sealed: Sequence[str]) -> Rows:
    """Aus dem Backup in die Datenbank; aus Backups von vor 0008 kommen auch Kennungen von Personen im Klartext."""
    convert: dict[str, Any] = {n: lambda field, _: b"\\\\x" + vault.seal(from_copy(field)).hex().encode() for n in sealed}
    if table == "users":
        def person(field: bytes, row: dict[str, bytes]) -> bytes:
            subject = from_copy(field)
            known = PERSON.fullmatch(subject)
            return field if known else vault.person(from_copy(row["issuer"]), subject).encode()

        convert["subject"] = person
    return Rows(names, convert)
