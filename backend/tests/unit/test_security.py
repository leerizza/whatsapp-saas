"""UAT-001 token rules (the live-membership half needs a database)."""

import time
from collections.abc import Callable
from uuid import uuid4

import httpx
import jwt
import pytest

from app.core.errors import ApiError
from app.core.security import JwksCache, TokenVerifier
from tests.conftest import AUDIENCE, ISSUER, SigningKey


class Endpoint:
    def __init__(self, *keys: SigningKey) -> None:
        self.keys = list(keys)
        self.calls = 0
        self.down = False

    def __call__(self, _: httpx.Request) -> httpx.Response:
        self.calls += 1
        if self.down:
            return httpx.Response(500)
        return httpx.Response(200, json={"keys": [key.jwk() for key in self.keys]})


def build(endpoint: Endpoint, clock: Callable[[], float] = time.monotonic) -> TokenVerifier:
    client = httpx.Client(transport=httpx.MockTransport(endpoint))
    return TokenVerifier(JwksCache("http://jwks.test", client, clock=clock), ISSUER, AUDIENCE)


def rejected(verifier: TokenVerifier, token: str) -> int:
    with pytest.raises(ApiError) as error:
        verifier.verify(token)
    return error.value.status


def test_valid_token(signing_key: SigningKey) -> None:
    user_id = uuid4()
    principal = build(Endpoint(signing_key)).verify(signing_key.token(user_id, "A@Example.com"))
    assert (principal.user_id, principal.email) == (user_id, "a@example.com")


@pytest.mark.parametrize(
    "overrides",
    [
        {"exp": 1},
        {"exp": None},
        {"iss": "https://attacker.test"},
        {"aud": "other"},
        {"sub": "not-a-uuid"},
        {"sub": None},
        {"email": None},
        {"email": ""},
        {"role": "anon"},
        {"role": "service_role"},
        {"is_anonymous": True},
    ],
)
def test_invalid_claims(signing_key: SigningKey, overrides: dict[str, object]) -> None:
    claims: dict[str, object] = {"email": "a@example.com", **overrides}
    token = signing_key.token(uuid4(), **claims)  # type: ignore[arg-type]
    assert rejected(build(Endpoint(signing_key)), token) == 401


def test_forged_signature(signing_key: SigningKey) -> None:
    impostor = SigningKey(signing_key.key_id)
    token = impostor.token(uuid4(), "a@example.com")
    assert rejected(build(Endpoint(signing_key)), token) == 401


def test_shared_secret_and_unsigned_tokens_are_rejected(signing_key: SigningKey) -> None:
    endpoint = Endpoint(signing_key)
    claims = {"sub": str(uuid4()), "iss": ISSUER, "aud": AUDIENCE, "exp": time.time() + 60}
    headers = {"kid": signing_key.key_id}
    secret = "a-shared-secret-that-is-long-enough-for-hs256"
    verifier = build(endpoint)
    assert rejected(verifier, jwt.encode(claims, secret, "HS256", headers=headers)) == 401
    assert rejected(verifier, jwt.encode(claims, "", "none", headers=headers)) == 401
    assert rejected(verifier, "garbage") == 401
    assert endpoint.calls == 0


def test_key_rotation_and_bounded_refresh(signing_key: SigningKey) -> None:
    now = [0.0]
    endpoint = Endpoint(signing_key)
    verifier = build(endpoint, clock=lambda: now[0])
    rotated = SigningKey("rotated")
    verifier.verify(signing_key.token(uuid4(), "a@example.com"))
    for _ in range(20):
        assert rejected(verifier, rotated.token(uuid4(), "a@example.com")) == 401
    assert endpoint.calls == 1, "unknown key IDs must not cause a request flood"
    endpoint.keys.append(rotated)
    now[0] = 11
    verifier.verify(rotated.token(uuid4(), "a@example.com"))
    assert endpoint.calls == 2


def test_fails_closed_when_keys_are_unavailable(signing_key: SigningKey) -> None:
    now = [0.0]
    endpoint = Endpoint(signing_key)
    verifier = build(endpoint, clock=lambda: now[0])
    token = signing_key.token(uuid4(), "a@example.com")
    verifier.verify(token)
    endpoint.down = True
    now[0] = 601
    assert rejected(verifier, token) == 503
    assert rejected(verifier, token) == 503
