"""Schlüsselbund (P-02): alle Schlüssel dieser Installation in einer Datei, verschlüsselt mit einer Passphrase.

Ein zufälliger Hauptschlüssel verschlüsselt den Inhalt; Passphrase und Wiederherstellungscode verschlüsseln je eine
Kopie davon (scrypt, AES-256-GCM). Die Datei allein ist wertlos und darf deshalb kopiert werden. Ohne Passphrase und
ohne Code sind Datenbank, Dateien und Backups verloren.
"""

from __future__ import annotations

import base64
import fcntl
import getpass
import json
import os
import resource
import secrets
import stat
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from .sealing import Vault
from .storage import sync_folders

FORMAT = 1
MIN_PASSPHRASE = 12
_N, _R, _P = 2**17, 8, 1  # 128 MiB je Versuch
_PASSPHRASE, _RECOVERY = "passphrase", "recovery"


class KeyringError(Exception):
    """Verständlicher Grund, warum es keine Schlüssel gibt. Die Anwendung startet dann nicht."""


def _wrapping(secret: str, salt: bytes) -> AESGCM:
    return AESGCM(Scrypt(salt=salt, length=32, n=_N, r=_R, p=_P).derive(secret.encode()))


def _slot(kind: str, secret: str, master: bytes) -> dict[str, str]:
    salt, nonce = os.urandom(32), os.urandom(12)
    wrapped = _wrapping(secret, salt).encrypt(nonce, master, b"immo-keyring-" + kind.encode())
    return {"kind": kind, "salt": salt.hex(), "nonce": nonce.hex(), "key": wrapped.hex()}


def _code(text: str) -> str:
    """Wiederherstellungscode ohne Bindestriche, Leerzeichen und Kleinschreibung."""
    return "".join(c for c in text.upper() if c.isalnum())


def _strong(passphrase: str) -> str:
    if len(passphrase) < MIN_PASSPHRASE or len(set(passphrase)) < 5:
        raise KeyringError(f"Passphrase zu schwach: mindestens {MIN_PASSPHRASE} Zeichen, am besten mehrere Wörter")
    return passphrase


