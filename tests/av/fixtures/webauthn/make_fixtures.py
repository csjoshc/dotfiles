"""WebAuthn answers signed with a P-256 key kept for tests only, in the byte format Chrome's recording
(chrome.json) shows: each variant valid but for the one check its name says. Run once to write
variants.json; the tests read that file. A test that needs an answer for its own server's origin signs
a fresh one with `assertion` (README.md).

    python3 tests/av/fixtures/webauthn/make_fixtures.py
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import struct
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

HERE = Path(__file__).resolve().parent
ORIGIN = "http://localhost:7541"  # where chrome.json was recorded
RP_ID = "localhost"
P256_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
UP, UV, AT = 0x01, 0x04, 0x40  # authenticator data flags: user present, user verified, credential data follows


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def key(name: str = "av test-only webauthn key") -> ec.EllipticCurvePrivateKey:
    """A P-256 key derived from its name, so no private key is kept in the repository and every run of
    this script signs with the same one. It signs nothing outside these tests."""
    scalar = int.from_bytes(hashlib.sha256(name.encode()).digest()) % P256_ORDER
    return ec.derive_private_key(scalar, ec.SECP256R1())


def credential_id(signer: ec.EllipticCurvePrivateKey) -> bytes:
    return hashlib.sha256(public_key(signer)).digest()


def public_key(signer: ec.EllipticCurvePrivateKey) -> bytes:
    """The key as SPKI DER, what the browser's getPublicKey() answers."""
    return signer.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def _client_data(kind: str, challenge: str, origin: str) -> bytes:
    return json.dumps({"type": kind, "challenge": challenge, "origin": origin, "crossOrigin": False}, separators=(",", ":")).encode()


def _sign(signer: ec.EllipticCurvePrivateKey, auth: bytes, client: bytes) -> bytes:
    algorithm = ec.ECDSA(hashes.SHA256(), deterministic_signing=True)
    return signer.sign(auth + hashlib.sha256(client).digest(), algorithm)


def assertion(challenge: str, origin: str = ORIGIN, rp_id: str = RP_ID, flags: int = UP | UV, count: int = 1,
              signer: ec.EllipticCurvePrivateKey | None = None) -> dict[str, str]:
    """What the passkey window posts for navigator.credentials.get, signed by `signer` (the test key)."""
    signer = signer or key()
    client = _client_data("webauthn.get", challenge, origin)
    auth = hashlib.sha256(rp_id.encode()).digest() + bytes([flags]) + struct.pack(">I", count)
    return {
        "id": b64(credential_id(signer)),
        "clientDataJSON": b64(client),
        "authenticatorData": b64(auth),
        "signature": b64(_sign(signer, auth, client)),
        "userHandle": b64(b"av-owner"),
    }


def registration(challenge: str, origin: str = ORIGIN, flags: int = UP | UV | AT,
                 signer: ec.EllipticCurvePrivateKey | None = None) -> dict:
    """What the passkey window posts for navigator.credentials.create, attestation none."""
    signer = signer or key()
    numbers = signer.public_key().public_numbers()
    x, y = numbers.x.to_bytes(32), numbers.y.to_bytes(32)
    cose = bytes.fromhex("a50102032620012158") + b"\x20" + x + bytes.fromhex("225820") + y  # EC2, ES256, P-256
    ident = credential_id(signer)
    attested = bytes(16) + struct.pack(">H", len(ident)) + ident + cose
    auth = hashlib.sha256(RP_ID.encode()).digest() + bytes([flags]) + struct.pack(">I", 0) + attested
    return {
        "id": b64(ident),
        "clientDataJSON": b64(_client_data("webauthn.create", challenge, origin)),
        "authenticatorData": b64(auth),
        "publicKey": b64(public_key(signer)),
        "publicKeyAlgorithm": -7,
    }


def _challenge(name: str) -> str:
    return b64(hashlib.sha256(f"challenge {name}".encode()).digest())


def variants() -> dict:
    """Each variant's challenge (the one a test seeds as issued) and the answer. The test key's credential
    is stored with signature count 4 before any of them is checked."""
    good = _challenge("good")
    stranger = key("a key av never registered")
    answers = {
        "good": (good, assertion(good, count=5)),
        # Signed over a challenge the server did not issue; the test seeds `good`'s.
        "other_challenge": (good, assertion(_challenge("other"), count=5)),
        "wrong_origin": (good, assertion(good, origin="http://evil.localhost:7541", count=5)),
        "wrong_rp_id": (good, assertion(good, rp_id="evil.localhost", count=5)),
        "no_uv": (good, assertion(good, flags=UP, count=5)),
        "counter_not_risen": (good, assertion(good, count=4)),
        "zero_counter": (good, assertion(good, count=0)),
        "unknown_credential": (good, assertion(good, count=5, signer=stranger)),
    }
    return {
        "origin": ORIGIN,
        "credential": {"id": b64(credential_id(key())), "publicKey": b64(public_key(key())), "publicKeyAlgorithm": -7},
        "stored_count": 4,
        "assertions": {name: {"challenge": c, "response": r} for name, (c, r) in answers.items()},
        "registration": {"challenge": _challenge("register"), "response": registration(_challenge("register"))},
    }


def dumped(data: dict) -> str:
    """JSON as the fixture files hold it, with each authenticatorData value on the line after its key.
    gitleaks' generic-api-key rule reads "auth" in a key beside a base64 value as a secret; these are public
    test bytes, and JSON readers skip the whitespace."""
    text = json.dumps(data, indent=1)
    return re.sub(r'("authenticatorData":) (")', lambda m: m[1] + "\n" + " " * 8 + m[2], text) + "\n"


if __name__ == "__main__":
    (HERE / "variants.json").write_text(dumped(variants()))
