"""Tokenprüfung."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import replace
from typing import Any

import jwt
import pytest
from apisupport import Env, new_key, public_pem
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa
from immo_api.auth import TokenVerifier
from immo_api.problems import Problem


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _hmac_with_public_key(env: Env) -> str:
    """Algorithmus-Verwechslung: HS256 mit dem öffentlichen Schlüssel als Geheimnis."""
    claims = jwt.decode(env.token("x"), options={"verify_signature": False})
    signed = f"{_b64(json.dumps({'alg': 'HS256'}).encode())}.{_b64(json.dumps(claims).encode())}"
    mac = hmac.new(env.settings.public_keys[0], signed.encode(), hashlib.sha256).digest()
    return f"{signed}.{_b64(mac)}"


BAD: dict[str, Any] = {
    "foreign_key": lambda env: env.token("x", key=new_key()),
    "none_alg": lambda env: jwt.encode(jwt.decode(env.token("x"), options={"verify_signature": False}),
                                       None, algorithm="none"),  # type: ignore[arg-type]
    "hmac_confusion": _hmac_with_public_key,
    "expired": lambda env: env.token("x", iat=int(time.time()) - 600, exp=int(time.time()) - 120),
    "issued_in_future": lambda env: env.token("x", iat=int(time.time()) + 3600, exp=int(time.time()) + 3900),
    "not_yet_valid": lambda env: env.token("x", nbf=int(time.time()) + 600),
    "too_long_lived": lambda env: env.token("x", exp=int(time.time()) + 86_400),
    "issuer": lambda env: env.token("x", iss="https://evil.invalid"),
    "audience": lambda env: env.token("x", aud="other"),
    "no_exp": lambda env: env.token("x", exp=None),
    "no_iat": lambda env: env.token("x", iat=None),
    "no_sub": lambda env: env.token(None),
    "empty_sub": lambda env: env.token(""),
    "nul_sub": lambda env: env.token("a\u0000"),
    "garbage": lambda env: "a.b.c",
}


@pytest.mark.parametrize("name", BAD)
def test_invalid_tokens(env: Env, name: str) -> None:
    response = env.client.get("/v1/me", headers={"Authorization": f"Bearer {BAD[name](env)}"})
    assert response.status_code == 401, response.text


def test_no_backdoor_headers(env: Env) -> None:
    for headers in ({"X-User-Id": "admin"}, {"Authorization": "Basic YTpi"}, {"Authorization": "Bearer "}):
        assert env.client.get("/v1/me", headers=headers).status_code == 401


def test_same_subject_is_same_user(env: Env) -> None:
    assert env.ok("stabil", "GET", "/v1/me")["userId"] == env.ok("stabil", "GET", "/v1/me")["userId"]


def test_key_types(env: Env) -> None:
    for key, algorithm in ((ec.generate_private_key(ec.SECP256R1()), "ES256"),
                           (ed25519.Ed25519PrivateKey.generate(), "EdDSA")):
        verifier = TokenVerifier(replace(env.settings, public_keys=(env.settings.public_keys[0], public_pem(key))))
        token = env.token("k", key=key, algorithm=algorithm)
        assert verifier.subject(f"Bearer {token}")[1] == "k"
        with pytest.raises(Problem):
            TokenVerifier(env.settings).subject(f"Bearer {token}")


def test_configuration_fails_closed(env: Env) -> None:
    weak = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    for change in ({"public_keys": ()}, {"issuer": ""}, {"audience": ""}, {"public_keys": (b"geheim",)},
                   {"public_keys": (public_pem(weak),)}):
        with pytest.raises(ValueError):
            TokenVerifier(replace(env.settings, **change))
