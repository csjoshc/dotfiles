"""Herdr typing broadcast: key parsing, tab pinning and tty restore, driven in-process with a fake client."""
import importlib
import os
import pty
import termios
from pathlib import Path

import pytest

pytestmark = pytest.mark.pure
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def relay(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "herdr"))
    return importlib.import_module("herdr_broadcast")


class FakeClient:
    def __init__(self, panes, active="w1:p1", tab="w1:t1"):
        self.env = {"HERDR_ACTIVE_PANE_ID": active, "HERDR_ACTIVE_TAB_ID": tab}
        self.panes = panes
        self.sent = []
        self.fail = {}

    def current(self):
        return next(pane for pane in self.panes if pane["pane_id"] == self.env["HERDR_ACTIVE_PANE_ID"])

    def call(self, method, **params):
        if method == "pane.list":
            return {"panes": [dict(pane) for pane in self.panes]}
        pane = params["pane_id"]
        if pane in self.fail:
            raise importlib.import_module("herdr_backend").HerdrError(method, self.fail[pane])
        self.sent.append((pane, method, params.get("text", params.get("keys"))))
        return {}


def pane(number, tab="w1:t1", terminal=None):
    return {"pane_id": f"w1:p{number}", "terminal_id": terminal or f"term{number}", "tab_id": tab}


@pytest.mark.parametrize(("data", "events"), [
    ("ab é", [("text", "ab é")]),
    ("x\r\t\x7f", [("text", "x"), ("keys", ["Enter", "Tab", "Backspace"])]),
    ("\x03\x01\n", [("keys", ["ctrl+c", "ctrl+a", "ctrl+j"])]),
    ("\x1b[A\x1b[B\x1b[C\x1b[D\x1b[Z", [("keys", ["Up", "Down", "Right", "Left", "shift+Tab"])]),
    ("\x1b[1;5C\x1b[1;2A", [("keys", ["ctrl+Right", "shift+Up"])]),
    ("\x1b[H\x1b[3~\x1bx", [("text", "\x1b[H\x1b[3~\x1bx")]),
    ("\x1b[200~a\x1bb\r\nc\x1b[201~d", [("paste", "a\x1bb\r\nc"), ("text", "d")]),
    ("a\x1d", [("text", "a"), ("exit", None)]),
    ("\x02B", [("exit", None)]),
    ("\x02\x02", [("keys", ["ctrl+b"])]),
    ("\x02c\x02\x1b[1;2Dz", [("ignored", "\x02c"), ("ignored", "\x02\x1b[1;2D"), ("text", "z")]),
])
def test_input_maps_to_herdr_text_keys_and_paste(relay, data, events):
    assert relay.parse(data) == (events, "")


@pytest.mark.parametrize("partial", ["\x1b", "\x1b[", "\x1b[1;5", "\x1b[20", "\x1b[200~half", "\x02"])
def test_incomplete_input_waits_for_more(relay, partial):
    assert relay.parse("a" + partial) == ([("text", "a")], partial)


def test_a_lone_escape_is_the_escape_key_once_no_sequence_follows(relay):
    assert relay.parse("\x1b", final=True) == ([("keys", ["Esc"])], "")
    assert relay.parse("\x1b[1;", final=True) == ([("text", "\x1b[1;")], "")


def test_broadcast_pins_the_launch_tab_and_skips_panes_that_leave_or_change(relay):
    client = FakeClient([pane(1), pane(2), pane(3), pane(4, tab="w1:t2")])
    pinned = relay.pin(client)
    assert sorted(pinned) == ["w1:p1", "w1:p2", "w1:p3"]
    client.panes[1] = pane(2, terminal="replaced")
    client.panes.append(pane(5))
    client.fail["w1:p3"] = "pane_not_found"
    relay.forward(client, pinned, [("text", "hi"), ("keys", ["Enter"]), ("paste", "p")])
    assert client.sent == [("w1:p1", "pane.send_text", "hi"), ("w1:p1", "pane.send_keys", ["Enter"]),
                           ("w1:p1", "pane.send_input", "p")]
    assert list(pinned) == ["w1:p1"]


def test_a_pane_that_rejects_one_input_stays_pinned(relay):
    client = FakeClient([pane(1), pane(2)])
    pinned = relay.pin(client)
    client.fail["w1:p2"] = "pane_send_failed"
    assert relay.forward(client, pinned, [("paste", "x" * 2000)]) == ["w1:p2"]
    assert list(pinned) == ["w1:p1", "w1:p2"]


def test_broadcast_refuses_a_tab_that_changed_before_launch(relay):
    client = FakeClient([pane(1), pane(2, tab="w1:t2")], tab="w1:t2")
    with pytest.raises(ValueError, match="changed"):
        relay.pin(client)


@pytest.fixture
def terminal():
    leader, follower = pty.openpty()
    yield leader, follower
    os.close(leader)
    os.close(follower)


def run(relay, client, terminal, data):
    leader, follower = terminal
    shown = bytearray()

    def show(output):
        # Type only after the relay's first output, once raw mode is on, as a person would.
        if not shown:
            os.write(leader, data)
        shown.extend(output)

    def attributes():
        # The kernel sets PENDIN itself when canonical mode returns; it is not a setting the relay owns.
        flags = termios.tcgetattr(follower)
        flags[3] &= ~getattr(termios, "PENDIN", 0)
        return flags

    before = attributes()
    try:
        relay.broadcast(client, follower, show)
    finally:
        assert attributes() == before
    return bytes(shown)


def test_the_relay_forwards_raw_tty_bytes_until_the_chord_and_restores_the_tty(relay, terminal):
    client = FakeClient([pane(1), pane(2), pane(3, tab="w1:t2")])
    shown = run(relay, client, terminal, b"ls\r\x03\x02B")
    assert [(target, method, value) for target, method, value in client.sent if target == "w1:p2"] == [
        ("w1:p2", "pane.send_text", "ls"), ("w1:p2", "pane.send_keys", ["Enter", "ctrl+c"])]
    assert {target for target, _, _ in client.sent} == {"w1:p1", "w1:p2"}
    assert b"2 panes" in shown and b"\x1b[?2004h" in shown and shown.endswith(b"\x1b[?2004l")


def test_the_tty_is_restored_when_herdr_fails_mid_broadcast(relay, terminal):
    client = FakeClient([pane(1)])
    client.fail["w1:p1"] = "server_gone"
    with pytest.raises(ValueError, match="server_gone"):
        run(relay, client, terminal, b"x")


def test_the_relay_ends_when_every_pinned_pane_is_gone(relay, terminal):
    client = FakeClient([pane(1)])
    client.fail["w1:p1"] = "pane_not_found"
    assert b"no panes left" in run(relay, client, terminal, b"x")
