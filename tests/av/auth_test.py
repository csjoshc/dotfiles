"""Token auth and signed page ids. Pure."""


import hashlib
import hmac
import importlib
import os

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



@pytest.mark.parametrize("held", ["", "\n", "abc123\n", "g" * 64 + "\n"])
def test_a_token_file_that_holds_no_token_is_made_again(held):
    """A crash between creating the file and writing it once left it empty for good, and the empty
    key passed `Bearer ` and signed every page id with a key anyone can compute."""
    path = core.state_dir() / "token"
    path.write_text(held)
    assert not core.check_bearer("Bearer ")
    assert not core.check_bearer("Bearer " + held.strip())
    tok = core.token()
    assert len(tok) == 64 and path.read_text() == tok + "\n"
    assert path.stat().st_mode & 0o777 == 0o600
    assert core.check_bearer(f"Bearer {tok}")
    empty = hmac.new(b"", b"abc123", hashlib.sha256).hexdigest()[:24]
    assert core.verify(f"abc123.{empty}") is None



def test_two_first_callers_agree_on_one_token(monkeypatch):
    """The second to make the first token finds the name taken and reads the first one's."""
    path = core.state_dir() / "token"
    real = os.link

    def raced(src, dst):
        if not path.exists():
            path.write_text("f" * 64 + "\n")  # the other caller's, made meanwhile
        real(src, dst)

    monkeypatch.setattr(os, "link", raced)
    assert core.token() == "f" * 64
    assert [p.name for p in core.state_dir().iterdir()] == ["token"]



def test_an_empty_key_never_signs_or_admits(monkeypatch):
    monkeypatch.setattr(core, "token", lambda: "")
    monkeypatch.setattr(core, "link_key", lambda: "")
    with pytest.raises(RuntimeError):
        core.sign("abc123")
    assert not core.check_bearer("Bearer ")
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
        path.write_text("e" * 64 + "\n")
        return made(n)

    monkeypatch.setattr(core.secrets, "token_hex", raced)
    assert (core.token() if name == "token" else core.link_key()) == "e" * 64
    assert path.read_text() == "e" * 64 + "\n"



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


def test_revoke_survives_restart():
    signed = core.sign("abc123")
    assert core.verify(signed) == "abc123"
    assert core.revoke(f"http://127.0.0.1:{core.page_port()}/p/{signed}/") == "abc123"
    path = core.revoked_path()
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.read_text() == "abc123\n"
    # A fresh process over the same state dir holds nothing of this one's memory: a reload is that.
    importlib.reload(core)
    assert core.verify(signed) is None
    # Only that page: another signed id still verifies.
    assert core.verify(core.sign("def456")) == "def456"


def test_a_revoke_that_cannot_be_written_leaves_the_old_denylist(monkeypatch):
    core.revoke("abc123")

    def torn(*_args, **_kwargs):
        raise OSError("no space left")

    monkeypatch.setattr(core.atomic.os, "replace", torn)
    with pytest.raises(OSError):
        core.revoke("def456")
    # The failed replace left the old list whole: the first revoke still refuses, the second never landed.
    assert core.verify(core.sign("abc123")) is None
    assert not core.revoked("def456")
    assert not [p for p in core.state_dir().iterdir() if p.name.endswith(".av-tmp")]

