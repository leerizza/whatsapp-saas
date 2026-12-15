"""Shared fixtures: locally generated ES256 keys and tokens. No network, no real credentials."""

import json
import time
from collections.abc import Callable
from typing import Any
from uuid import UUID

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

ISSUER = "http://127.0.0.1:54321/auth/v1"
AUDIENCE = "authenticated"

type TokenFactory = Callable[..., str]


class SigningKey:
    def __init__(self, key_id: str) -> None:
        self.key_id = key_id
        self.private = ec.generate_private_key(ec.SECP256R1())

    def jwk(self) -> dict[str, Any]:
        entry: dict[str, Any] = json.loads(
            jwt.algorithms.ECAlgorithm.to_jwk(self.private.public_key())
        )
        return {**entry, "kid": self.key_id, "alg": "ES256", "use": "sig"}

    def token(self, user_id: UUID | str, email: str | None, **overrides: Any) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "sub": str(user_id),
            "email": email,
            "role": "authenticated",
            "iss": ISSUER,
            "aud": AUDIENCE,
            "iat": now,
            "exp": now + 600,
            **overrides,
        }
        claims = {name: value for name, value in claims.items() if value is not None}
        return jwt.encode(claims, self.private, "ES256", headers={"kid": self.key_id})


@pytest.fixture(scope="session")
def signing_key() -> SigningKey:
    return SigningKey("test-key")