@dataclass
class Keyring:
    path: Path
    data: list[bytes] = field(repr=False)
    """Datenschlüssel, der aktuelle zuerst; mehr als einer nur während eines Wechsels."""
    backup: list[bytes] = field(repr=False)
    """Backup-Schlüssel, der aktuelle zuerst; frühere öffnen ältere Backups."""
    journal: bytes = field(repr=False)
    upload: bytes = field(repr=False)
    person: bytes = field(repr=False)
    _master: bytes = field(repr=False)
    _slots: list[dict[str, str]] = field(repr=False)
    _passphrase: str | None = field(default=None, repr=False)
    """None: mit dem Wiederherstellungscode geöffnet."""
    _seen: bytes | None = field(default=None, repr=False)
    """Datei, wie sie gelesen oder zuletzt geschrieben wurde; None: es gibt noch keine."""

    @classmethod
    def create(cls, path: Path, passphrase: str, *, journal: bytes | None = None, backup: bytes | None = None) -> Keyring:
        """`journal`, `backup`: bisherige Schlüssel, damit Löschjournal und ältere Backups lesbar bleiben."""
        master = secrets.token_bytes(32)
        ring = cls(path, [secrets.token_bytes(32)], [secrets.token_bytes(32)] + ([backup] if backup else []),
                   journal or secrets.token_bytes(32), secrets.token_bytes(32), secrets.token_bytes(32), master,
                   [_slot(_PASSPHRASE, _strong(passphrase), master)], passphrase)
        ring.save()
        return ring

    @classmethod
    def unlock(cls, path: Path, secret: str) -> Keyring:
        """`secret`: Passphrase oder Wiederherstellungscode."""
        try:
            with path.open("rb") as file:
                if stat.S_IMODE(os.fstat(file.fileno()).st_mode) & 0o077:
                    raise KeyringError("Schlüsselbund darf nur für den Besitzer lesbar sein (chmod 600)")
                raw = file.read(1_000_000)
        except OSError as error:
            raise KeyringError(f"Schlüsselbund {path} nicht lesbar: {error.strerror}. Kopie zurücklegen; ohne ihn sind "
                               "Datenbank, Dateien und Backups nicht lesbar") from None
        try:
            ring: dict[str, Any] = json.loads(raw)
            if ring["format"] != FORMAT:
                raise KeyringError("Schlüsselbund stammt aus einer anderen Programmversion")
            slots = [{k: str(s[k]) for k in ("kind", "salt", "nonce", "key")} for s in ring["slots"]][:4]
            master, passphrase = None, None
            for slot in slots:
                try:
                    given = _code(secret) if slot["kind"] == _RECOVERY else secret
                    master = _wrapping(given, bytes.fromhex(slot["salt"])).decrypt(
                        bytes.fromhex(slot["nonce"]), bytes.fromhex(slot["key"]), b"immo-keyring-" + slot["kind"].encode())
                    passphrase = secret if slot["kind"] == _PASSPHRASE else None
                    break
                except InvalidTag:
                    continue
            if master is None:
                raise KeyringError("Passphrase falsch oder Schlüsselbund beschädigt")
            keys = json.loads(AESGCM(master).decrypt(bytes.fromhex(ring["nonce"]), bytes.fromhex(ring["content"]),
                                                     b"immo-keyring"))
            out = cls(path, [bytes.fromhex(k) for k in keys["data"]], [bytes.fromhex(k) for k in keys["backup"]],
                      bytes.fromhex(keys["journal"]), bytes.fromhex(keys["upload"]), bytes.fromhex(keys["person"]), master,
                      slots, passphrase, raw)
            out.vault()
            return out
        except (InvalidTag, ValueError, KeyError, TypeError, AttributeError):
            raise KeyringError("Schlüsselbund ist beschädigt; Kopie zurücklegen") from None

    def changed(self) -> bool:
        """Ein anderer Befehl hat den Schlüsselbund seit dem Lesen geschrieben."""
        return (self.path.read_bytes() if self.path.exists() else None) != self._seen

    def save(self) -> None:
        """Nur über genau den Stand, der gelesen wurde: Sonst verlöre ein gleichzeitiger Befehl den neuen Schlüssel eines
        anderen, und der Bestand wäre unlesbar."""
        folder = os.open(self.path.parent, os.O_RDONLY)
        try:
            fcntl.flock(folder, fcntl.LOCK_EX)
            if self.changed():
                raise KeyringError(f"Schlüsselbund besteht schon: {self.path}" if self._seen is None else
                                   "Der Schlüsselbund wurde inzwischen von einem anderen Befehl geändert; hier wurde nichts "
                                   "gespeichert. Bitte wiederholen")
            self._write()
        finally:
            os.close(folder)

    def _write(self) -> None:
        nonce = os.urandom(12)
        keys = {"data": [k.hex() for k in self.data], "backup": [k.hex() for k in self.backup],
                "journal": self.journal.hex(), "upload": self.upload.hex(), "person": self.person.hex()}
        content = AESGCM(self._master).encrypt(nonce, json.dumps(keys).encode(), b"immo-keyring")
        part = self.path.with_name(self.path.name + ".neu")
        part.unlink(missing_ok=True)
        with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
            json.dump({"format": FORMAT, "slots": self._slots, "nonce": nonce.hex(), "content": content.hex()}, file)
            file.flush()
            os.fsync(file.fileno())
        self._seen = part.read_bytes()
        os.replace(part, self.path)
        sync_folders(self.path.parent, self.path.parent)

    def vault(self) -> Vault:
        return Vault(self.data, self.person)

    def protect(self, passphrase: str | None = None, *, code: bool = False) -> str | None:
        """Neue Passphrase, neuer Wiederherstellungscode oder beides, immer mit neuem Hauptschlüssel: Wer eine frühere Kopie
        öffnen konnte, kommt so nicht an spätere Inhalte. Deshalb endet auch das jeweils nicht Genannte: Der bisherige Code
        gilt nach jedem Aufruf nicht mehr. Der neue steht nirgends ausser in der Antwort."""
        wanted = _strong(passphrase) if passphrase is not None else self._passphrase
        if wanted is None:
            raise KeyringError("Mit dem Wiederherstellungscode geöffnet: zuerst eine neue Passphrase setzen")
        before = self._master, self._slots, self._passphrase
        self._master, self._passphrase = secrets.token_bytes(32), wanted
        self._slots = [_slot(_PASSPHRASE, wanted, self._master)]
        text = None
        if code:
            text = base64.b32encode(secrets.token_bytes(20)).decode()
            self._slots.append(_slot(_RECOVERY, text, self._master))
        try:
            self.save()
        except BaseException:
            self._master, self._slots, self._passphrase = before
            raise
        return "-".join(text[i:i + 4] for i in range(0, 32, 4)) if text else None

    def reopened(self) -> Keyring:
        """Der heutige Stand der Datei, sofern die Passphrase noch gilt."""
        if self._passphrase is None:
            raise KeyringError("Der Schlüsselbund wurde geändert; bitte neu starten")
        return Keyring.unlock(self.path, self._passphrase)

    def add_data_key(self) -> None:
        self.data.insert(0, secrets.token_bytes(32))
        self.save()

    def drop_old_data_keys(self) -> None:
        del self.data[1:]
        self.save()

    def add_backup_key(self) -> None:
        self.backup.insert(0, secrets.token_bytes(32))
        self.save()

    @property
    def has_recovery_code(self) -> bool:
        return any(s["kind"] == _RECOVERY for s in self._slots)


