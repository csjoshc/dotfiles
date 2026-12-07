"""The owner's passkey, the one thing a merge from the board waits on: the only place a passkey is read.

A merge runs gh's merge call only for a WebAuthn assertion with user verification, made by a passkey
registered here, over a challenge this server issued for that merge: bound to the pull's repo, number and
head as the panel read them (act.merge). The ceremony runs in a small top-level window on
`http://localhost:<shell port>` (pages.passkey_page), RP ID `localhost`, because Chrome refuses RP ID
`localhost` from a page on `<id>.localhost` and a framed page has no right to ask for a passkey.
The window carries a challenge and posts the browser's answer here (`deliver`); the post that waits on it
(act.merge, or a registration) checks it.

Threat model: an agent that posts to av's routes, with any headers, cannot produce an assertion; that
needs the owner's touch or face. Accepted, not defended: a local program running as the owner can write
the store and enrol a key of its own, as it could edit av's code; the store's 0600 mode keeps out other
users only. The first passkey registers while there is no store (one that cannot be read refuses every
check and is kept as it is); any later one only with an
assertion from a registered passkey in the same ceremony.

The store, `passkeys.json` in av's state directory: each credential by id, its public key as SPKI DER,
its COSE algorithm (ES256, or RS256 for Windows Hello), its last signature count, and when it was added.
`cryptography` checks the signatures. It is av's one runtime dependency, installed in av's own venv
(av/runtime.py); without it `available` says why and no merge runs.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from avlib import atomic, core

RP_ID = "localhost"
TTL = 120.0  # seconds a challenge stays good
ES256, RS256 = -7, -257  # the COSE algorithms a passkey here may sign with
UP, UV = 0x01, 0x04  # authenticator data flags: user present, user verified
RUNTIME = "Merge needs av's runtime: run dt up av-runtime."
UNREADABLE = "passkeys.json in av's state directory cannot be read: fix or remove it"


def available() -> str:
    """"" when this process can check a passkey, else why not: `cryptography` is not importable, or the
    store is there and cannot be read."""
    if reason := _runtime():
        return reason
    try:
        _credentials()
    except _Unreadable:
        return UNREADABLE
    return ""


def _runtime() -> str:
    """"" when `cryptography` is importable, else RUNTIME. A check asks this alone: it reads the store
    under the lock itself."""
    try:
        _crypto()
    except ImportError:
        return RUNTIME
    return ""


def _crypto() -> Any:
    """The parts of `cryptography` a check uses. Imported here, not at the top: a server without the
    package still serves every page, and only a merge says why it cannot run."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

    return InvalidSignature, hashes, serialization, ec, padding, rsa


def origin() -> str:
    """The passkey window's origin: the shell port under the host the RP ID names."""
    return f"http://{RP_ID}:{core.page_port()}"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: Any) -> bytes:
    """The bytes of a base64url field the browser sent. Raises ValueError for anything else."""
    if not isinstance(text, str):
        raise ValueError("not text")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


# --- challenges --------------------------------------------------------------------------------------


@dataclass
class _Issued:
    purpose: str  # merge, register, or enrol (the assertion a later registration carries)
    binding: tuple | None
    expires: float
    used: bool = False
    answer: dict | None = None  # what the passkey window posted, once it did
    options: dict = field(default_factory=dict)


_ISSUED: dict[str, _Issued] = {}  # by the challenge, base64url
_LOCK = threading.Condition()


def _issue(raw: bytes, purpose: str, binding: tuple | None, ttl: float | None = None, options: dict | None = None) -> str:
    """Keep `raw` as a challenge this server issued for `purpose` and `binding`, and answer its base64url
    name. challenge() is its caller; a test seeds a recorded answer's challenge here."""
    ticket = _b64(raw)
    now = time.monotonic()
    with _LOCK:
        for name in [name for name, held in _ISSUED.items() if held.expires + TTL < now]:
            del _ISSUED[name]  # long past: nothing can use it, and a used one no longer needs telling apart
        _ISSUED[ticket] = _Issued(purpose, binding, now + (TTL if ttl is None else ttl), options=options or {})
    return ticket


