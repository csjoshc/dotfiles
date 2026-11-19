"""terminal.py, Open in terminal's Rex adapter, against a fake rex CLI that keeps sessions and blocks in memory.
Pure: the runner is replaced, so no rex starts."""

import itertools
import json
import subprocess

import pytest
from avlib import terminal

pytestmark = pytest.mark.pure

REX = "/Applications/Rex.app/rex"


class FakeRex:
    """The rex CLI as terminal.py calls it: sessions by label, each block's window, folder, command and label,
    the block focused last, and every argv it got. A block closed outside av is dropped with `close`."""

    def __init__(self) -> None:
        self.sessions: dict[str, str] = {}  # label -> session id
        self.blocks: dict[str, dict] = {}
        self.focused = ""
        self.calls: list[list[str]] = []
        self._ids = itertools.count(1)

    def close(self, block: str) -> None:
        del self.blocks[block]

    def _place(self, session: str, cwd: str, label: str, argv: list[str]) -> dict:
        n = next(self._ids)
        window, block = f"window:{n}", f"block:{n}"
        self.blocks[block] = {"session": session, "window": window, "cwd": cwd, "label": label, "argv": argv}
        return {"window_id": window, "block_ids": [block]}

    def run(self, argv: list[str], timeout: float) -> tuple[int, str]:
        self.calls.append(argv)
        assert argv[:2] == [REX, "--autostart=false"], "rex never starts a Rex server of its own"
        verb, rest = argv[2], argv[3:]
        head, command = (rest[: rest.index("--")], rest[rest.index("--") + 1:]) if "--" in rest else (rest, [])
        flags = {flag: value for flag, value in zip(head, head[1:], strict=False) if flag in ("-s", "-c", "--window", "--label")}
        if verb == "ls":
            return 0, json.dumps({"sessions": [{"session_id": sid, "label": label} for label, sid in self.sessions.items()]})
        if verb == "new":
            label = head[0]
            self.sessions[label] = f"session:{next(self._ids)}"
            placed = self._place(label, flags["-c"], flags["--window"], command)
            return 0, json.dumps({"session_id": self.sessions[label], "initial_windows": [placed]})
        if verb == "run":
            if flags["-s"] not in self.sessions:
                return 3, f'Error: session target "{flags["-s"]}" not found'
            return 0, json.dumps(self._place(flags["-s"], flags["-c"], flags["--label"], command))
        if verb == "focus":
            if rest[0] not in self.blocks:
                return 1, f"Error: no block {rest[0]}"
            self.focused = rest[0]
            return 0, ""
        if argv[2:4] == ["block", "close"]:
            for block in rest[1:]:
                self.blocks.pop(block, None)
            return 0, ""
        if argv[2:] == ["block", "ls", "-A", "-q", "--short=false"]:
            return 0, "".join(f"{block}\n" for block in self.blocks)
        raise AssertionError(f"no rex call expected: {argv}")


@pytest.fixture()
def rex(monkeypatch):
    made = FakeRex()
    monkeypatch.setattr(terminal, "_binary", lambda: REX)
    monkeypatch.setattr(terminal, "_run", made.run)
    return made


def test_open_starts_the_command_in_a_new_tab_in_the_folder(rex, tmp_path):
    command = ["/bin/sh", "-c", "exec codex resume s-1"]

    tab = terminal.open(tmp_path, command, "Fix the parser")

    assert isinstance(tab, str)
    [(block, held)] = rex.blocks.items()
    assert held["cwd"] == str(tmp_path) and held["argv"] == command and held["label"] == "Fix the parser"
    assert held["session"] == terminal.SESSION and block in tab.split()
    # A second tab joins the same session, and the first stays.
    second = terminal.open(tmp_path / "other", ["/bin/sh", "-c", "exec codex resume s-2"], "Another task")
    assert isinstance(second, str) and second != tab
    assert len(rex.blocks) == 2 and list(rex.sessions) == [terminal.SESSION]
    assert {b["session"] for b in rex.blocks.values()} == {terminal.SESSION}


def test_focus_and_alive_act_on_that_tab_only(rex, tmp_path):
    one = terminal.open(tmp_path, ["/bin/sh", "-c", "exec codex resume s-1"], "one")
    two = terminal.open(tmp_path, ["/bin/sh", "-c", "exec codex resume s-2"], "two")
    assert isinstance(one, str) and isinstance(two, str)

    assert terminal.focus(two) is None

    assert rex.focused in two.split() and rex.focused not in one.split()
    assert terminal.alive({one, two}) == {one, two}
    # The user closed the first tab in Rex: it is not alive, and the other still is.
    rex.close(next(b for b in rex.blocks if b in one.split()))
    assert terminal.alive({one, two}) == {two}
    assert isinstance(terminal.focus(one), terminal.Refusal)
    # close ends the other tab.
    assert terminal.close(two) is None and terminal.alive({two}) == set()


def _cannot(rex, monkeypatch, how):
    if how == "missing":
        monkeypatch.setattr(terminal, "_binary", lambda: None)
        return terminal.NEEDS
    if how == "refusing":
        monkeypatch.setattr(terminal, "_run", lambda argv, timeout: (3, "Error: the server is not running\n"))
        return "rex refused: Error: the server is not running"
    if how == "gone":
        def gone(argv, timeout):
            raise FileNotFoundError(2, "No such file or directory")
        monkeypatch.setattr(terminal, "_run", gone)
        return "rex could not be started: No such file or directory"

    def slow(argv, timeout):
        raise subprocess.TimeoutExpired(argv, timeout)
    monkeypatch.setattr(terminal, "_run", slow)
    return f"rex did not answer within {terminal.TIMEOUT:g} seconds"


@pytest.mark.parametrize("how", ["missing", "refusing", "gone", "out of time"])
def test_a_rex_that_cannot_answer_is_an_answer(rex, monkeypatch, tmp_path, how):
    said = _cannot(rex, monkeypatch, how)

    answers = [
        terminal.open(tmp_path, ["/bin/sh", "-c", "true"], "t"),
        terminal.focus("window:1 block:1"),
        terminal.close("window:1 block:1"),
        terminal.alive({"window:1 block:1"}),
    ]

    assert answers == [terminal.Refusal(said)] * 4
    assert terminal.available() == (terminal.NEEDS if how == "missing" else "")


def test_a_rex_that_answers_what_cannot_be_read_is_an_answer(rex, monkeypatch, tmp_path):
    monkeypatch.setattr(terminal, "_run", lambda argv, timeout: (0, "not json"))

    tab = terminal.open(tmp_path, ["/bin/sh", "-c", "true"], "t")

    assert isinstance(tab, terminal.Refusal) and "rex answered what av cannot read" in tab.said


def test_only_a_mac_with_rex_has_a_terminal(monkeypatch, tmp_path):
    rex_binary = tmp_path / "rex"
    rex_binary.write_text("#!/bin/sh\n")
    rex_binary.chmod(0o755)
    monkeypatch.setattr(terminal, "APP_REX", rex_binary)
    monkeypatch.setattr(terminal.shutil, "which", lambda name: None)
    for platform, expected in (("darwin", str(rex_binary)), ("linux", None)):
        monkeypatch.setattr(terminal.sys, "platform", platform)
        assert terminal._binary() == expected
    monkeypatch.setattr(terminal.sys, "platform", "darwin")
    rex_binary.unlink()
    assert terminal._binary() is None and terminal.available() == terminal.NEEDS
