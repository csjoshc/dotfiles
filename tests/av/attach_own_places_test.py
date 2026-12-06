"""The handlers of av-attach stay in the caller's own places, the line one of them types is word for word,
and the helper holds the folder a link resolves to by the parser's rule. From WSL a terminal's program is
looked for under the caller's Windows profile and no other user's (av/attachlib/wsl.py); the Linux desktop
entry is written and read as the file at its own path, never through a link there (av/attachlib/linux.py);
the line the Mac's Terminal.app is told to type has every word in single quotes (av/attachlib/mac.py); a
link whose folder is a symlink to a name no link may hold is refused (av/av_attach.py).

The machines and their doubles are the other attach tests': the WSL and its registry are
attach_wsl_test.py's, the Linux desktop and its xdg-mime attach_linux_test.py's, the Mac
attach_mac_test.py's, the helper's machine attach_cli_test.py's. No test opens a window, starts a Windows
program, registers a handler or writes outside its own temporary folder. Where the code looked and what it
opened is taken from Python's audit events. One test runs real shells, on the line Terminal would type and
a recorder of the test's."""

import os
import shutil
import subprocess
import sys
import urllib.parse
from collections.abc import Iterator
from pathlib import Path, PurePath

import attach_linux_test as linux_test
import attach_mac_test as mac_test
import attach_wsl_test as wsl_test
import pytest
from attach_cli_test import helper, logged, make_desk
from attach_support import IDENTITY, SESSION, SESSION_LINK, changed, session_link
from attachlib import launchers, wsl
from avlib import attach

ENVIRONMENT = r"HKCU\Volatile Environment"  # where Windows keeps the caller's profile folder, as USERPROFILE
WINDOWS_TERMINAL = "AppData/Local/Microsoft/WindowsApps/wt.exe"
NIGHTLY = "AppData/Local/Programs/WezTerm-nightly-{day}/WezTerm-windows-{day}-051530/wezterm.exe"
# The desktop entry an install writes for linux_test.HELPER, and what a check says of a path that is not one.
ENTRY = "\n".join((
    "[Desktop Entry]",
    "Type=Application",
    "Name=av-attach",
    "Exec=/home/o/dotfiles/av/attach.py --window %u",
    "MimeType=x-scheme-handler/av-attach;",
    "NoDisplay=true",
    "",
))
NO_FILE = "DRIFT av-attach link handler {} is a link, or no regular file that can be read: run dt up av-client"
# The shells that read a typed line here, each with the words that make it read one line and no startup
# file: sh and bash, and zsh, a Mac's own shell, where the machine has them.
SHELLS = [[found, *words] for found, words in ((shutil.which("sh"), ["-c"]), (shutil.which("bash"), ["-c"]),
                                               (shutil.which("zsh"), ["-f", "-c"])) if found]
# Each kind of character the parser refuses in a link's folder, and what its sentence calls it.
REFUSED = (("'", "a quote"), ('"', "a quote"), ("\\", "a backslash"), ("$", "a dollar sign"), ("`", "a backtick"),
           ("\n", "a control character or a line break"))

# The fixtures of the other attach tests, taken through their modules: a test's parameter would redefine a
# name that `from ... import` brought in.
registry, drive = wsl_test.registry, wsl_test.drive
xdg, entry, setup = linux_test.xdg, linux_test.entry, linux_test.setup

# The audit events that tell where a folder was listed or globbed, and which file was opened.
_AUDITED = ("os.scandir", "os.listdir", "pathlib.Path.glob", "open")
_seen: list[tuple[str, tuple]] | None = None  # the events of the test that asked for them, None between tests
_hooked = False


def _audit(event: str, args: tuple) -> None:
    if _seen is not None and event in _AUDITED:
        _seen.append((event, args))


@pytest.fixture()
def seen() -> Iterator[list[tuple[str, tuple]]]:
    """Each audit event of _AUDITED the test raised, with its arguments. An audit hook cannot be taken out
    again, so there is one for the whole run, and it keeps nothing outside a test that uses this."""
    global _seen, _hooked
    if not _hooked:
        sys.addaudithook(_audit)
        _hooked = True
    _seen = []
    yield _seen
    _seen = None


def looked(seen: list[tuple[str, tuple]]) -> list[PurePath]:
    """Each folder that was listed, and each glob as the path it stands for: its folder and its pattern."""
    paths = []
    for event, args in seen:
        if event == "pathlib.Path.glob":
            paths.append(PurePath(args[0], args[1]))
        elif event != "open" and isinstance(args[0], (str, os.PathLike)):
            paths.append(PurePath(args[0]))
    return paths


def opened(seen: list[tuple[str, tuple]], path: Path) -> list[int]:
    """The flags of each open of the file at `path`, by that name."""
    return [args[2] for event, args in seen
            if event == "open" and isinstance(args[0], (str, os.PathLike)) and os.fspath(args[0]) == str(path)]