def challenge(purpose: str, binding: tuple | None = None) -> dict:
    """Options for the browser, around 32 random bytes kept as a single-use challenge for `purpose` and
    `binding`, good for TTL seconds. A merge's binding is (repo, number, head) as pulls.one read them.
    A registration's options carry, while a passkey is stored, the enrolment challenge an assertion from it
    answers in the same ceremony."""
    try:
        held = sorted(_credentials())
    except _Unreadable:
        held = []  # nothing it answers is checked: register and _assert refuse such a store
    if purpose != "register":
        options = {"challenge": "", "rpId": RP_ID, "timeout": int(TTL * 1000), "userVerification": "required",
                   "allowCredentials": [{"type": "public-key", "id": ident} for ident in held]}
        options["challenge"] = _issue(secrets.token_bytes(32), purpose, binding, options=options)
        return options
    created = {
        "challenge": "",
        "rp": {"id": RP_ID, "name": "av"},
        "user": {"id": _b64(b"av-owner"), "name": "av", "displayName": "av's owner"},
        "pubKeyCredParams": [{"type": "public-key", "alg": ES256}, {"type": "public-key", "alg": RS256}],
        "authenticatorSelection": {"userVerification": "required", "residentKey": "preferred"},
        "attestation": "none",
        "timeout": int(TTL * 1000),
        "excludeCredentials": [{"type": "public-key", "id": ident} for ident in held],
    }
    options = {"publicKey": created, "enrol": None}
    created["challenge"] = _issue(secrets.token_bytes(32), "register", binding, options=options)
    if held:
        options["enrol"] = challenge("enrol", (created["challenge"],))
    return options


def bound(ticket: Any) -> tuple[str, tuple | None] | None:
    """(purpose, binding) of a challenge this server issued and has not seen used, or None."""
    with _LOCK:
        held = _ISSUED.get(ticket) if isinstance(ticket, str) else None
        return (held.purpose, held.binding) if held and not held.used else None


def options_of(ticket: Any) -> dict | None:
    """The options a challenge was issued with, while it is good and unanswered: what its window shows."""
    with _LOCK:
        held = _ISSUED.get(ticket) if isinstance(ticket, str) else None
        if not held or held.used or held.answer is not None or held.expires <= time.monotonic():
            return None
        return held.options


def deliver(ticket: Any, answer: Any) -> str:
    """Keep what the passkey window posted for a challenge, for the post that waits on it: "" or why
    not. A challenge takes one answer, and only while it is good. Nothing is checked here: the waiting
    post checks it, against what it read again."""
    if not isinstance(answer, dict):
        return "the window's answer is not an object"
    with _LOCK:
        held = _ISSUED.get(ticket) if isinstance(ticket, str) else None
        if not held or held.used or held.expires <= time.monotonic():
            return "the passkey's challenge is not one this server is waiting on: start again from the board"
        if held.answer is not None:
            return "the passkey's challenge was already answered"
        held.answer = answer
        _LOCK.notify_all()
    return ""


def awaited(ticket: Any) -> dict | None:
    """Wait for the passkey window's answer to a challenge, until it comes or the challenge expires: the
    answer, or None. The challenge stays for the check, which spends it."""
    with _LOCK:
        held = _ISSUED.get(ticket) if isinstance(ticket, str) else None
        while held and held.answer is None and not held.used and (left := held.expires - time.monotonic()) > 0:
            _LOCK.wait(left)
        return held.answer if held and not held.used else None


