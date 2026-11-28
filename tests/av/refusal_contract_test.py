"""The one refusal contract: what a listener answers a request refused on purpose, and what it
answers a bug that poses as one. Pure."""

import json

import pytest
from opened import open_page
from server_support import call, page, window

pytestmark = pytest.mark.pure

# Every listener answers a `Refused` the same way: a 4xx JSON object of `done` and `said`, where
# `said` is the sentence the refusal was raised with.
def refused(answer, said: str | None = None):
    status, content_type, body = answer
    assert status == 400, answer
    assert content_type == "application/json"
    got = json.loads(body)
    assert got["done"] is False
    assert " " in got["said"].strip(), got
    if said is not None:
        assert said in got["said"], got
    return got


def test_a_request_the_shell_refuses_is_the_one_shape(servers, tmp_path):
    doc = tmp_path / "doc.md"
    doc.write_text("# Doc\n")
    signed = open_page(doc)
    # An unknown kind, and a text over the kinds cap, are both refused before anything is written.
    refused(page("POST", f"/p/{signed}/request", {"kind": "nonsense", "text": "x"}), "kind must be")
    too_long = {"requests": [{"kind": "chat", "text": "x" * 11_000}]}
    refused(page("POST", f"/p/{signed}/request", too_long))


def test_a_request_the_api_refuses_is_the_one_shape(servers, tmp_path):
    doc = tmp_path / "doc.md"
    doc.write_text("# Doc\n")
    status, body = call(servers, "/api/request", {"path": str(doc), "kind": "nonsense", "text": "x"})
    refused((status, "application/json", body), "kind must be")
    status, body = call(servers, "/api/send", {"text": "x"})
    refused((status, "application/json", body))


def test_a_save_the_server_refuses_is_the_one_shape(servers, tmp_path, monkeypatch):
    doc = tmp_path / "doc.md"
    doc.write_text("# Doc\none\n")
    signed = open_page(doc)
    # A refused save still publishes the file its page is sent; the render stays in-process here.
    monkeypatch.setattr("avlib.render.render_markdown", lambda path: "<p>x</p>")
    # A block the file no longer holds, and a file that is gone: a refusal in the same shape, which a
    # `changed` flag tells from one the file's own change caused.
    got = refused(
        page("POST", f"/p/{signed}/save", {"lines": "2", "was": "zzz", "text": "uno", "rev": "0" * 64}),
        "changed",
    )
    assert got["changed"] is True
    doc.unlink()
    got = refused(
        page("POST", f"/p/{signed}/save", {"lines": "2", "was": "one", "text": "uno", "rev": "0" * 64}),
        "gone",
    )
    assert got["changed"] is False


def test_a_malformed_body_is_a_refusal_not_a_bug(servers, tmp_path):
    doc = tmp_path / "doc.md"
    doc.write_text("# Doc\n")
    signed = open_page(doc)
    refused(page("POST", f"/p/{signed}/request", [1]))
    status, body = call(servers, "/api/request", "a string")
    refused((status, "application/json", body))


def test_an_answer_the_passkey_window_refuses_is_the_one_shape(servers):
    # A challenge this server never issued, and a body that is no object: the window's page reads `said`.
    refused(window("POST", "nothing-issued", {"id": "x"}), "start again from the board")
    refused(window("POST", "nothing-issued", [1]), "object")


def test_an_internal_value_error_is_500_not_a_refusal(servers, tmp_path, monkeypatch, capsys):
    doc = tmp_path / "doc.md"
    doc.write_text("# Doc\n")
    signed = open_page(doc)
    monkeypatch.setattr("avlib.deliver.submit_requests", lambda *a, **k: (_ for _ in ()).throw(ValueError("a bug")))
    status, _, body = page("POST", f"/p/{signed}/request", {"kind": "chat", "text": "x"})
    assert (status, body) == (500, b"internal error")
    assert "ValueError" in capsys.readouterr().out
