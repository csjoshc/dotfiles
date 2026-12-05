"""No launcher types a line that holds a tab or another control character. For a link that is not known the
helper hands a launcher the script that asks (av/av_attach.py's ASK) and its arguments, and the Mac's
Terminal.app launcher types its words as one line into an interactive shell, where a control character is a
key: a typed tab completes. So the helper sends none, and the launcher that types refuses a command that
holds one (av/attachlib/mac.py). Beside those, three points of the helper that had no test of their own: `Y`
in the window, the lines attach.log gains from a link with an encoded control character, and a path that
leaves a .worktrees folder by `..`. The machine and its doubles are attach_cli_test.py's and the Mac is
attach_mac_test.py's. No test opens a window or types into a shell; two run what a window is handed, or the
line Terminal would type, under a real sh."""

import dataclasses
import os
import shlex
import subprocess
import time
import unicodedata
from pathlib import Path
from types import SimpleNamespace

import pytest
from attach_cli_test import LINE, elsewhere, helper, logged, make_desk, worktree
from attach_mac_test import Mac
from attach_support import IDENTITY, SESSION, SESSION_LINK, changed, session_link
from attachlib import launchers, mac, machine
from avlib import attach

# Every printable ASCII character a link's folder may hold (attach_strict_test.py): all but the quotes, the
# backslash, `$` and the backtick. The `/` in it makes it two folders.
PRINTABLE = "".join(chr(code) for code in range(0x20, 0x7F) if chr(code) not in "'\"\\$`")
# The folders attach_strict_test.py holds the parser to letting through.
PARSED = (
    "/Users/josh/My Projects/dotfiles.wt/av-everywhere w-11",
    "/home/josé/café au lait/日本 語/tâche-2.b",
    "/" + PRINTABLE,
)
# A folder of the characters a shell reads, as attach_trust_test.py's.
SHELL = "it's $(touch hit) `touch hit`; touch hit \"x\" \\ # && touch hit"
DECLINED = ["local", "declined", "codex", "0199aaaa"]  # attach.log's fields for SESSION after any answer but y
LOGIN = "josh@mac.tail1.ts.net"  # where ssh goes for SESSION_LINK from a machine dt remote has not set its host up on
# The first line of the question: why a link is asked about, for a folder and for a host.
NO_WORKTREE = "av-attach: a link asks to run a command in a folder that is no worktree under a .worktrees directory."
NO_ALIAS = "av-attach: a link asks to run a command on a host dt remote has not set up."
# What Terminal would type as a key and not as itself: each kind of control character, and a line break.
KEYS = (
    ("a tab", "\t"),
    ("a line break", "\n"),
    ("a carriage return", "\r"),
    ("an escape", "\x1b"),
    ("a NUL", "\x00"),
    ("a delete", "\x7f"),
    ("a C1 control", "\x85"),
    ("a line separator", "\u2028"),
    ("a paragraph separator", "\u2029"),
)
# What the launcher that types says of a command it does not type.
UNTYPED = ("Terminal opened no window, because a word of the command holds a control character, which Terminal "
           "would type as a key")


class Notified(Mac):
    """attach_mac_test.py's Mac, whose osascript also shows what the helper says to a person with no terminal
    in front of them (helper.NOTIFY): `said` is each line it showed."""

    def __init__(self) -> None:
        super().__init__()
        self.said: list[str] = []

    def osascript(self, words: list[str]) -> tuple[int, str]:
        if tuple(words[:-1]) == helper.NOTIFY["mac"][1:]:
            self.said.append(words[-1])
            return 0, ""
        return super().osascript(words)

    def typed(self) -> list[str]:
        """Each line Terminal was told to type: the one argument of its script."""
        return [words[-1] for words in self.ran("osascript") if 'tell application "Terminal"' in "".join(words[:-1])]


@pytest.fixture()
def desk(tmp_path, monkeypatch):
    return make_desk(tmp_path, monkeypatch)


