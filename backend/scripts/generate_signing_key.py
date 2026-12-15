"""Creates the local ES256 signing key for Supabase Auth. Development only; never commit it."""

import json
import sys
from pathlib import Path
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric import ec
from jwt.algorithms import ECAlgorithm


def create_key() -> dict[str, object]:
    jwk: dict[str, object] = json.loads(ECAlgorithm.to_jwk(ec.generate_private_key(ec.SECP256R1())))
    return {
        **jwk,
        "kid": str(uuid4()),
        "use": "sig",
        "key_ops": ["sign", "verify"],
        "alg": "ES256",
        "ext": True,
    }


if __name__ == "__main__":
    target = Path(sys.argv[1])
    if target.exists():
        print(f"Keeping the existing {target}")
    else:
        target.touch(mode=0o600)
        target.write_text(json.dumps([create_key()], indent=2))
        print(f"Created {target}")
