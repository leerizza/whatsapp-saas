"""Supabase access-token verification: ES256 through JWKS only (decision D5)."""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

import httpx
import jwt

from app.core.errors import ApiError, unauthenticated

ALGORITHM = "ES256"


@dataclass(frozen=True)
class Principal:
    user_id: UUID
    email: str


class JwksUnavailable(Exception):
    pass


class JwksCache:
    """Caches signing keys. Unknown key IDs cannot trigger more than one fetch per interval."""

    def __init__(
        self,
        url: str,
        client: httpx.Client,
        ttl: float = 600,
        min_refresh_interval: float = 10,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._url = url
        self._client = client
        self._ttl = ttl
        self._min_interval = min_refresh_interval
        self._clock = clock
        self._keys: dict[str, jwt.PyJWK] = {}
        self._fetched_at: float | None = None
        self._attempted_at: float | None = None
        self._lock = threading.Lock()

    def get(self, key_id: str) -> jwt.PyJWK | None:
        with self._lock:
            now = self._clock()
            expired = self._fetched_at is None or now - self._fetched_at >= self._ttl
            if expired or key_id not in self._keys:
                recently = (
                    self._attempted_at is not None and now - self._attempted_at < self._min_interval
                )
                if not recently:
                    self._attempted_at = now
                    self._refresh(now)
                elif expired:
                    raise JwksUnavailable
            return self._keys.get(key_id)

    def _refresh(self, now: float) -> None:
        try:
            response = self._client.get(self._url)
            response.raise_for_status()
            entries = response.json()["keys"]
            keys = {
                entry["kid"]: jwt.PyJWK(entry, algorithm=ALGORITHM)
                for entry in entries
                if entry.get("kty") == "EC" and entry.get("crv") == "P-256" and "kid" in entry
            }
        except (httpx.HTTPError, ValueError, KeyError, TypeError, jwt.PyJWTError) as exc:
            raise JwksUnavailable from exc
        self._keys = keys
        self._fetched_at = now


class TokenVerifier:
    def __init__(self, jwks: JwksCache, issuer: str, audience: str) -> None:
        self._jwks = jwks
        self._issuer = issuer
        self._audience = audience

    def verify(self, token: str) -> Principal:
        try:
            header = jwt.get_unverified_header(token)
            key_id = header.get("kid")
            if header.get("alg") != ALGORITHM or not isinstance(key_id, str):
                raise unauthenticated()
            key = self._jwks.get(key_id)
            if key is None:
                raise unauthenticated()
            claims = jwt.decode(
                token,
                key,
                algorithms=[ALGORITHM],
                issuer=self._issuer,
                audience=self._audience,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
            email = claims.get("email")
            if claims.get("role") != "authenticated" or claims.get("is_anonymous") is True:
                raise unauthenticated()
            if not isinstance(email, str) or not email:
                raise unauthenticated()
            return Principal(user_id=UUID(claims["sub"]), email=email.lower())
        except JwksUnavailable as exc:
            raise ApiError(
                503, "AUTH_UNAVAILABLE", "Sign-in verification is temporarily unavailable."
            ) from exc
        except (jwt.PyJWTError, ValueError) as exc:
            raise unauthenticated() from exc
