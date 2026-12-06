"""av/av_attach.py's rule for a link nobody vouched for. Any web page can open an av-attach link, so its command
runs at once only when the link is known: its folder is a worktree under a .worktrees directory on this
machine, or its host is one dt remote set up. Any other link shows its command and its folder or host and
runs only on a `y`, typed in the terminal it was pasted in or in the window that opened for it. The window's
part is run by a real sh; the rest starts no process. The machine and its doubles are attach_cli_test.py's."""

import dataclasses
import io
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from attach_cli_test import LINE, assert_local_resume, dt_remote, elsewhere, helper, logged, make_desk, worktree
from attach_support import IDENTITY, SESSION, SESSION_LINK, session_link
from avlib import attach


@pytest.fixture()
def desk(tmp_path, monkeypatch):
    return make_desk(tmp_path, monkeypatch)


class Interrupted(io.StringIO):
    """A stdin whose reader presses Ctrl-C."""

    def readline(self, *args):
        raise KeyboardInterrupt


def stub(path: Path, body: str) -> None:
    """An executable at `path` that runs `body` under sh."""
    path.parent.mkdir(exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


@pytest.mark.pure
def test_a_known_link_runs_at_once(desk, tmp_path, capsys):
    # stdin is not to be read here (make_desk): a known link that asked would fail on it.
    folder = worktree(tmp_path)
    desk.terminal = True
    assert helper.main([session_link(IDENTITY, folder, "codex", SESSION)]) == 0
    (command,) = desk.replaced
    assert_local_resume(command, folder)
    # A link to a worktree is judged by where it points, and the command names the folder that was judged.
    current = tmp_path / "current"
    current.symlink_to(folder)
    assert helper.main([session_link(IDENTITY, current, "codex", SESSION)]) == 0
    assert desk.replaced == [command, command]

    # From another machine, a host dt remote set up: ssh checks its keys under the alias.
    elsewhere(desk)
    dt_remote(desk.home, "pi-av", IDENTITY.host)
    assert helper.main([SESSION_LINK]) == 0
    assert desk.replaced[-1] == ["ssh", "-t", "pi-av", LINE]

    # A window for either runs the command itself.
    desk.terminal = False
    assert helper.main(["--window", SESSION_LINK]) == 0
    assert desk.runner.calls == [[desk.emulator, "-e", "ssh", "-t", "pi-av", LINE]]
    assert capsys.readouterr().out == ""
    assert {how for _, how, *_ in logged(desk)} == {"here", "linux"}


@pytest.mark.pure
def test_an_unknown_link_asks_first(desk, tmp_path, monkeypatch, capsys):
    plain = tmp_path / "a repo"  # a checkout, and no task's worktree
    (plain / ".git").mkdir(parents=True)
    link = session_link(IDENTITY, plain, "codex", SESSION)
    desk.terminal = True
    for typed in ("n\n", "\n", "yes\n", "Y\n", " y es\n", ""):
        desk.answer(typed)
        assert helper.main([link]) == 1, typed
    monkeypatch.setattr(sys, "stdin", Interrupted())  # Ctrl-C at the question
    assert helper.main([link]) == 1
    assert desk.replaced == [] and desk.runner.calls == []
    shown = capsys.readouterr().out
    # The folder and the exact command, each time it asked.
    assert shown.count(f"  folder   {plain}\n") == 7
    assert shown.count(f"codex resume {SESSION}") == 7
    assert logged(desk) == [["local", "declined", "codex", "0199aaaa"]] * 7

    desk.answer("y\n")
    assert helper.main([link]) == 0
    assert_local_resume(desk.replaced[0], plain)
    assert logged(desk)[-1] == ["local", "here", "codex", "0199aaaa"]

    # Every other folder that is no worktree under a .worktrees: none runs unasked.
    folder = worktree(tmp_path)
    (folder.parent / "no-git").mkdir()
    (folder.parent / "a-file").write_text("")
    (folder.parent / "points-out").symlink_to(plain)
    (folder.parent / ".git").mkdir()  # the .worktrees folder itself is under none
    others = ("no-git", "a-file", "points-out", "missing", "task-1/../no-git", ".")
    for name in others:
        desk.answer("n\n")
        # A file and a missing folder cannot be inspected, so they are refused, not asked about.
        expected = 2 if name in ("a-file", "missing") else 1
        assert helper.main([session_link(IDENTITY, f"{folder.parent}/{name}", "codex", SESSION)]) == expected, name
    assert len(desk.replaced) == 1 and len(logged(desk)) == 8 + len(others)

    # A name cannot change how the question reads: a character a terminal does not draw is shown as its escape.
    uneven = tmp_path / "\u202egpj.elif"
    uneven.mkdir()
    desk.answer("n\n")
    capsys.readouterr()
    assert helper.main([session_link(IDENTITY, str(uneven), "codex", SESSION)]) == 1
    shown = capsys.readouterr().out
    assert "\u202e" not in shown and f"  folder   {uneven}".replace("\u202e", "\\u202e") in shown

    # From another machine, a tailnet host dt remote did not set up (its alias is another host's).
    elsewhere(desk)
    dt_remote(desk.home, "pi-av", "pi400.tail1.ts.net")
    desk.answer("no\n")
    assert helper.main([SESSION_LINK]) == 1
    shown = capsys.readouterr().out
    assert "  host     mac.tail1.ts.net\n" in shown
    assert f'  command  ssh -t josh@mac.tail1.ts.net "{LINE}"\n' in shown
    assert logged(desk)[-1] == ["remote mac.tail1.ts.net", "declined", "codex", "0199aaaa"]
    assert len(desk.replaced) == 1
    desk.answer("y\n")
    assert helper.main([SESSION_LINK]) == 0
    assert desk.replaced[-1] == ["ssh", "-t", "josh@mac.tail1.ts.net", LINE]



def test_a_window_for_an_unknown_link_asks_inside_it(desk, tmp_path, monkeypatch):
    """What the launcher is given for a link that is not known, run by a real sh as the window would, with
    a stub codex and a stub ssh on PATH that write down how they were run."""
    folder = tmp_path / "it; touch hit # && touch hit (x) | touch hit"
    folder.mkdir()
    out = tmp_path / "out"
    stub(tmp_path / "stubs" / "codex", '{ pwd; printf "%s\\n" "$@"; } >"$OUT"')
    stub(tmp_path / "stubs" / "ssh", 'printf "%s\\n" "$#" "$@" >"$OUT"')
    env = {"PATH": f"{tmp_path / 'stubs'}:/bin:/usr/bin", "OUT": str(out), "HOME": str(tmp_path / "another home")}

    def window(typed: str) -> str:
        """Run what the last window was opened on, with `typed` as what the person types: what it showed."""
        # boundary reason: a real sh runs what a window is handed, as the window would
        done = subprocess.run(desk.runner.calls[-1][2:], input=typed, env=env, cwd=tmp_path, capture_output=True,
                              text=True, timeout=30)
        assert done.stderr == "", done.stderr
        return done.stdout

    assert helper.main(["--window", session_link(IDENTITY, folder, "codex", SESSION)]) == 0
    # The helper itself ran nothing: one window, on a script that is the same whatever the link.
    assert desk.replaced == [] and len(desk.runner.calls) == 1
    assert desk.runner.calls[0][:5] == [desk.emulator, "-e", "sh", "-c", helper.ASK]
    assert logged(desk) == [["local", "linux", "codex", "0199aaaa"]]
    for typed in ("n\n", "\n", "yes\n", ""):
        # A line the question is too narrow for folds at a space; the words it shows are the same.
        shown = window(typed)
        line = "".join(shown.split())
        assert "  folder" in shown and str(folder).replace(" ", "") in line, typed
        assert f"codex resume {SESSION}".replace(" ", "") in line, typed
        assert not out.exists(), typed
    assert logged(desk)[1:] == [["local", "declined", "codex", "0199aaaa"]] * 4
    window("y\n")
    where, *words = out.read_text().splitlines()
    assert os.path.samefile(where, folder) and words == ["resume", SESSION]
    assert len(logged(desk)) == 5
    # Nothing in the folder's name ran, in the question or in the command.
    assert not list(tmp_path.rglob("hit"))
    for line in (desk.home / ".local/state/av/attach.log").read_text().splitlines():
        time.strptime(line.split("\t")[0], "%Y-%m-%dT%H:%M:%S%z")  # sh writes the time as the helper does

    # A folder of quotes, `$`, backticks and a backslash, handed on as attach.parse would hand a folder on:
    # the helper holds the folder it resolved to the parser's rule, so it refuses and opens no window.
    odd = tmp_path / "it's $(touch hit) `touch hit`; touch hit \"x\" \\ # && touch hit"
    odd.mkdir()
    asked = attach.parse(SESSION_LINK)
    assert isinstance(asked, attach.Attach), asked
    with monkeypatch.context() as unchecked:
        unchecked.setattr(attach, "parse", lambda link: dataclasses.replace(asked, cwd=str(odd)))
        assert helper.main(["--window", SESSION_LINK]) == 2
    assert desk.replaced == [] and [call[0] for call in desk.runner.calls] == [desk.emulator, "notify-send"]
    assert logged(desk)[5:] == [["refused", "-", "cwd", "it holds a quote, which a shell could misread"]]

    # The same for a host that is not known: ssh starts only on y, with the line as one argument.
    out.unlink()
    elsewhere(desk)
    assert helper.main(["--window", SESSION_LINK]) == 0
    assert desk.runner.calls[2][:5] == desk.runner.calls[0][:5] and desk.replaced == []
    shown = window("n\n")
    assert "  host     mac.tail1.ts.net\n" in shown and "".join(f'commandssh-tjosh@mac.tail1.ts.net"{LINE}"'.split()) in "".join(shown.split())
    assert not out.exists()
    assert logged(desk)[-1] == ["remote mac.tail1.ts.net", "declined", "codex", "0199aaaa"]
    window("y\n")
    assert out.read_text().splitlines() == ["3", "-t", "josh@mac.tail1.ts.net", LINE]