def outside(own: str, paths: list[PurePath]) -> list[PurePath]:
    """The paths that list the folder of every Windows profile, or lie in a profile that is not `own`."""
    users = wsl.DRIVE / "Users"
    return [path for path in paths
            if path == users or (users in path.parents and path.relative_to(users).parts[0] != own)]


@pytest.mark.pure
def test_a_terminal_is_looked_for_in_the_callers_windows_profile_only(drive, registry, seen):
    rows = launchers.table("wsl")
    # Two Windows users, each with the alias of Windows Terminal and a WezTerm nightly under their own
    # profile. The other user's sort last, and their nightly is the newer one.
    own = {name: drive(f"Users/alice/{place}")
           for name, place in (("windows-terminal", WINDOWS_TERMINAL), ("wezterm", NIGHTLY.format(day="20261001")))}
    for place in (WINDOWS_TERMINAL, NIGHTLY.format(day="20261010")):
        drive(f"Users/zed/{place}")
    # Windows says whose profile the caller's is.
    registry.keys[ENVIRONMENT] = {"USERPROFILE": r"C:\Users\alice"}

    seen.clear()
    assert {name: rows[name].found() for name in own} == own
    # Neither lookup listed the folder of every profile, or read anything in the other user's.
    assert outside("alice", looked(seen)) == []
    # It asked Windows, and of Windows only that.
    assert {tuple(call[1:]) for call in registry.calls} == {("query", ENVIRONMENT, "/v", "USERPROFILE")}

    # The other user alone has them: neither terminal is found, and no window can be opened.
    for program in own.values():
        os.remove(program)
    seen.clear()
    assert [rows[name].found() for name in own] == [None, None]
    assert launchers.pick("wsl", "") == (None, "")
    assert outside("alice", looked(seen)) == []


@pytest.mark.pure
def test_no_profile_means_no_per_user_terminal(drive, registry, seen, monkeypatch):
    rows = launchers.table("wsl")
    # Every profile on the drive has both terminals, the one named like the caller too.
    for user in ("alice", "zed"):
        for place in (WINDOWS_TERMINAL, NIGHTLY.format(day="20261001")):
            drive(f"Users/{user}/{place}")

    def nothing(what: str) -> None:
        seen.clear()
        assert [rows[name].found() for name in ("wezterm", "windows-terminal")] == [None, None], what
        assert launchers.pick("wsl", "") == (None, ""), what
        # No profile was read, and the folder of profiles was not listed to find one.
        assert outside("", looked(seen)) == [], what

    # Windows keeps no such value, as reg.exe says it.
    nothing("no value")
    assert registry.calls[-1][1:] == ["query", ENVIRONMENT, "/v", "USERPROFILE"]
    # The value is no folder on the drive WSL mounts: empty, on another drive, on a share, not a full
    # path, or the drive itself.
    for value in ("", r"D:\Users\alice", r"\\server\profiles\alice", r"Users\alice", r"C:Users\alice", "C:\\"):
        registry.keys[ENVIRONMENT] = {"USERPROFILE": value}
        nothing(value)
    # reg.exe cannot be started, or does not answer.
    for answer in ((127, "reg.exe could not be started: No such file or directory"),
                   (124, "reg.exe did not answer within 10 seconds")):
        monkeypatch.setattr(launchers, "_run", lambda argv, timeout, answer=answer: answer)
        nothing(answer[1])



@pytest.mark.pure
def test_the_desktop_entry_is_written_and_read_as_itself(xdg, entry, setup, seen, tmp_path):
    # A link at the entry's path names another file of the user's, which holds what an install writes, and
    # the entry is the default: read through the link, all is as an install leaves it.
    other = tmp_path / "another file"
    other.write_text(ENTRY)
    entry.parent.mkdir(parents=True)
    entry.parent.chmod(0o700)  # an install makes the folder it needs owner-only, whatever the umask
    entry.symlink_to(other)
    xdg.defaults[linux_test.SCHEME] = "av-attach.desktop"
    seen.clear()
    assert setup("--check") == (1, [NO_FILE.format(entry)])
    # The entry's path was opened as itself, to read, and the file the link names was not opened.
    flags = opened(seen, entry)
    assert flags and all(flag & os.O_NOFOLLOW and flag & os.O_ACCMODE == os.O_RDONLY for flag in flags)
    assert opened(seen, other) == []

    # An install puts a regular file at the entry's path, and leaves the file the link named as it was.
    kept = b"\x00 no desktop entry \xff\n"
    other.write_bytes(kept)
    seen.clear()
    assert setup("--install") == (0, ["ok"])
    written = list(seen)
    assert not entry.is_symlink() and entry.is_file() and entry.read_text() == ENTRY
    assert other.read_bytes() == kept
    # The entry's path was not opened to write, and the folder holds the entry and nothing an install left.
    assert all(flag & os.O_NOFOLLOW and flag & os.O_ACCMODE == os.O_RDONLY for flag in opened(written, entry))
    assert opened(written, other) == []
    assert [path.name for path in entry.parent.iterdir()] == ["av-attach.desktop"]

    # A link to nothing: an install makes no file where it points.
    entry.unlink()
    entry.symlink_to(tmp_path / "nowhere")
    assert setup("--check") == (1, [NO_FILE.format(entry)])
    assert setup("--install") == (0, ["ok"])
    assert not entry.is_symlink() and entry.read_text() == ENTRY and not (tmp_path / "nowhere").exists()

    # A folder at the entry's path is no entry either, and never ok.
    entry.unlink()
    entry.mkdir()
    assert setup("--check") == (1, [NO_FILE.format(entry)])



