"""Tokenprüfung."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from typing import Any

import jwt
import pytest
from apisupport import Env, new_key, public_pem
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa
from immo_api import auth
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
        assert asyncio.run(verifier.identify(f"Bearer {token}"))[1] == "k"
        with pytest.raises(Problem):
            asyncio.run(TokenVerifier(env.settings).identify(f"Bearer {token}"))


def test_configuration_fails_closed(env: Env) -> None:
    weak = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    for change in ({"public_keys": ()}, {"issuer": ""}, {"audience": ""}, {"public_keys": (b"geheim",)},
                   {"public_keys": (public_pem(weak),)}, {"jwks_url": "http://idp.test.invalid/jwks"},
                   {"jwks_url": "https://a@b.invalid/jwks"}, {"jwks_url": "file:///etc/passwd"}):
        with pytest.raises(ValueError):
            TokenVerifier(replace(env.settings, **change))


def _jwk(key: Any, kid: str, **changes: Any) -> dict[str, Any]:
    kind = jwt.algorithms.RSAAlgorithm if isinstance(key, rsa.RSAPrivateKey) else jwt.algorithms.ECAlgorithm
    entry: dict[str, Any] = json.loads(kind.to_jwk(key.public_key()))
    return entry | {"kid": kid, "use": "sig"} | changes


class Provider:
    """Schlüsseladresse eines Identity-Providers; zählt Abrufe."""

    def __init__(self) -> None:
        self.body: bytes | None = None
        self.keys: list[dict[str, Any]] = []
        self.status, self.location, self.calls = 200, "", 0
        self.url = ""


@contextmanager
def provider() -> Iterator[Provider]:
    state = Provider()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            state.calls += 1
            data = state.body if state.body is not None else json.dumps({"keys": state.keys}).encode()
            self.send_response(state.status)
            if state.location:
                self.send_header("Location", state.location)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    state.url = f"http://127.0.0.1:{server.server_port}/jwks"
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()


def _later(monkeypatch: pytest.MonkeyPatch, seconds: float) -> None:
    now = time.monotonic
    monkeypatch.setattr(auth.time, "monotonic", lambda: now() + seconds)


def test_rotation_with_two_keys_at_once(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    old, new, never = new_key(), ec.generate_private_key(ec.SECP256R1()), new_key()

    async def run() -> None:
        verifier = TokenVerifier(replace(env.settings, public_keys=(), jwks_url=idp.url))

        async def status(key: Any, algorithm: str = "RS256") -> int:
            try:
                assert (await verifier.identify(f"Bearer {env.token('k', key=key, algorithm=algorithm)}"))[1] == "k"
            except Problem as problem:
                return problem.status
            return 200

        idp.keys = [_jwk(old, "a")]
        assert await asyncio.gather(*(status(old) for _ in range(5))) == [200] * 5 and idp.calls == 1
        idp.keys = [_jwk(old, "a"), _jwk(new, "b")]
        # innerhalb der Sperrfrist kein neuer Abruf, auch nicht durch viele fremde Tokens
        assert await status(new, "ES256") == 401 and await status(never) == 401 and idp.calls == 1
        _later(monkeypatch, 31)
        assert await status(new, "ES256") == 200 and await status(old) == 200 and idp.calls == 2
        idp.keys = [_jwk(new, "b")]
        _later(monkeypatch, 62)
        assert await status(never) == 401 and await status(old) == 401 and await status(new, "ES256") == 200
        # der Provider fällt aus: die letzten Schlüssel gelten weiter, aber nicht unbegrenzt
        idp.status = 500
        _later(monkeypatch, 1800)
        assert await status(never) == 401 and await status(new, "ES256") == 200
        _later(monkeypatch, 1800)  # zählt zum vorigen dazu
        assert await status(new, "ES256") == 503

    with provider() as idp:
        asyncio.run(run())


def test_key_address_is_never_left(env: Env) -> None:
    key = new_key()

    async def run(verifier: TokenVerifier) -> int:
        token = jwt.encode(jwt.decode(env.token("x"), options={"verify_signature": False}), key, algorithm="RS256",
                           headers={"jku": other.url, "kid": "a"})
        try:
            await verifier.identify(f"Bearer {token}")
        except Problem as problem:
            return problem.status
        return 200

    with provider() as idp, provider() as other:
        other.keys = [_jwk(key, "a")]
        idp.status, idp.location = 302, other.url
        assert asyncio.run(run(TokenVerifier(replace(env.settings, public_keys=(), jwks_url=idp.url)))) == 503
        assert idp.calls == 1 and other.calls == 0
        # mit festem Schlüssel daneben bleibt die Anmeldung möglich
        assert asyncio.run(run(TokenVerifier(replace(env.settings, public_keys=(public_pem(key),), jwks_url=idp.url)))) == 200


def test_unusable_keys_are_skipped() -> None:
    good, weak = new_key(), rsa.generate_private_key(public_exponent=65537, key_size=1024)
    private = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(good))
    bad = [{"kty": "oct", "k": "Z2VoZWlt", "alg": "HS256"}, _jwk(weak, "w"), private | {"kid": "p"}, "x", {},
           _jwk(good, "e", use="enc"), _jwk(good, "h", alg="HS256")]
    keys = auth.parse_jwks(json.dumps({"keys": [*bad, _jwk(good, "g", alg="RS256")]}).encode())
    assert [k.algorithms for k in keys] == [("RS256",)]
    # erst filtern, dann begrenzen
    many = [*bad * 3, *(_jwk(good, f"g{n}") for n in range(12))]
    assert len(auth.parse_jwks(json.dumps({"keys": many}).encode())) == auth.JWKS_KEYS
    for data in (json.dumps({"keys": bad}), '{"keys": []}'):
        assert auth.parse_jwks(data.encode()) == ()
    for data in ("[]", "{", "{}", '{"keys": 1}', '{"error": "x"}'):
        with pytest.raises(ValueError):
            auth.parse_jwks(data.encode())


@pytest.mark.parametrize("status,body,expected", [
    (200, b'{"keys": []}', 503), (200, b'{"keys": [{"kty": "oct", "k": "eA"}]}', 503),  # alle zurückgezogen
    (500, b'{"keys": []}', 200), (200, b"<html>Wartung</html>", 200), (200, b"{}", 200)])  # gestört
def test_empty_key_set_withdraws_but_failure_does_not(env: Env, monkeypatch: pytest.MonkeyPatch, status: int, body: bytes,
                                                      expected: int) -> None:
    async def run() -> int:
        verifier = TokenVerifier(replace(env.settings, public_keys=(), jwks_url=idp.url))
        await verifier.identify(f"Bearer {env.token('k')}")
        idp.status, idp.body = status, body
        _later(monkeypatch, 31)
        await verifier._reload()
        try:
            await verifier.identify(f"Bearer {env.token('k')}")
        except Problem as problem:
            return problem.status
        return 200

    with provider() as idp:
        idp.keys = [_jwk(env.key, "a")]
        assert asyncio.run(run()) == expected and idp.calls == 2


@pytest.mark.parametrize("seconds", [0.0, 899.0, 86401.0, float("nan")])
def test_bridge_is_bounded(env: Env, seconds: float) -> None:
    with pytest.raises(ValueError):
        replace(env.settings, jwks_bridge_s=seconds)


def test_app_loads_keys_at_start(env: Env) -> None:
    from test_api_limits import limited

    with provider() as idp:
        idp.keys = [_jwk(env.key, "a")]
        with limited(env, public_keys=(), jwks_url=idp.url) as live:
            assert live.call("k", "GET", "/v1/me").status_code == 200
            assert live.client.get("/v1/me", headers={"Authorization": f"Bearer {env.token('k', key=new_key())}"}
                                   ).status_code == 401
        assert idp.calls == 1
