"""av/av_attach.py runs a link's command in the folder it judged, and av/avlib/attach.py lets no curly quote
into a folder.

For a link on this machine the helper resolves the folder once, and that one path is what `known` judges,
what the command's `cd` names and what the question shows. A shell's `cd` cancels `name/..` in the text
before it follows a symlink, so a folder spelled through a symlink and dots was judged where it points and
entered somewhere else. A folder that does not resolve, and the folder of a link for another machine, go as
the link spelled them.

PowerShell reads seven curly quote characters as quotes. The ssh form of a command runs under the server's
login shell, so there one of them could end the quoted `cd '...'`: the parser refuses each as a quote.

The machine and its doubles are attach_cli_test.py's. No test opens a window or runs ssh. Two run what a
window was handed, or the command's line, under a real sh (and zsh where the machine has one), with a
stand-in codex on PATH that writes down the folder it started in."""

import os
import shlex
import subprocess
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

import pytest
from attach_cli_test import dt_remote, elsewhere, helper, logged, make_desk, worktree
from attach_support import IDENTITY, SESSION, SESSION_LINK, START_LINK, changed
from avlib import attach

# The shells that read a command's line here: sh, which the command names, and zsh, a Mac's own shell.
SHELLS = [shell for shell in ("/bin/sh", "/bin/zsh") if Path(shell).exists()]
# A folder of the characters a shell reads, as attach_trust_test.py's: no link names one, and a symlink can
# point at one.
SHELL = "it's $(touch hit) `touch hit`; touch hit \"x\" \\ # && touch hit"
# The curly quotes PowerShell reads as a single quote, then the ones it reads as a double quote.
CURLY = "\u2018\u2019\u201a\u201b" + "\u201c\u201d\u201e"
# What the parser says of a folder with a straight quote, and of one with a curly quote.
A_QUOTE = attach.Refusal("cwd", "it holds a quote, which a shell could misread")
# A link for a server whose login shell is PowerShell: there its folder ends at the curly quote, `echo
# CANARY-RAN` is a statement of its own, and `#` makes a comment of the rest.
CANARY = ("av-attach://open?v=1&machine=ffffffffffffffffffffffffffffffff&host=win.tail1.ts.net&user=josh"
          "&cwd=/tmp%E2%80%99%3B%20echo%20CANARY-RAN%3B%20%23&harness=codex&session=abc")


@pytest.fixture()
def desk(tmp_path, monkeypatch):
    return make_desk(tmp_path, monkeypatch)


@pytest.fixture()
def disk(tmp_path):
    """A task's worktree with a folder in it, and a clone that is no worktree and holds two symlinks:
    `inside` points one level into the worktree, and `task` at the worktree itself."""
    task = worktree(tmp_path)
    (task / "sub").mkdir()
    clone = tmp_path / "a clone"
    (clone / ".git").mkdir(parents=True)
    (clone / "inside").symlink_to(task / "sub")
    (clone / "task").symlink_to(task)
    return SimpleNamespace(task=task, clone=clone)


@pytest.fixture()
def env(tmp_path):
    """The environment a command runs in here: a PATH whose codex is a stand-in that writes the folder it
    started in, as the kernel names it, and then its words to the file OUT names."""
    codex = tmp_path / "stubs" / "codex"
    codex.parent.mkdir()
    codex.write_text('#!/bin/sh\n{ pwd -P; printf "%s\\n" "$@"; } >"$OUT"\n')
    codex.chmod(0o755)
    home = tmp_path / "another home"
    return {"PATH": f"{codex.parent}:/bin:/usr/bin", "OUT": str(tmp_path / "out"), "HOME": str(home)}


def written(folder: str | Path) -> str:
    """The link the av server writes for SESSION in `folder`."""
    link = attach.link(IDENTITY, folder, "codex", SESSION)
    assert isinstance(link, str), link  # what link answers: text, or a Refusal of the folder
    return link


def run(words: list[str], env: dict[str, str], typed: str = "") -> tuple[str, str]:
    """Run `words` as a window would, from a folder no link here names, with `typed` as what a person types:
    what it showed, and the folder the stand-in codex started in, "" when it did not start."""
    out = Path(env["OUT"])
    out.unlink(missing_ok=True)
    done = subprocess.run(words, input=typed, env=env, cwd=out.parent, capture_output=True, text=True, timeout=30)
    assert done.stderr == "", done.stderr
    if not out.exists():
        return done.stdout, ""
    where, *resumed = out.read_text().splitlines()
    assert resumed == ["resume", SESSION], resumed
    return done.stdout, where