def _spend(ticket: str, purpose: str, binding: tuple | None) -> str:
    """Spend the challenge an answer names: "" when this server issued it for `purpose` and `binding`, and
    it is unexpired and unused, else why not. Any attempt spends it."""
    with _LOCK:
        held = _ISSUED.get(ticket)
        if held is None:
            return "the passkey answered a challenge this server did not issue"
        if held.used:
            return "the passkey's challenge was already used once"
        held.used = True
        if held.expires <= time.monotonic():
            return f"the passkey's challenge expired: it is good for {TTL:g} seconds"
        if held.purpose != purpose:
            return f"the passkey answered a challenge issued for a {held.purpose}, not a {purpose}"
        if held.binding != binding:
            return f"the passkey's challenge was issued for another {purpose}"
    return ""


# --- the store ---------------------------------------------------------------------------------------


def store_path() -> Path:
    return core.state_dir() / "passkeys.json"


class _Unreadable(Exception):
    """The store is there and cannot be read. Never taken for an empty one: that would let a first
    passkey in with no assertion and overwrite the owner's."""


def _credentials() -> dict[str, dict]:
    """The stored credentials; {} only when there is no store. Raises _Unreadable for any other failure."""
    try:
        held = json.loads(store_path().read_text())["credentials"]
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as e:
        raise _Unreadable from e
    if not isinstance(held, dict) or not all(isinstance(one, dict) for one in held.values()):
        raise _Unreadable
    return held


def _save(credentials: dict[str, dict]) -> None:
    """Write the store whole, readable by the owner alone, and in place only once written."""
    atomic.write(store_path(), json.dumps({"credentials": credentials}, indent=1), 0o600)


def registered() -> bool:
    """Whether a passkey is stored. A store that cannot be read counts as holding one: no window offers
    a first registration over it."""
    try:
        return bool(_credentials())
    except _Unreadable:
        return True


def listed() -> list[dict] | None:
    """The stored passkeys as rows a person reads: id, algorithm, signature count, when added. None when
    the store is there and cannot be read (UNREADABLE says why); [] when none is registered."""
    with _LOCK:
        try:
            credentials = _credentials()
        except _Unreadable:
            return None
        return [{"id": ident, "algorithm": held.get("algorithm"), "signCount": held.get("signCount", 0),
                 "added": held.get("added", "")} for ident, held in credentials.items()]


def remove(ident: str | None = None) -> str:
    """Forget the stored passkey `ident`, or every one when it is None: "" or why nothing was removed.
    The store is left in place, empty: Start is blocked again until a first passkey is registered."""
    with _LOCK:
        try:
            credentials = _credentials()
        except _Unreadable:
            return UNREADABLE
        if not credentials:
            return "no passkey is registered"
        if ident is None:
            credentials.clear()
        elif ident not in credentials:
            return f"no passkey {ident} is registered"
        else:
            del credentials[ident]
        _save(credentials)
    return ""


# --- the checks --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Expectation:
    """What client data an answer must match: its kind, the challenge's purpose and binding, the origin
    expected, and the challenge waited on when the waiting post names one."""
    kind: str
    purpose: str
    binding: tuple | None
    expected: str
    waited: str | None = None


def _client(response: dict, expectation: Expectation) -> str:
    """Check the client data of a browser's answer against `expectation`: the challenge first (spent,
    whatever follows), and that it is the one the post that got the answer waited on, when the expectation
    names one; then its type and origin. "" or why not."""
    try:
        client = json.loads(_unb64(response["clientDataJSON"]))
        ticket = client["challenge"]
        if not isinstance(ticket, str):
            raise ValueError("no challenge")
    except (KeyError, TypeError, ValueError):
        return "the passkey's answer holds no client data a browser writes"
    if why := _spend(ticket, expectation.purpose, expectation.binding):
        return why
    if expectation.waited is not None and ticket != expectation.waited:
        return "the passkey answered another challenge than the one this post waits on"
    if client.get("type") != expectation.kind:
        return f"the passkey's answer is a {client.get('type')!r}, not a {expectation.kind!r}"
    if client.get("origin") != expectation.expected or client.get("crossOrigin") is True:
        return f"the passkey's answer came from another origin, {client.get('origin')!r}, not {expectation.expected}"
    return ""


