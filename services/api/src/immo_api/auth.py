"""Prüfung von OIDC-Bearer-Tokens. Kein Passwortsystem, keine Umgehung."""

from __future__ import annotations

from dataclasses import dataclass

import jwt
from cryptography.hazmat.primitives.asymmetric import ec, ed448, ed25519, rsa
from cryptography.hazmat.primitives.serialization import load_pem_public_key

from .config import Settings
from .problems import Problem

LEEWAY_S = 30
_EC = {"secp256r1": "ES256", "secp384r1": "ES384", "secp521r1": "ES512"}


@dataclass(frozen=True)
class _Key:
    key: rsa.RSAPublicKey | ec.EllipticCurvePublicKey | ed25519.Ed25519PublicKey | ed448.Ed448PublicKey
    algorithms: tuple[str, ...]


def _load(pem: bytes) -> _Key:
    """Algorithmen folgen aus dem Schlüsseltyp, nie aus dem Token."""
    key = load_pem_public_key(pem)
    if isinstance(key, rsa.RSAPublicKey):
        if key.key_size < 2048:
            raise ValueError("RSA-Schlüssel unter 2048 Bit")
        return _Key(key, ("RS256", "RS384", "RS512", "PS256", "PS384", "PS512"))
    if isinstance(key, ec.EllipticCurvePublicKey) and key.curve.name in _EC:
        return _Key(key, (_EC[key.curve.name],))
    if isinstance(key, (ed25519.Ed25519PublicKey, ed448.Ed448PublicKey)):
        return _Key(key, ("EdDSA",))
    raise ValueError("Schlüsseltyp nicht unterstützt")


def _unauthorized() -> Problem:
    return Problem(401, "Gültiges Bearer-Token erforderlich", {"WWW-Authenticate": "Bearer"})


class TokenVerifier:
    def __init__(self, settings: Settings) -> None:
        if not settings.issuer or not settings.audience or not settings.public_keys:
            raise ValueError("Issuer, Audience und Schlüssel sind Pflicht")
        self._issuer, self._audience = settings.issuer, settings.audience
        self._lifetime = settings.max_token_lifetime_s
        self._keys = tuple(_load(pem) for pem in settings.public_keys)

    def subject(self, authorization: str | None) -> tuple[str, str]:
        """(issuer, sub) oder 401."""
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not token or len(token) > 8192:
            raise _unauthorized()
        for key in self._keys:
            try:
                claims = jwt.decode(
                    token, key.key, algorithms=list(key.algorithms),
                    issuer=self._issuer, audience=self._audience, leeway=LEEWAY_S,
                    options={"require": ["exp", "iat", "iss", "aud", "sub"]},
                )
                subject = claims["sub"]
                if not (isinstance(subject, str) and 0 < len(subject) <= 255 and subject.isprintable()):
                    break
                if claims["exp"] - claims["iat"] > self._lifetime:
                    break
                return self._issuer, subject
            except (jwt.InvalidSignatureError, jwt.InvalidAlgorithmError):
                continue
            except (jwt.PyJWTError, TypeError, ValueError, OverflowError):
                break
        raise _unauthorized()