def test_a_link_runs_in_the_folder_that_was_judged(desk, disk, env):
    command = ["sh", "-c", f"cd '{disk.task}' && codex resume {SESSION}"]

    # Dots after a symlink that points one level into the worktree. Followed as the disk has them they lead
    # to the worktree, which is known; cancelled in the text, as a shell's `cd` cancels them, they lead to
    # the clone, which is none. The link runs with no question, so it runs in the folder that was judged.
    dotted = written(f"{disk.clone}/inside/..")
    assert helper.main(["--window", dotted]) == 0
    handed = desk.runner.calls[-1][2:]
    assert run(handed, env)[1] == str(disk.task)
    assert handed == command
    # Pasted in a terminal, the same command takes the helper's place.
    desk.terminal = True
    assert helper.main([dotted]) == 0
    assert desk.replaced == [command]
    desk.terminal = False

    # Dots after a symlink to the worktree itself lead to the .worktrees directory, which is no worktree: the
    # link is asked about, and a y starts the command in the folder the question showed, not in the clone.
    assert helper.main(["--window", written(f"{disk.clone}/task/..")]) == 0
    handed = desk.runner.calls[-1][2:]
    assert handed[:4] == ["sh", "-c", helper.ASK, "av-attach"]
    assert run(handed, env, "n\n")[1] == ""
    shown, where = run(handed, env, "y\n")
    (folder,) = (line.removeprefix("  folder   ") for line in shown.splitlines() if line.startswith("  folder   "))
    assert where == folder == str(disk.task.parent)

    # The symlink itself is the worktree: known, and the command's `cd` names the worktree, not the symlink.
    assert helper.main(["--window", written(disk.clone / "task")]) == 0
    assert desk.runner.calls[-1][2:] == command
    assert run(command, env)[1] == str(disk.task)
    assert [how for _, how, *_ in logged(desk)] == ["linux", "here", "linux", "declined", "linux"]


def test_the_shown_the_judged_and_the_run_folder_are_one(desk, disk, env, tmp_path, monkeypatch):
    judged: list[str] = []
    rule = helper.known

    def known(asked: attach.Attach, local: bool) -> bool:
        """The helper's rule, which writes down the folder it was given to judge."""
        judged.append(asked.cwd)
        return rule(asked, local)

    monkeypatch.setattr(helper, "known", known)
    plain, odd = tmp_path / "a repo", tmp_path / SHELL  # a checkout that is no worktree, and a folder no link names
    (plain / ".git").mkdir(parents=True)
    odd.mkdir()
    (disk.task / "sub" / "more").mkdir()
    (disk.clone / "nest").mkdir()
    (disk.clone / "nest" / "deep").symlink_to(disk.task / "sub" / "more")  # two levels into the worktree
    (disk.clone / "first").symlink_to("second")  # a symlink to a symlink, by a path from its own folder
    (disk.clone / "second").symlink_to(disk.task)
    (disk.clone / "odd").symlink_to(odd)
    # Each way a link spells a folder that is there: the folder it is, and whether its link is asked about.
    rows = (
        (f"{plain}", plain, True),
        (f"{disk.clone}/inside/..", disk.task, False),
        (f"{disk.clone}/nest/deep/../..", disk.task, False),
        (f"{disk.clone}/task", disk.task, False),
        (f"{disk.clone}/first", disk.task, False),
        (f"{disk.clone}/task/..", disk.task.parent, True),
        (f"{disk.task}/../../.worktrees//task-1/./", disk.task, False),
    )
    for count, (spelled, there, asked) in enumerate(rows, 1):
        assert helper.main(["--window", written(spelled)]) == 0, spelled
        assert len(judged) == count, spelled
        folder, handed = judged[-1], desk.runner.calls[-1][2:]
        assert (handed[:4] == ["sh", "-c", helper.ASK, "av-attach"]) is asked, spelled
        if asked:
            assert handed[5] == f"  folder   {folder}", spelled
        # The command is the last words a window gets. Its line, split as a shell splits it, enters that folder.
        command = handed[14:] if asked else handed
        assert command[:2] == ["sh", "-c"] and len(command) == 3, spelled
        assert shlex.split(command[2]) == ["cd", folder, "&&", "codex", "resume", SESSION], spelled
        for shell in SHELLS:
            assert run([shell, "-c", command[2]], env)[1] == folder, (spelled, shell)
        assert folder == str(there), spelled
    # A symlink to the folder no link names: the folder it resolves to is held to the parser's rule, so the
    # link is refused in the parser's words. No folder is judged, and no window opens to ask or to run.
    assert helper.main(["--window", written(disk.clone / "odd")]) == 2
    assert len(judged) == len(rows) and logged(desk)[-1] == ["refused", "-", "cwd", A_QUOTE.said]
    assert [call[0] for call in desk.runner.calls[len(rows):]] == ["notify-send"]  # it shows the refusal
    assert desk.replaced == [] and not list(tmp_path.rglob("hit"))