def _flags(auth: bytes) -> str:
    """Check the RP ID hash and the UP and UV flags of authenticator data: "" or why not."""
    if len(auth) < 37:
        return "the passkey's authenticator data is too short"
    if auth[:32] != hashlib.sha256(RP_ID.encode()).digest():
        return f"the passkey was made for another RP ID than {RP_ID}"
    if not auth[32] & UP:
        return "the passkey did not see the user present"
    if not auth[32] & UV:
        return "the passkey did not verify the user (no touch, face or PIN)"
    return ""


def _signed(credential: dict, auth: bytes, client: bytes, signature: bytes) -> bool:
    """Whether `signature` is the credential's over authenticatorData || SHA-256(clientDataJSON)."""
    invalid, hashes, serialization, ec, padding, rsa = _crypto()
    key = serialization.load_der_public_key(_unb64(credential["publicKey"]))
    signed = auth + hashlib.sha256(client).digest()
    try:
        if credential["algorithm"] == ES256 and isinstance(key, ec.EllipticCurvePublicKey):
            key.verify(signature, signed, ec.ECDSA(hashes.SHA256()))
        elif credential["algorithm"] == RS256 and isinstance(key, rsa.RSAPublicKey):
            key.verify(signature, signed, padding.PKCS1v15(), hashes.SHA256())
        else:
            return False
    except invalid:
        return False
    return True


def _assert(assertion: Any, expected: str, purpose: str, binding: tuple | None, waited: str | None = None) -> str:
    """The checks of an assertion, in order, and the signature count kept once all hold: "" or why not.
    Raises _Unreadable, having kept nothing, for a store that cannot be read."""
    if reason := _runtime():
        return reason
    if not isinstance(assertion, dict):
        return "no passkey answered"
    if reason := _client(assertion, Expectation("webauthn.get", purpose, binding, expected, waited)):
        return reason
    try:
        auth, client = _unb64(assertion["authenticatorData"]), _unb64(assertion["clientDataJSON"])
        signature, ident = _unb64(assertion["signature"]), assertion["id"]
    except (KeyError, ValueError):
        return "the passkey's answer is not an assertion"
    if reason := _flags(auth):
        return reason
    with _LOCK:
        credentials = _credentials()
        credential = credentials.get(ident) if isinstance(ident, str) else None
        if credential is None:
            return "the passkey is not one av has registered"
        try:
            if not _signed(credential, auth, client, signature):
                return "the passkey's signature does not verify"
        except (KeyError, ValueError, TypeError):
            return "the registered passkey's key cannot be read"
        count, kept = int.from_bytes(auth[33:37]), credential.get("signCount", 0)
        # Synced passkeys (iCloud Keychain, Google Password Manager) report 0 every time: then the
        # single-use challenge is the replay guard.
        if not (count > kept or count == kept == 0):
            return f"the passkey's signature count did not rise ({count}, last {kept}): it may be a copy"
        credential["signCount"] = count
        _save(credentials)
    return ""


def verify(assertion: Any, expected: str, binding: tuple, waited: str | None = None) -> str:
    """"" when `assertion` is the owner's for the merge `binding` names, as seen from the page at
    `expected`, else the reason. In order: the challenge is one this server issued for that binding,
    unexpired and unused (any attempt spends it), and is `waited` when the caller names the one it waited
    on; the client data is a `webauthn.get` from that origin;
    the RP ID hash is SHA-256 of localhost; UP and UV are set; the credential is registered; the signature
    verifies with its key; the signature count rose, or both are 0."""
    try:
        return _assert(assertion, expected, "merge", binding, waited)
    except _Unreadable:
        return UNREADABLE


