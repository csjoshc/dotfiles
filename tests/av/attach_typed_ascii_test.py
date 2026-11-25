"""The Mac's Terminal.app launcher types a line of printable ASCII and no other. It types into an interactive
shell, and bash without a UTF-8 locale reads a byte above 0x7F as ESC and a key: typed on a pseudo-terminal,
the line for a link whose folder was `/x/ÈÈÈ; touch hit #`, answered `n`, left a file `hit`. So the launcher
refuses a command with any character below U+0020 or above U+007E, and types nothing of it
(av/attachlib/mac.py). The parser still lets a letter outside ASCII through in a folder, and the launchers
that are handed words and type nothing open it as before. The machine and its doubles are attach_cli_test.py's,
the Mac is attach_mac_test.py's, and the Mac whose one terminal is Terminal.app is
attach_control_chars_test.py's. No test opens a window, types into a shell or starts a process."""

import os
import shlex

import attach_control_chars_test as control_chars
import pytest
from attach_cli_test import dt_remote, elsewhere, helper, logged, make_desk
from attach_mac_test import REX, Mac
from attach_support import IDENTITY, SESSION
from attachlib import launchers, mac
from avlib import attach

# The folder name whose typed line ran `touch hit` after an `n`: the three capitals erased the words before it.
RAN = "ÈÈÈ; touch hit #"
# What is no control character and still outside printable ASCII: what it is, and the text that holds it.
OUTSIDE = (
    ("a letter with an accent", "é"),
    ("letters of another script", "日本"),
    ("the name that ran a command", RAN),
    ("a right-to-left override", "\u202e"),
    ("a no-break space", "\u00a0"),
    ("an emoji", "\U0001f600"),
    ("a byte that is no UTF-8, as Python holds one in a word", "\udcc8"),
)
# What the launcher that types says of a command that holds one.
NOT_ASCII = ("Terminal opened no window, because a word of the command holds a character outside printable ASCII, "
             "which a shell without a UTF-8 locale would read as a key")

# attach_control_chars_test.py's Mac whose one terminal is Terminal.app, a fixture of this file too. It is
# taken through its module: a test's parameter would redefine a name that `from ... import` brought in.
a_mac = control_chars.a_mac


@pytest.fixture()
def desk(tmp_path, monkeypatch):
    return make_desk(tmp_path, monkeypatch)


@pytest.mark.pure
def test_the_launcher_that_types_refuses_a_character_outside_printable_ascii(monkeypatch):
    a_mac = Mac()
    monkeypatch.setattr(launchers, "_run", a_mac)
    terminal = launchers.table("mac")["terminal-app"]
    for what, held in OUTSIDE:
        # In the word that holds the folder, as a word of its own, and first of all.
        for command in (
            ["sh", "-c", f"cd '/srv/Okapi{held}Quokka' && codex resume 0199-ab12"],
            ["sh", "-c", "true", held],
            [f"{held}sh", "-c", "true"],
        ):
            assert terminal.open(mac.OSASCRIPT, command) == NOT_ASCII, (what, command)
    # It started no program. One sentence for every command holds nothing of any, and a log can show it.
    assert a_mac.calls == []
    assert NOT_ASCII.isascii() and NOT_ASCII.isprintable()
    # None of these is a control character, and the sentence names none.
    assert NOT_ASCII != control_chars.UNTYPED and "control character" not in NOT_ASCII


@pytest.mark.pure
def test_a_folder_with_a_letter_outside_ascii_is_not_typed(desk, a_mac, tmp_path):
    # A folder the helper asks about, and a task's worktree, whose link is known and runs with no question.
    task = tmp_path / "repo" / ".worktrees" / RAN
    (task / ".git").mkdir(parents=True)
    for count, (folder, known) in enumerate(((tmp_path / RAN, False), (task, True)), 1):
        link = control_chars.written(folder)
        asked = attach.parse(link)  # the parser lets the folder through: the link is a valid one
        assert isinstance(asked, attach.Attach) and asked.cwd == str(folder), asked
        assert helper.known(asked, True) is known, folder
        assert helper.main(["--window", link]) == 1, folder
        # Terminal is told to type nothing: the one program started shows the launcher's sentence.
        assert a_mac.typed() == [] and a_mac.said == [NOT_ASCII] * count and len(a_mac.calls) == count, folder
    assert desk.replaced == []
    assert logged(desk) == [["local", "-", "codex", "0199aaaa"]] * 2