@pytest.mark.pure
def test_a_folder_that_does_not_resolve_is_asked_about_as_before(desk, disk, tmp_path, capsys):
    # red-first: exempt preservation; such a link was asked about under its own spelling before, and the
    # folder of a link for another machine was never resolved here
    under = disk.task.parent  # the .worktrees directory: every folder below is spelled like a task's worktree
    (under / "dangling").symlink_to(under / "nowhere")
    (under / "round").symlink_to("round")
    locked = tmp_path / "locked"
    (locked / ".worktrees" / "task-2" / ".git").mkdir(parents=True)
    # A folder that is not there, one a shell's `cd` could reach by cancelling `gone/..`, a symlink to
    # nothing, a symlink to itself, and a worktree below a folder that cannot be read.
    folders = [f"{under}/task-9", f"{disk.task}/gone/..", f"{under}/dangling", f"{under}/round"]
    if os.geteuid():  # root reads every folder
        folders.append(f"{locked}/.worktrees/task-2")
        locked.chmod(0)
    try:
        for folder in folders:
            line = f"cd '{folder}' && codex resume {SESSION}"
            # Pasted in a terminal, the question names the folder and the command as the link spelled them.
            desk.terminal = True
            desk.answer("n\n")
            assert helper.main([written(folder)]) == 1, folder
            shown = capsys.readouterr().out
            assert f"  folder   {folder}\n" in shown and f'  command  sh -c "{line}"\n' in shown, folder
            # Opened by a handler, its window gets the script that asks, and that command after it.
            desk.terminal = False
            assert helper.main(["--window", written(folder)]) == 0, folder
            handed = desk.runner.calls[-1][2:]
            assert handed[:4] == ["sh", "-c", helper.ASK, "av-attach"] and handed[14:] == ["sh", "-c", line], folder
    finally:
        locked.chmod(0o700)
    assert desk.replaced == [] and len(desk.runner.calls) == len(folders)
    assert [how for _, how, *_ in logged(desk)] == ["declined", "linux"] * len(folders)

    # A link for another machine names a folder on the server. This disk has a symlink at that path, and the
    # folder still goes to ssh as the parser accepted it.
    elsewhere(desk)
    dt_remote(desk.home, "pi-av", IDENTITY.host)
    desk.terminal = True
    dotted = f"{disk.clone}/inside/.."
    assert helper.main([written(dotted)]) == 0
    assert desk.replaced == [["ssh", "-t", "pi-av", f"cd '{dotted}' && codex resume {SESSION}"]]


@pytest.mark.pure
def test_no_folder_holds_a_curly_quote(desk):
    assert attach.parse(changed(SESSION_LINK, "cwd", "/srv/Okapi%27Quokka")) == A_QUOTE  # a straight quote
    for char in CURLY:
        point = f"U+{ord(char):04X}"
        # The character alone, inside a name and last, in a session link and in a start link.
        for folder in (f"/{char}", f"/srv/Okapi{char}Quokka/Zebu", f"/srv/Okapi/Zebu{char}"):
            for good in (SESSION_LINK, START_LINK):
                assert attach.parse(changed(good, "cwd", urllib.parse.quote(folder))) == A_QUOTE, point
            # The server writes no link for such a folder: each writer answers what parse says of it.
            assert [
                attach.link(IDENTITY, folder, "codex", SESSION),
                attach.link(IDENTITY, Path(folder), "codex", SESSION, prompt="continue"),
                attach.link_start(IDENTITY, folder, "freebuff"),
                attach.link_start(IDENTITY, Path(folder), "freebuff", again=True),
            ] == [A_QUOTE] * 4, point

    # The link for the PowerShell server is refused before a command is made of it: no question, no ssh,
    # and one line in the log.
    desk.terminal = True
    assert attach.parse(CANARY) == A_QUOTE
    assert helper.main([CANARY]) == 2
    assert desk.replaced == [] == desk.runner.calls
    assert logged(desk) == [["refused", "-", "cwd", A_QUOTE.said]]

    # The marks beside the seven are no quote to PowerShell, and a folder still holds them: a reversed
    # double quote, a prime, a fullwidth apostrophe and an angle quote.
    for char in "\u201f\u2032\uff07\u00ab":
        folder = f"/srv/Okapi{char}Quokka"
        asked = attach.parse(written(folder))
        assert isinstance(asked, attach.Attach) and asked.cwd == folder, f"U+{ord(char):04X}"