@dataclass(frozen=True)
class Created:
    """What a registration answer holds, checked: the credential id, its SPKI DER key and algorithm, its
    signature count, and the challenge it answered."""
    ident: str
    key: bytes
    algorithm: int
    count: int
    ticket: str


def _created(response: dict) -> Created | str:
    """What a registration answer holds, checked, or why it is not one av stores. The RP ID hash, UP and UV
    are checked, the credential id is the one the authenticator data carries, and the key is of its algorithm."""
    try:
        auth, ident, algorithm = _unb64(response["authenticatorData"]), response["id"], response["publicKeyAlgorithm"]
        key, ticket = _unb64(response["publicKey"]), json.loads(_unb64(response["clientDataJSON"]))["challenge"]
    except (KeyError, ValueError, TypeError):
        return "the passkey's answer is not a registration"
    if reason := _flags(auth):
        return reason
    _, _, serialization, ec, _, rsa = _crypto()
    try:
        loaded = serialization.load_der_public_key(key)
    except ValueError:
        return "the passkey's public key cannot be read"
    # The attested credential data after the 37 bytes of RP ID hash, flags and count: a 16-byte AAGUID,
    # the id's length in two bytes, then the id. What follows it is the key in CBOR, which is not read.
    if not isinstance(ident, str) or len(auth) < 55 or auth[55 : 55 + int.from_bytes(auth[53:55])] != _unb64(ident):
        return "the passkey's credential id is not the one its authenticator data holds"
    wanted = {ES256: ec.EllipticCurvePublicKey, RS256: rsa.RSAPublicKey}.get(algorithm)
    if wanted is None or not isinstance(loaded, wanted):
        return f"the passkey signs with algorithm {algorithm!r}, not ES256 or RS256"
    return Created(ident, key, algorithm, int.from_bytes(auth[33:37]), ticket)


def register(response: Any, expected: str, assertion: Any = None, waited: str | None = None) -> str:
    """Add the passkey a browser's `navigator.credentials.create` made, from what it answered: its
    public key (getPublicKey(), SPKI DER), its algorithm and its authenticator data, so no CBOR is read;
    attestation none. "" or why nothing was stored. The client data must be a `webauthn.create` over a
    registration challenge this server issued, from `expected`; then `_created`'s checks.
    While a passkey is stored, `assertion` must be one from it over this ceremony's enrolment challenge.
    That is decided and the passkey saved in one hold of the lock, so two registrations racing on an empty
    store are not both stored with no assertion."""
    if reason := _runtime():
        return reason
    if not isinstance(response, dict):
        return "no passkey answered"
    if reason := _client(response, Expectation("webauthn.create", "register", None, expected, waited)):
        return reason
    created = _created(response)
    if isinstance(created, str):
        return created
    with _LOCK:
        try:
            return _store(created, expected, assertion)
        except _Unreadable:
            return UNREADABLE


def _store(created: Created, expected: str, assertion: Any) -> str:
    """register's decision and its save, under the lock: "" or why nothing was stored. Raises _Unreadable,
    having saved nothing, for a store that cannot be read."""
    first = not _credentials()
    if not first:
        if assertion is None:
            return "another passkey needs an assertion from a registered passkey in the same ceremony"
        if reason := _assert(assertion, expected, "enrol", (created.ticket,)):
            return f"the registered passkey's assertion was refused: {reason}"
    # Read again: _assert kept a signature count. The lock orders this process only, so a store that
    # was empty at the decision and holds a passkey now had another writer: this one is not the first.
    credentials = _credentials()
    if first and credentials:
        return "another passkey was registered first; register this one with a registered passkey"
    if created.ident in credentials:
        return "that passkey is registered already"
    added = datetime.now(UTC).isoformat(timespec="seconds")
    credentials[created.ident] = {"publicKey": _b64(created.key), "algorithm": created.algorithm,
                                  "signCount": created.count, "added": added}
    _save(credentials)
    return ""
