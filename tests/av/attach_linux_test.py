"""av/attachlib/linux.py through `attach_setup.py --check` and `--install`: the desktop entry that hands an
av-attach:// link to the helper, and its place as xdg-mime's default for the scheme. No test runs xdg-mime:
the runner is replaced by one that keeps a default as that program does. The real xdg-mime and xdg-open
are in wsl/tests/test_av_attach_desktop.py. Pure."""

import os
import stat

import attach_setup
import pytest
from attachlib import launchers, linux, machine

pytestmark = pytest.mark.pure

SCHEME = "x-scheme-handler/av-attach"
HELPER = "/home/o/dotfiles/av/attach.py"
NO_DEFAULT = "MISSING default handler for av-attach links: run dt up av-client"


class XdgMime:
    """What stands in for launchers._run on a machine with xdg-mime: the entry it holds as the default of each
    type, each call it got, without the program, and in `fails` what a query answers when it cannot say."""

    def __init__(self, program: str) -> None:
        self.program = program
        self.defaults: dict[str, str] = {}
        self.calls: list[list[str]] = []
        self.fails: tuple[int, str] | None = None

    def __call__(self, argv: list[str], timeout: float | None) -> tuple[int, str]:
        assert argv[0] == self.program and timeout == launchers.TIMEOUT
        self.calls.append(argv[1:])
        if argv[1:3] == ["query", "default"]:
            (kind,) = argv[3:]
            # As the program answers: the entry's name on a line of its own, or nothing, with status 0 for both.
            return self.fails or (0, f"{self.defaults[kind]}\n" if kind in self.defaults else "")
        assert argv[1] == "default", argv
        entry, kind = argv[2:]
        self.defaults[kind] = entry
        return 0, ""


@pytest.fixture()
def xdg(tmp_path, monkeypatch):
    """A Linux machine with xdg-mime on its PATH, a home with nothing installed and a helper at HELPER: the
    xdg-mime that stands in."""
    (tmp_path / "home").mkdir()
    (tmp_path / "bin").mkdir()
    program = tmp_path / "bin" / "xdg-mime"
    program.write_text("#!/bin/sh\n")
    program.chmod(0o755)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    monkeypatch.setattr(machine, "kind", lambda: "linux")
    monkeypatch.setattr(machine, "HELPER", HELPER)
    made = XdgMime(str(program))
    monkeypatch.setattr(launchers, "_run", made)
    return made


@pytest.fixture()
def entry(tmp_path):
    return tmp_path / "home" / ".local" / "share" / "applications" / "av-attach.desktop"


@pytest.fixture()
def setup(capsys):
    """setup(word) runs the installer with that word: its exit status and the lines it printed."""

    def run(word):
        status = attach_setup.main([word])
        return status, capsys.readouterr().out.splitlines()

    return run


def test_linux_install_writes_the_desktop_entry(xdg, entry, setup, tmp_path, monkeypatch):
    assert setup("--check") == (1, [f"MISSING av-attach link handler {entry}: run dt up av-client", NO_DEFAULT])
    # A check asks and installs nothing.
    assert xdg.calls == [["query", "default", SCHEME]] and not entry.exists()

    assert setup("--install") == (0, ["ok"])
    assert entry.read_text().splitlines() == [
        "[Desktop Entry]",
        "Type=Application",
        "Name=av-attach",
        "Exec=/home/o/dotfiles/av/attach.py --window %u",
        "MimeType=x-scheme-handler/av-attach;",
        "NoDisplay=true",
    ]
    assert xdg.calls[1:] == [["default", "av-attach.desktop", SCHEME], ["query", "default", SCHEME]]
    assert setup("--check") == (0, ["ok"])

    # A machine with no xdg-mime has no desktop that opens a link (the headless Pi): neither word is drift
    # there, and an install writes and runs nothing.
    entry.unlink()
    xdg.calls.clear()
    (tmp_path / "empty").mkdir()
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    for word in ("--check", "--install"):
        assert setup(word) == (0, ["not applicable: no xdg-mime on this machine"])
    assert xdg.calls == [] and not entry.exists()