@pytest.fixture()
def a_mac(desk, tmp_path, monkeypatch):
    """The desk as a Mac whose one terminal is Terminal.app: no Rex and no WezTerm. The osascript the launcher
    looks for is a file of the test's, so it is found on a machine that is no Mac too; nothing runs it."""
    osascript = tmp_path / "bin" / "osascript"
    osascript.write_text("#!/bin/sh\n")
    osascript.chmod(0o755)
    made = Notified()
    monkeypatch.setattr(machine, "kind", lambda: "mac")
    monkeypatch.setattr(mac, "APP_REX", tmp_path / "Rex.app" / "rex")
    monkeypatch.setattr(mac, "OSASCRIPT", str(osascript))
    monkeypatch.setattr(launchers, "_run", made)
    return made


def hand_on(unchecked: pytest.MonkeyPatch, folder: str) -> attach.Attach:
    """Give the helper `folder` as attach.parse would hand a folder on, whatever link it is run with: what
    parse then answers. No link holds a quote, a backslash, `$`, a backtick or a control character
    (attach_strict_test.py). What a launcher is given is the second guard and has to hold without the first."""
    asked = attach.parse(SESSION_LINK)
    assert isinstance(asked, attach.Attach), asked
    handed = dataclasses.replace(asked, cwd=folder)
    unchecked.setattr(attach, "parse", lambda link: handed)
    return handed


def written(folder: str | Path) -> str:
    """The version 1 link for SESSION in `folder`."""
    return session_link(IDENTITY, folder, "codex", SESSION)


def lines(desk: SimpleNamespace) -> list[list[str]]:
    """attach.log as it is on disk: each line's fields, the time first. A line is what a line feed ends and a
    field what a tab parts, so a character that only looks like one of the two changes neither count."""
    held = (desk.home / ".local" / "state" / "av" / "attach.log").read_text()
    assert held.endswith("\n"), held
    return [line.split("\t") for line in held.split("\n")[:-1]]


@pytest.mark.pure
def test_no_word_handed_to_a_launcher_holds_a_control_character(desk, tmp_path, monkeypatch):
    odd = tmp_path / SHELL
    odd.mkdir()
    with monkeypatch.context() as unchecked:
        hand_on(unchecked, str(odd))
        assert helper.main(["--window", SESSION_LINK]) == 2
    for folder in (*PARSED, "/tmp/\u202egpj.elif"):
        missing = tmp_path / folder.lstrip("/")
        assert helper.main(["--window", written(missing)]) == 2
    assert len(desk.runner.calls) == 5
    assert all(call[:2] == ["notify-send", "av-attach"] and "(cwd)" in call[2]
               for call in desk.runner.calls)
    desk.runner.calls.clear()

    local = tmp_path / ("café " + PRINTABLE.replace("/", "-"))
    local.mkdir()
    assert helper.main(["--window", written(local)]) == 0
    elsewhere(desk)
    assert helper.main(["--window", SESSION_LINK]) == 0
    rows = [
        ("local folder", desk.runner.calls[0][2:], DECLINED, ["codex", "resume", SESSION]),
        ("remote host", desk.runner.calls[1][2:],
         ["remote mac.tail1.ts.net", *DECLINED[1:]], ["ssh", "-t", LOGIN]),
    ]
    assert desk.replaced == [] and len(desk.runner.calls) == 2
    log = str(desk.home / ".local" / "state" / "av" / "attach.log")
    for what, words, fields, command in rows:
        held = [word for word in words if any(byte < 0x20 or byte == 0x7F for byte in os.fsencode(word))]
        assert held == [], what
        # The script and its name, the three lines of the question, the prompt and the time format.
        assert words[:4] == ["sh", "-c", helper.ASK, "av-attach"] and words[7:9] == [helper.PROMPT, helper.STAMP], what
        # Then the fields of the declined line, each a word of its own in the line's order, the log, and the command.
        assert words[9:14] == [*fields, log], what
        if what == "local folder":
            assert words[-3:] == command, what
            assert words[-6] == str(local), what
        else:
            assert words[14:-1] == command, what


