"""Token auth and signed page ids. Pure."""

import pytest
from avlib import core

pytestmark = pytest.mark.pure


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