# def test_a_foreign_linux_handler_is_drift(xdg, entry, setup):
#     # Another program's entry holds the scheme.
#     xdg.defaults[SCHEME] = "other.desktop"
#     drift = "DRIFT av-attach links open with other.desktop, not av-attach.desktop: run dt up av-client"
#     assert setup("--check") == (1, [f"MISSING av-attach link handler {entry}: run dt up av-client", drift])
#     assert setup("--install") == (0, ["ok"])
#     assert xdg.defaults == {SCHEME: "av-attach.desktop"}
#
#     # The entry runs the helper of a checkout that moved.
#     entry.write_text(entry.read_text().replace(HELPER, "/home/o/old/av/attach.py"))
#     assert setup("--check") == (1, [
#         f"DRIFT av-attach link handler {entry} runs /home/o/old/av/attach.py --window %u, "
#         "not /home/o/dotfiles/av/attach.py --window %u: run dt up av-client"
#     ])
#     assert setup("--install") == (0, ["ok"])
#     assert "Exec=/home/o/dotfiles/av/attach.py --window %u" in entry.read_text().splitlines()
#
#     # An entry that runs nothing is drift too. An xdg-mime that cannot say leaves the default unknown, which
#     # another install would not mend: the line gives its reason.
#     entry.write_text("[Desktop Entry]\nType=Application\n")
#     xdg.fails = (124, "xdg-mime did not answer within 10 seconds")
#     assert setup("--check") == (1, [
#         f"DRIFT av-attach link handler {entry} runs nothing, "
#         "not /home/o/dotfiles/av/attach.py --window %u: run dt up av-client",
#         "MISSING default handler for av-attach links: xdg-mime did not answer within 10 seconds",
#     ])


def test_linux_uses_xdg_data_home_and_only_the_main_exec(xdg, setup, tmp_path, monkeypatch):
    data = tmp_path / "custom data"
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    entry = data / "applications" / "av-attach.desktop"
    assert setup("--install") == (0, ["ok"])
    assert entry.is_file()
    entry.write_text("[Other]\nExec=wrong\n[Desktop Entry]\nName=av-attach\nExec=" + linux._command()
                     + "\n[Other]\nExec=also-wrong\n")
    assert linux._runs(entry) == linux._command()
    assert linux._check() == []


def test_linux_creates_missing_handler_parents_private(xdg, setup, tmp_path, monkeypatch):
    data = tmp_path / "not-there" / "share"
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    previous = os.umask(0)
    try:
        assert setup("--install") == (0, ["ok"])
    finally:
        os.umask(previous)
    assert stat.S_IMODE((data / "applications").stat().st_mode) == 0o700


def test_linux_ignores_an_empty_or_relative_xdg_data_home(xdg, tmp_path, monkeypatch):
    expected = tmp_path / "home" / ".local" / "share" / "applications" / "av-attach.desktop"
    for value in ("", "relative/path"):
        monkeypatch.setenv("XDG_DATA_HOME", value)
        assert linux._entry() == expected


# A helper path and the Exec line that runs it, each written out by hand from the Desktop Entry Specification
# ("The Exec key"). An argument with a reserved character is put in double quotes, where " ` $ and \ each get
# a backslash. Then, as in every string value of the format, a backslash is doubled and a newline is \n: the
# specification's own examples are \\$ for a dollar and four backslashes for one. A percent sign that is no
# field code is %%, and is not reserved.
EXEC_LINES = (
    ("/home/o/dotfiles/av/attach.py", "Exec=/home/o/dotfiles/av/attach.py --window %u"),
    ("/home/o/dot files/av/attach.py", 'Exec="/home/o/dot files/av/attach.py" --window %u'),
    ('/home/o/a"b/attach.py', r'Exec="/home/o/a\\"b/attach.py" --window %u'),
    ("/home/o/a`b/attach.py", r'Exec="/home/o/a\\`b/attach.py" --window %u'),
    ("/home/o/a$b/attach.py", r'Exec="/home/o/a\\$b/attach.py" --window %u'),
    ("/home/o/a\\b/attach.py", r'Exec="/home/o/a\\\\b/attach.py" --window %u'),
    ("/home/o/a\nb/attach.py", r'Exec="/home/o/a\nb/attach.py" --window %u'),
    ("/home/o/100%/attach.py", "Exec=/home/o/100%%/attach.py --window %u"),
    # The reserved characters that stand in the quotes as they are.
    *((f"/home/o/a{mark}b/attach.py", f'Exec="/home/o/a{mark}b/attach.py" --window %u') for mark in "\t'><~|&;*?#()"),
)


# def test_the_desktop_entry_hands_the_url_over_as_one_argument(xdg, entry, setup, monkeypatch):
#     for helper, line in EXEC_LINES:
#         monkeypatch.setattr(machine, "HELPER", helper)
#         assert setup("--install") == (0, ["ok"]), helper
#         # The helper, the word that opens a window, then the link's field code as a word of its own: a field
#         # code is never put in quotes, and what reads the entry puts the whole link there as one argument.
#         assert [found for found in entry.read_text().split("\n") if found.startswith("Exec=")] == [line]