@pytest.mark.pure
def test_every_byte_terminal_is_told_to_type_is_printable_ascii(desk, a_mac, tmp_path):
    # red-first: exempt preservation; a folder of printable ASCII was typed as these lines before, and still is
    def typed(folder: str, command: list[str], asked: bool) -> None:
        """Run the helper on the link to `folder`: Terminal is told to type one line of printable ASCII, whose
        words are `command`, after the script that asks and its arguments when the link is asked about."""
        before = len(a_mac.typed())
        assert helper.main(["--window", control_chars.written(folder)]) == 0, command
        (line,) = a_mac.typed()[before:]
        # The bytes osascript gets: an argument is encoded as a path is.
        assert [byte for byte in os.fsencode(line) if not 0x20 <= byte <= 0x7E] == [], command
        words = shlex.split(line)
        assert words[-len(command):] == command, command
        assert (words[:3] == ["sh", "-c", helper.ASK]) is asked and (words == command) is not asked, command

    # The folders of printable ASCII the parser is held to letting through, which are no worktrees here, and
    # a task's worktree whose name holds every printable ASCII character a folder may.
    plain = [folder for folder in control_chars.PARSED if folder.isascii()]
    task = tmp_path / "repo" / ".worktrees" / control_chars.PRINTABLE
    (task / ".git").mkdir(parents=True)
    assert len(plain) == 2 and {" ", "~"} < set(control_chars.PRINTABLE)  # both ends of printable ASCII
    folders = (*plain, str(task))
    resume = "cd '{}' && codex resume " + SESSION
    for folder in folders:
        typed(folder, ["sh", "-c", resume.format(folder)], asked=folder in plain)
    # The same links read on another machine: before dt remote has set their host up, and after.
    elsewhere(desk)
    for folder in folders:
        typed(folder, ["ssh", "-t", control_chars.LOGIN, resume.format(folder)], asked=True)
    dt_remote(desk.home, "pi-av", IDENTITY.host)
    for folder in folders:
        typed(folder, ["ssh", "-t", "pi-av", resume.format(folder)], asked=False)
    # Nine lines, each typed once, and nothing said: Terminal opened every one.
    assert len(a_mac.typed()) == len(a_mac.calls) == 9 and a_mac.said == []


@pytest.mark.pure
def test_launchers_that_type_nothing_hand_on_a_letter_outside_ascii(desk, monkeypatch):
    # red-first: exempt preservation; these launchers are handed words and type none, before and after
    rows = launchers.table("mac")
    command = ["sh", "-c", f"cd '/home/josé/日本 語/{RAN}' && codex resume 0199-ab12"]
    assert rows["wezterm"].open("/opt/bin/wezterm", command) == ""
    assert rows["linux"].open("/opt/bin/xterm", command) == ""
    # Every word of the command is a word of the terminal's, after its own.
    assert desk.runner.calls == [
        ["/opt/bin/wezterm", "cli", "--no-auto-start", "spawn", "--new-window", "--", *command],
        ["/opt/bin/xterm", "-e", *command],
    ]
    a_mac = Mac()
    monkeypatch.setattr(launchers, "_run", a_mac)
    assert rows["rex"].open(REX, command) == ""
    assert a_mac.calls[0] == ([REX, "--autostart=false", "new", "av-attach", "--json", "--", *command],
                              launchers.TIMEOUT)
    assert a_mac.tabs[a_mac.shown] == [command]
