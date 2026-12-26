"""Prüfung von OIDC-Bearer-Tokens. Kein Passwortsystem, keine Umgehung."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, replace
from http.client import HTTPResponse
from typing import Any
from urllib.request import HTTPRedirectHandler, Request, build_opener

import jwt
from cryptography.hazmat.primitives.asymmetric import ec, ed448, ed25519, rsa
from cryptography.hazmat.primitives.serialization import load_pem_public_key

from .config import Settings
from .problems import Problem

_log = logging.getLogger(__name__)
LEEWAY_S = 30
JWKS_REFRESH_S = 600.0
"""So oft wird neu geladen. Ein zurückgezogener Schlüssel gilt etwa so lange weiter, solange der Identity-Provider
antwortet; antwortet er nicht, bis zu `Settings.jwks_bridge_s` nach dem letzten erfolgreichen Abruf."""
JWKS_MIN_INTERVAL_S = 30.0
"""Höchstens so oft wird geladen, auch wenn Tokens mit unbekanntem Schlüssel eintreffen."""
JWKS_TIMEOUT_S = 5.0
JWKS_BYTES = 100_000
JWKS_KEYS = 10
_EC = {"secp256r1": "ES256", "secp384r1": "ES384", "secp521r1": "ES512"}


@dataclass(frozen=True)
class _Key:
    key: rsa.RSAPublicKey | ec.EllipticCurvePublicKey | ed25519.Ed25519PublicKey | ed448.Ed448PublicKey
    algorithms: tuple[str, ...]


def _key(key: object) -> _Key:
    """Algorithmen folgen aus dem Schlüsseltyp, nie aus dem Token. Private und symmetrische Schlüssel scheitern."""
    if isinstance(key, rsa.RSAPublicKey):
        if key.key_size < 2048:
            raise ValueError("RSA-Schlüssel unter 2048 Bit")
        return _Key(key, ("RS256", "RS384", "RS512", "PS256", "PS384", "PS512"))
    if isinstance(key, ec.EllipticCurvePublicKey) and key.curve.name in _EC:
        return _Key(key, (_EC[key.curve.name],))
    if isinstance(key, (ed25519.Ed25519PublicKey, ed448.Ed448PublicKey)):
        return _Key(key, ("EdDSA",))
    raise ValueError("Schlüsseltyp nicht unterstützt")


def parse_jwks(data: bytes) -> tuple[_Key, ...]:
    """Höchstens JWKS_KEYS brauchbare Signaturschlüssel; Unbrauchbares wird übergangen.

    Keiner ist eine gültige Antwort: Der Identity-Provider hat alle zurückgezogen. Kein JWKS ist ein ValueError.
    """
    document = json.loads(data)
    entries = document.get("keys") if isinstance(document, dict) else None
    if not isinstance(entries, list):
        raise ValueError("Kein JWKS")
    found: list[_Key] = []
    for entry in entries:
        if len(found) == JWKS_KEYS:
            break
        try:
            if entry.get("use", "sig") != "sig":
                continue
            key = _key(jwt.PyJWK(entry).key)
        except (jwt.PyJWTError, AttributeError, KeyError, TypeError, ValueError):
            continue
        allowed = tuple(a for a in key.algorithms if entry.get("alg", a) == a)
        if allowed:
            found.append(replace(key, algorithms=allowed))
    return tuple(found)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_: Any) -> None:
        return None  # nur die konfigurierte Adresse


def fetch_jwks(url: str) -> bytes:
    deadline, data = time.monotonic() + JWKS_TIMEOUT_S, b""
    response: HTTPResponse
    with build_opener(_NoRedirect).open(Request(url, headers={"Accept": "application/json"}),
                                        timeout=JWKS_TIMEOUT_S) as response:
        while chunk := response.read1(65536):
            data += chunk
            if len(data) > JWKS_BYTES or time.monotonic() > deadline:
                raise ValueError("Antwort zu gross oder zu langsam")
    return data


def _unauthorized() -> Problem:
    return Problem(401, "Gültiges Bearer-Token erforderlich", {"WWW-Authenticate": "Bearer"})


class TokenVerifier:
    def __init__(self, settings: Settings) -> None:
        if not settings.issuer or not settings.audience or not (settings.public_keys or settings.jwks_url):
            raise ValueError("Issuer, Audience und Schlüssel (PEM oder JWKS) sind Pflicht")
        self._issuer, self._audience = settings.issuer, settings.audience
        self._lifetime = settings.max_token_lifetime_s
        self._fixed = tuple(_key(load_pem_public_key(pem)) for pem in settings.public_keys)
        self._url, self._bridge_s = settings.jwks_url, settings.jwks_bridge_s
        self._loaded: tuple[_Key, ...] = ()
        self._loaded_at = self._tried_at = float("-inf")
        self._loading: asyncio.Task[bool] | None = None

    async def keep_fresh(self) -> None:
        while True:
            await asyncio.sleep(JWKS_REFRESH_S if await self._reload() else JWKS_MIN_INTERVAL_S)

    async def _reload(self) -> bool:
        """Lädt die Schlüssel neu; Gleichzeitige teilen sich einen Abruf. False: gescheitert oder gerade erst versucht."""
        if self._loading is None or self._loading.done():
            if time.monotonic() - self._tried_at < JWKS_MIN_INTERVAL_S:
                return False
            self._tried_at = time.monotonic()
            self._loading = asyncio.create_task(self._load())
        return await asyncio.shield(self._loading)

    async def _load(self) -> bool:
        try:
            self._loaded = await asyncio.to_thread(lambda: parse_jwks(fetch_jwks(self._url)))
        except Exception as error:  # noqa: BLE001 - die bisherigen Schlüssel gelten weiter
            _log.warning("Schlüssel des Identity-Providers nicht geladen: %s", type(error).__name__)
            return False
        self._loaded_at = time.monotonic()
        if not self._loaded:
            _log.warning("Der Identity-Provider nennt keinen brauchbaren Schlüssel; die bisherigen gelten nicht mehr")
        return True

    def _keys(self) -> tuple[_Key, ...]:
        fresh = time.monotonic() - self._loaded_at < self._bridge_s
        return self._fixed + (self._loaded if fresh else ())

    async def identify(self, authorization: str | None) -> tuple[str, str]:
        """(issuer, sub) oder 401. Passt kein bekannter Schlüssel, werden sie einmal neu geladen."""
        found = self._check(authorization)
        if found is None and self._url and await self._reload():
            found = self._check(authorization)
        if found is None:
            if not self._keys():
                raise Problem(503, "Anmeldung nicht verfügbar", {"Retry-After": "30"})
            raise _unauthorized()
        return found

    def _check(self, authorization: str | None) -> tuple[str, str] | None:
        """None: kein Schlüssel passt zur Signatur; jeder andere Mangel ergibt 401."""
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not token or len(token) > 8192:
            raise _unauthorized()
        for key in self._keys():
            try:
                claims = jwt.decode(
                    token, key.key, algorithms=list(key.algorithms),
                    issuer=self._issuer, audience=self._audience, leeway=LEEWAY_S,
                    options={"require": ["exp", "iat", "iss", "aud", "sub"]},
                )
                subject = claims["sub"]
                if not (isinstance(subject, str) and 0 < len(subject) <= 255 and subject.isprintable()):
                    raise _unauthorized()
                if claims["exp"] - claims["iat"] > self._lifetime:
                    raise _unauthorized()
                return self._issuer, subject
            except (jwt.InvalidSignatureError, jwt.InvalidAlgorithmError):
                continue
            except (jwt.PyJWTError, TypeError, ValueError, OverflowError):
                raise _unauthorized() from None
        return None
