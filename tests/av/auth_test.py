"""Token auth and signed page ids. Pure."""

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


def test_signed_page_id_roundtrip():
    signed = core.sign("abc123")
    assert core.verify(signed) == "abc123"


def test_signed_page_id_tamper_rejected():
    signed = core.sign("abc123")
    assert core.verify("xyz789" + signed[6:]) is None
    assert core.verify("abc123.forged") is None
    assert core.verify("nosignature") is None
    assert core.verify("") is None
