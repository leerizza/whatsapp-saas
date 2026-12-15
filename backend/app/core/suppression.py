"""Keyed hashes of suppressed identifiers (ERD `suppressions`).

The hash lets an opt-out outlive the contact without keeping the number in clear. The key
is server configuration, so a database copy alone cannot test guesses against it.
"""

import hashlib
import hmac
from typing import Literal

IdentifierKind = Literal["PHONE", "PROVIDER_USER_ID"]


def identifier_hash(key: bytes, kind: IdentifierKind, value: str) -> str:
    return hmac.new(key, f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()
