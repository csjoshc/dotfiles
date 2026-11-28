"""Token auth and signed page ids. Pure."""

import hashlib
import hmac

import pytest
from avlib import core

pytestmark = pytest.mark.pure


def test_pi_profile_moves_ports_without_changing_other_hosts(monkeypatch, tmp_path):
    monkeypatch.delenv("AV_PORT", raising=False)
    monkeypatch.delenv("AV_STATE", raising=False)
    monkeypatch.setattr(core.Path, "home", lambda: tmp_path)
    for matching in ("pi400", "pi-400", "PI-400.local"):
        monkeypatch.setattr("socket.gethostname", lambda name=matching: name)
        assert core.ports() == (28030, 28031, 28032)
        assert core.state_dir().name == "av-remote"
    monkeypatch.setenv("AV_PORT", "7530")
    assert core.ports() == (7530, 7531, 7532)
    assert core.state_dir().name == "av"
    monkeypatch.delenv("AV_PORT")
    for non_matching in ("other", "pi400-1"):
        monkeypatch.setattr("socket.gethostname", lambda name=non_matching: name)
        assert core.ports() == (7530, 7531, 7532)


def test_token_created_0600(tmp_path):
    tok = core.token()
    assert len(tok) == 64
    path = core.state_dir() / "token"
    assert path.stat().st_mode & 0o777 == 0o600
    assert core.token() == tok  # stable


def test_bearer_check():
    assert core.check_bearer(f"Bearer {core.token()}")
    assert not core.check_bearer("Bearer wrong")
    assert not core.check_bearer(None)
    assert not core.check_bearer("token abc")


def test_link_key_created_0600(tmp_path):
    key = core.link_key()
    assert len(key) == 64
    path = core.state_dir() / "link-key"
    assert path.stat().st_mode & 0o777 == 0o600
    assert core.link_key() == key  # stable
    assert key != core.token()


@pytest.mark.parametrize("name", ["token", "link-key"])
def test_a_secret_made_by_another_process_first_is_the_one_both_use(monkeypatch, name):
    # The first sign of a fresh server comes from several request threads at once: each finds no key,
    # and all but one find it made by the time they write theirs. They answer the winner's, never an
    # error and never the empty file the winner has made and not yet written.
    path = core.state_dir() / name
    made = core.secrets.token_hex

    def raced(n):
        path.write_text("winner\n")
        return made(n)

    monkeypatch.setattr(core.secrets, "token_hex", raced)
    assert (core.token() if name == "token" else core.link_key()) == "winner"
    assert path.read_text() == "winner\n"


def test_signed_page_id_roundtrip():
    signed = core.sign("abc123")
    assert core.verify(signed) == "abc123"


def test_the_token_is_no_link_signature_and_the_link_key_no_token():
    # A page link signed before the key was its own stops verifying, and the link key is no bearer.
    under_the_token = hmac.new(core.token().encode(), b"abc123", hashlib.sha256).hexdigest()[:24]
    assert core.verify(f"abc123.{under_the_token}") is None
    assert not core.check_bearer(f"Bearer {core.link_key()}")


def test_signed_page_id_tamper_rejected():
    signed = core.sign("abc123")
    assert core.verify("xyz789" + signed[6:]) is None
    assert core.verify("abc123.forged") is None
    assert core.verify("nosignature") is None
    assert core.verify("") is None
