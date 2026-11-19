"""av/avlib/passkey.py: two first registrations racing on an empty store. Pure.

Each read the store empty, so neither is asked for an assertion from a registered passkey; only the one
that saves first may be stored. No threads: the first passkey is registered from inside the second
registration, right after its read of the store, which is the order the race gives. The registrations are
signed here with keys derived from their names (fixtures/webauthn/README.md), over challenges the server
issued."""

import json
import sys
from pathlib import Path

import pytest
from avlib import passkey

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures" / "webauthn"))
import make_fixtures  # noqa: E402

pytestmark = pytest.mark.pure

ORIGIN = make_fixtures.ORIGIN


def registration(name: str) -> dict:
    """What the passkey window posts for a new passkey, the key `name` derives, over a challenge issued now."""
    ticket = passkey.challenge("register")["publicKey"]["challenge"]
    return make_fixtures.registration(ticket, signer=make_fixtures.key(name))


def test_a_racing_first_registration_stores_nothing(monkeypatch):
    first, second = registration("the first passkey"), registration("the second passkey")
    assert not passkey.registered()
    read, racing = passkey._credentials, [first]

    def read_then_lose_the_race() -> dict[str, dict]:
        """The store as it is; after the first read of it, the first passkey is registered."""
        held = read()
        if racing:
            assert passkey.register(racing.pop(), ORIGIN) == ""
        return held

    monkeypatch.setattr(passkey, "_credentials", read_then_lose_the_race)
    refused = passkey.register(second, ORIGIN)

    assert not racing, "the second registration never read the store"
    assert "another passkey was registered first" in refused
    assert list(json.loads(passkey.store_path().read_text())["credentials"]) == [first["id"]]