def read_secret(variable: str, prompt: str, ring: Path, *, repeat: bool = False) -> str:
    """Aus der in `variable` genannten Quelle (Pipe oder Datei), sonst am Terminal.

    Eine gewöhnliche Datei muss auf einem anderen Dateisystem liegen als der Schlüsselbund, etwa einem USB-Stick oder
    im Arbeitsspeicher: Daneben wäre die Passphrase wirkungslos. Eine zweite Partition desselben Datenträgers lässt sich
    hier nicht erkennen.
    """
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))  # kein Speicherabbild mit Schlüsseln und Inhalten
    if source := os.environ.get(variable):
        try:
            with open(source, "rb") as file:
                facts = os.fstat(file.fileno())
                if stat.S_ISREG(facts.st_mode):
                    if facts.st_mode & 0o077:
                        raise KeyringError(f"{variable}: Datei darf nur für den Besitzer lesbar sein (chmod 600)")
                    if facts.st_dev == ring.parent.stat().st_dev:
                        raise KeyringError(f"{variable}: Die Passphrase darf nicht auf demselben Dateisystem liegen wie "
                                           "der Schlüsselbund")
                secret = file.read(4096).decode().rstrip("\r\n")
        except (OSError, UnicodeDecodeError) as error:
            raise KeyringError(f"{variable}: nicht lesbar ({type(error).__name__})") from None
        if not secret:
            raise KeyringError(f"{variable}: leer")
        return secret
    if not sys.stdin.isatty():
        raise KeyringError(f"Passphrase fehlt: am Terminal starten oder {variable} setzen")
    secret = getpass.getpass(f"{prompt}: ")
    if repeat and getpass.getpass("Wiederholen: ") != secret:
        raise KeyringError("Eingaben stimmen nicht überein")
    return secret


def ring_path() -> Path:
    if not (name := os.environ.get("IMMO_KEYRING_FILE")):
        raise KeyringError("IMMO_KEYRING_FILE fehlt. Ohne Schlüsselbund startet nichts; einen unverschlüsselten Betrieb "
                           "gibt es nicht")
    return Path(name)


def from_env() -> Keyring:
    path = ring_path()
    if not path.exists():
        raise KeyringError(f"Schlüsselbund {path} fehlt. Kopie zurücklegen; ohne ihn sind Datenbank, Dateien und Backups "
                           "nicht lesbar")
    return Keyring.unlock(path, read_secret("IMMO_KEYRING_PASSPHRASE_FILE", "Passphrase des Schlüsselbunds", path))