def test_a_real_sh_asks_then_logs_or_runs(desk, tmp_path):
    """What the launcher is given for a version 1 link, run by a real sh as the window would, with a
    stub codex on PATH that writes down how it was run."""
    # red-first: exempt preservation; the window asked, logged and ran this way before its arguments changed
    folder = tmp_path / "it; touch hit # && touch hit (x) | touch hit" / PRINTABLE
    folder.mkdir(parents=True)
    out = tmp_path / "out"
    codex = tmp_path / "stubs" / "codex"
    codex.parent.mkdir()
    codex.write_text('#!/bin/sh\n{ pwd; printf "%s\\n" "$@"; } >"$OUT"\n')
    codex.chmod(0o755)
    env = {"PATH": f"{codex.parent}:/bin:/usr/bin", "OUT": str(out), "HOME": str(tmp_path / "another home")}

    def window(typed: str) -> str:
        """Run what the window was opened on, with `typed` as what the person types: what it showed."""
        # boundary reason: a real sh runs what a window is handed, as the window would
        done = subprocess.run(desk.runner.calls[0][2:], input=typed, env=env, cwd=tmp_path, capture_output=True,
                              text=True, timeout=30)
        assert done.stderr == "", done.stderr
        return done.stdout

    assert helper.main(["--window", written(folder)]) == 0
    assert desk.replaced == [] and len(desk.runner.calls) == 1 == len(lines(desk))
    # Any answer but y, and no answer at all: nothing runs, and the log gains the one line.
    for count, typed in enumerate(("n\n", "\n", "yes\n", "Y\n", ""), 1):
        shown = window(typed)
        # The question folds at the terminal's width, so the folder is held to its words, not one line.
        assert str(folder).replace(" ", "") in "".join(shown.split()) and f"codex resume {SESSION}" in shown, typed
        assert not out.exists(), typed
        *before, (when, *fields) = lines(desk)[1:]
        assert len(before) == count - 1 and fields == DECLINED, typed
        time.strptime(when, "%Y-%m-%dT%H:%M:%S%z")  # sh writes the time as the helper does
    window("y\n")
    where, *words = out.read_text().splitlines()
    assert os.path.samefile(where, folder) and words == ["resume", SESSION]
    assert len(lines(desk)) == 6  # a y adds no line: the command took the script's place
    # Nothing in the folder's name ran, in the question or in the command.
    assert not list(tmp_path.rglob("hit"))



@pytest.mark.pure
def test_the_launcher_that_types_refuses_a_control_character(monkeypatch):
    a_mac = Mac()
    monkeypatch.setattr(launchers, "_run", a_mac)
    terminal = launchers.table("mac")["terminal-app"]
    for what, key in KEYS:
        # In the word that holds the folder, last in the last word, as a word of its own, and first of all.
        for command in (
            ["sh", "-c", f"cd '/srv/Okapi{key}Quokka' && codex resume 0199-ab12"],
            ["ssh", "-t", "josh@pi.tail1234.ts.net", f"cd '/srv/Zebu' && codex resume 0199-ab12{key}"],
            ["sh", "-c", "true", key],
            [f"{key}sh", "-c", "true"],
        ):
            assert terminal.open(mac.OSASCRIPT, command) == UNTYPED, (what, command)
    # It started no program. One sentence for every command holds nothing of any, and a log can show it.
    assert a_mac.calls == []
    assert UNTYPED.isascii() and UNTYPED.isprintable()

    # Letters outside ASCII and a right-to-left override are no control characters, and are refused all the
    # same, with a sentence of their own: bash without a UTF-8 locale reads a byte above 0x7F as ESC and a key.
    beyond = ["sh", "-c", "cd '/home/josé/日本 語/\u202egpj.elif' && codex resume 0199-ab12"]
    refused = terminal.open(mac.OSASCRIPT, beyond)
    assert "outside printable ASCII" in refused and refused != UNTYPED
    assert a_mac.calls == []
    # A command of printable ASCII is typed as before, the blank in its folder too.
    plain = ["sh", "-c", "cd '/home/jose/My Projects/gpj.elif' && codex resume 0199-ab12"]
    assert terminal.open(mac.OSASCRIPT, plain) == ""
    ((argv, _),) = a_mac.calls
    assert shlex.split(argv[-1]) == plain