def test_every_word_of_the_typed_line_arrives_as_itself(tmp_path, monkeypatch):
    a_mac = mac_test.Mac()
    monkeypatch.setattr(launchers, "_run", a_mac)
    terminal = launchers.table("mac")["terminal-app"]
    # A recorder on PATH that prints the words it got, and a folder to run it in whose two folders a bare
    # `*` would name.
    recorder = tmp_path / "bin" / "av_record"
    recorder.parent.mkdir()
    recorder.write_text("#!/bin/sh\nprintf '%s\\0' \"$@\"\n")
    recorder.chmod(0o755)
    here = tmp_path / "here"
    for name in ("a", "b"):
        (here / name).mkdir(parents=True)
    env = {"PATH": f"{recorder.parent}:/usr/bin:/bin", "HOME": str(tmp_path / "home")}
    # Words a shell gives a meaning to when they stand bare. zsh reads `=sh` as the path of sh; the others
    # are a home folder, a comment, a list in braces, every file, an earlier line and no word at all.
    alone = ["=sh", "~", "#x", "{a,b}", "*", "!x", "", "=av_record", "two words", "it's"]
    within = ["~root", "=", "a=b", "x{a,b}", "?", "[ab]", "!!", "$HOME", "`id`", "\\", '"', " ", "-n", ";", "&&"]
    for count, words in enumerate((alone, within), 1):
        assert terminal.open(mac_test.OSASCRIPT, ["av_record", *words]) == ""
        assert len(a_mac.calls) == count
        line = a_mac.calls[-1][0][-1]
        for shell in SHELLS:
            # boundary reason: a real shell splits the typed line as Terminal's shell would
            done = subprocess.run([*shell, line], env=env, cwd=here, capture_output=True, text=True, timeout=60)
            assert (done.returncode, done.stderr) == (0, ""), shell
            assert done.stdout.split("\0") == [*words, ""], shell
        if words is alone:  # each word in single quotes, the ones sh needs none for too
            assert line == "'av_record' '=sh' '~' '#x' '{a,b}' '*' '!x' '' '=av_record' 'two words' 'it'\"'\"'s'"
    assert SHELLS, "no shell to read the line"



@pytest.mark.pure
def test_a_resolved_folder_is_held_to_the_parsers_rule(tmp_path, monkeypatch, capsys):
    desk = make_desk(tmp_path, monkeypatch)
    judged: list[str] = []
    rule = helper.known

    def known(asked: attach.Attach, local: bool) -> bool:
        """The helper's rule, which writes down the folder it was given to judge."""
        judged.append(asked.cwd)
        return rule(asked, local)

    monkeypatch.setattr(helper, "known", known)
    runs = 0
    for count, (char, named) in enumerate(REFUSED):
        # What the parser says of a link that names a folder with this character.
        refusal = attach.Refusal("cwd", f"it holds {named}, which a shell could misread")
        assert attach.parse(changed(SESSION_LINK, "cwd", urllib.parse.quote(f"/srv/Okapi{char}Quokka"))) == refusal
        # A folder and a task's worktree whose names hold it, and a symlink to each whose own name a link
        # may hold: the parser lets the link through.
        plain = tmp_path / f"Okapi{char}Quokka"
        task = tmp_path / "repo" / ".worktrees" / f"task{char}{count}"
        plain.mkdir()
        (task / ".git").mkdir(parents=True)
        for name, there in ((f"plain-{count}", plain), (f"task-{count}", task)):
            (tmp_path / name).symlink_to(there)
            link = session_link(IDENTITY, tmp_path / name, "codex", SESSION)
            assert isinstance(attach.parse(link), attach.Attach), link
            # Opened by a handler, then pasted in a terminal: refused both ways, in the parser's words.
            for terminal, argv in ((False, ["--window", link]), (True, [link])):
                desk.terminal = terminal
                assert helper.main(argv) == 2, (named, name, argv)
                runs += 1
                assert logged(desk)[runs - 1:] == [["refused", "-", "cwd", refusal.said]], (named, name, argv)
    assert runs == 24
    # No folder was judged, no question was shown or read (make_desk: a read of stdin fails), and nothing
    # ran in the helper's place. No launcher was handed a word: the one program started shows the refusal
    # where no terminal does.
    assert judged == [] and desk.replaced == [] and capsys.readouterr().out == ""
    assert {call[0] for call in desk.runner.calls} == {"notify-send"} and len(desk.runner.calls) == 12