def test_the_line_typed_for_an_asked_link_holds_no_control_character(desk, a_mac, tmp_path):
    folder = tmp_path / "a repo; touch planted # (x) & touch planted | touch planted"
    folder.mkdir()
    log = str(desk.home / ".local" / "state" / "av" / "attach.log")
    # The local command as it runs now: the runner that re-checks the judged folder, then the resume words.
    asked = attach.parse(written(folder))
    assert isinstance(asked, attach.Attach), asked
    identity = folder.stat()
    local_command = attach.command(asked, IDENTITY.machine, None, (identity.st_dev, identity.st_ino))
    assert not isinstance(local_command, attach.Refusal), local_command
    # A link for this machine and one for another: the question's lines, where the log says it ran, the command.
    here = (written(folder), [NO_WORKTREE, f"  folder   {folder}", f"  command  {helper._typed(local_command)}"],
            "local", local_command)
    there = (SESSION_LINK, [NO_ALIAS, "  host     mac.tail1.ts.net", f'  command  ssh -t {LOGIN} "{LINE}"'],
             "remote mac.tail1.ts.net", ["ssh", "-t", LOGIN, LINE])
    env = {"PATH": "/bin:/usr/bin", "HOME": str(tmp_path / "another home")}
    for count, (link, question, where, command) in enumerate((here, there), 1):
        if where != "local":
            elsewhere(desk)
        assert helper.main(["--window", link]) == 0, where
        # One line, typed once, and nothing said: Terminal opened.
        assert len(a_mac.typed()) == count == len(a_mac.calls) and a_mac.said == [], where
        typed = a_mac.typed()[-1]
        assert [char for char in typed if unicodedata.category(char) in ("Cc", "Zl", "Zp")] == [], where
        # The words the helper handed the launcher: the script that asks, and its arguments.
        words = ["sh", "-c", helper.ASK, "av-attach", *question, helper.PROMPT, helper.STAMP, where, *DECLINED[1:],
                 log, *command]
        for shell in ("/bin/sh", "/bin/zsh"):  # Terminal's shell is the user's: zsh on a Mac
            if Path(shell).exists():
                # boundary reason: a real shell splits the typed line as Terminal's shell would
                split = subprocess.run([shell, "-c", f"printf '%s\\0' {typed}"], env=env, cwd=tmp_path,
                                       capture_output=True, text=True, timeout=60)
                assert split.stderr == "" and split.stdout.split("\0") == [*words, ""], (where, shell)
    assert logged(desk) == [["local", "terminal-app", "codex", "0199aaaa"],
                            ["remote mac.tail1.ts.net", "terminal-app", "codex", "0199aaaa"]]
    assert not list(tmp_path.rglob("planted"))



@pytest.mark.pure
def test_a_control_character_past_the_parser_is_not_typed(desk, a_mac, tmp_path, monkeypatch):
    # Both folders are there, so each is inspected: the helper holds the folder it resolved to the parser's
    # rule and refuses the link before any launcher is reached. A task's worktree is known, a plain folder
    # is not, and neither is typed either way.
    task = tmp_path / "repo" / ".worktrees" / "task\t1"
    task.mkdir(parents=True)
    (task / ".git").write_text("gitdir: ../../.git/worktrees/task-1\n")
    plain = tmp_path / "a\trepo"
    plain.mkdir()
    refusal = attach.Refusal("cwd", "it holds a control character or a line break, which a shell could misread")
    assert attach.parse(changed(SESSION_LINK, "cwd", "/tmp/task%091")) == refusal  # a link that names a tab
    said = f"the link is refused (cwd): {refusal.said}"
    rows = ((plain, False), (task, True))
    for count, (folder, known) in enumerate(rows, 1):
        with monkeypatch.context() as unchecked:
            assert helper.known(hand_on(unchecked, str(folder)), True) is known
            assert helper.main(["--window", SESSION_LINK]) == 2, folder
        # Terminal is told to type nothing: the one program started shows the sentence.
        assert a_mac.typed() == [] and a_mac.said[count - 1:] == [said] and len(a_mac.calls) == count, folder
    assert desk.replaced == []
    assert logged(desk) == [["refused", "-", "cwd", refusal.said]] * 2



@pytest.mark.pure
def test_an_encoded_control_character_leaves_one_log_line_a_run(desk):
    # red-first: exempt preservation; a refused link left one line before, and nothing here changes a refusal
    runs = 0
    for what, encoded in (("a tab", "%09"), ("a line break", "%0A"), ("an escape", "%1B"), ("a delete", "%7F")):
        for field, link in (
            ("cwd", changed(SESSION_LINK, "cwd", f"/tmp/wt{encoded}it")),
            ("session", changed(SESSION_LINK, "session", f"0199{encoded}aaaa")),
            ("host", changed(SESSION_LINK, "host", f"mac{encoded}.tail1.ts.net")),
            ("user", changed(SESSION_LINK, "user", f"josh{encoded}x")),
            ("link", SESSION_LINK + f"&x{encoded}y=1"),  # a parameter's name
        ):
            # Opened by a handler, then pasted in a terminal: refused both ways.
            for terminal, argv in ((False, ["--window", link]), (True, [link])):
                desk.terminal = terminal
                assert helper.main(argv) == 2, (what, field)
                runs += 1
                *before, (when, *fields) = lines(desk)
                assert len(before) == runs - 1, (what, field)
                time.strptime(when, "%Y-%m-%dT%H:%M:%S%z")
                # The part at fault and av's own words for it: nothing the link brought.
                assert fields[:3] == ["refused", "-", field] and len(fields) == 4, (what, field)
                assert fields[3].isascii() and fields[3].isprintable(), (what, field)
    assert runs == 40 and desk.replaced == []
    assert {call[0] for call in desk.runner.calls} == {"notify-send"}  # no launcher: only the notice of a refusal



@pytest.mark.pure
def test_a_path_that_leaves_the_worktrees_folder_by_dots_is_asked_about(desk, tmp_path, capsys):
    folder = worktree(tmp_path)
    (tmp_path / "repo" / ".git").mkdir()  # the checkout the worktree belongs to
    (tmp_path / "a repo" / ".git").mkdir(parents=True)  # and another one
    for dotted, checkout in ((f"{folder}/../..", "repo"), (f"{folder}/../../../a repo", "a repo")):
        # Read as it is written, the path passes for a worktree: a .worktrees is among its parents and it
        # holds a .git entry. It is the checkout, which is none.
        assert ".worktrees" in Path(dotted).parts[:-1] and (Path(dotted) / ".git").exists()
        assert os.path.samefile(dotted, tmp_path / checkout)
        link = written(dotted)
        # Pasted in a terminal, it is asked about there, and an n runs nothing.
        desk.terminal = True
        desk.answer("n\n")
        assert helper.main([link]) == 1, dotted
        # The question names the checkout the dots lead to: the folder that was judged.
        assert f"  folder   {tmp_path / checkout}\n" in capsys.readouterr().out
        # Opened by a handler, its window gets the script that asks, not the command.
        desk.terminal = False
        assert helper.main(["--window", link]) == 0, dotted
        assert desk.runner.calls[-1][:5] == [desk.emulator, "-e", "sh", "-c", helper.ASK], dotted
    assert desk.replaced == [] and len(desk.runner.calls) == 2
    assert logged(desk) == [DECLINED, ["local", "linux", "codex", "0199aaaa"]] * 2

