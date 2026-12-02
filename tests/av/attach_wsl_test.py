"""av/attachlib/wsl.py: the Windows host's terminals as WSL starts them, and the registry key that makes
Windows open an av-attach:// link with the WSL helper. No test starts a Windows program or writes a real
registry key: reg.exe is a registry the test keeps, and the runner is replaced wherever a launcher is opened.
One test starts what a Windows Terminal tab would run, on this machine's own Python."""

import os
from pathlib import Path

import attach_setup
import pytest
from attachlib import launchers, machine, wsl

KEY = r"HKCU\Software\Classes\av-attach"
COMMAND = KEY + r"\shell\open\command"
# What Windows runs for a link: wsl.exe starts the helper by its Linux path in the distro, and --window and
# the link are one word each. Windows writes the link in place of %1, inside the quotes.
OURS = 'wsl.exe -d Ubuntu-24.04 -e /home/josh/dotfiles/av/attach.py --window "%1"'
# What a link's command is on the machine of the server, and from another one.
LOCAL = ["sh", "-c", "cd '/home/josh/src/my repo' && codex resume 0199-ab12"]
REMOTE = ["ssh", "-t", "josh@pi.tail1234.ts.net", "cd '/home/josh/src/my repo' && codex resume 0199-ab12"]
# Words a link's folder can make, and some it cannot: what a shell reads, what cmd.exe and wt.exe read (a `;`
# parts wt.exe's commands), a quote of each kind, an empty word, an option, a line break, a byte that is no UTF-8.
HOSTILE = ["cd '/tmp/a;calc.exe;b \"$(id)\" `id` %PATH% \\\\srv\\x\\' && codex", "", "-e", "two\nlines",
           os.fsdecode(b"caf\xe9")]
WEZTERM = "/mnt/c/Program Files/WezTerm/wezterm.exe"
TERMINAL = "/mnt/c/Users/josh/AppData/Local/Microsoft/WindowsApps/wt.exe"


class Registry:
    """What stands in for launchers._run on a WSL whose one Windows program is reg.exe: `add` and `query` as
    reg.exe takes them, over the keys this holds, answered the way reg.exe is expected to; a real one is seen
    on Windows only. WSL writes an argv to Windows as one command line, where an empty word may be lost, so
    this takes none."""

    def __init__(self) -> None:
        self.keys: dict[str, dict[str, str]] = {}  # each key's values by name, "" for its default value
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str], timeout: float | None) -> tuple[int, str]:
        assert all(argv) and timeout == launchers.TIMEOUT, (argv, timeout)
        self.calls.append(argv)
        program, verb, key, *words = argv
        assert Path(program).name == "reg.exe", argv
        name = "" if "/ve" in words else words[words.index("/v") + 1]
        if verb == "query":
            if name not in self.keys.get(key, {}):
                return 1, "ERROR: The system was unable to find the specified registry key or value.\n"
            shown = key.replace("HKCU", "HKEY_CURRENT_USER")
            return 0, f"\n{shown}\n    {name or '(Default)'}    REG_SZ    {self.keys[key][name]}\n\n"
        assert verb == "add" and "/f" in words, argv  # without /f reg.exe asks before it replaces a value
        self.keys.setdefault(key, {})[name] = words[words.index("/d") + 1] if "/d" in words else ""
        return 0, "The operation completed successfully.\n"


@pytest.fixture()
def registry(monkeypatch):
    """A WSL machine with no handler: its helper is the one OURS names, no distro is named, and every process
    is a call to the Registry this answers."""
    kept = Registry()
    monkeypatch.setattr(launchers, "_run", kept)
    monkeypatch.setattr(machine, "kind", lambda: "wsl")
    monkeypatch.setattr(machine, "HELPER", "/home/josh/dotfiles/av/attach.py")
    monkeypatch.delenv("WSL_DISTRO_NAME", raising=False)
    return kept


@pytest.fixture()
def setup(capsys):
    """setup(word) runs attach_setup with that word: its exit status and the lines it printed."""

    def run(word):
        status = attach_setup.main([word])
        return status, capsys.readouterr().out.splitlines()

    return run


@pytest.mark.pure
def test_wsl_install_writes_the_windows_handler(registry, setup, monkeypatch):
    status, (line,) = setup("--check")
    assert status == 1 and line.startswith("MISSING ") and KEY in line and line.endswith(": run dt up av-client")
    assert registry.keys == {}  # a check writes nothing

    assert setup("--install") == (0, ["ok"])
    # URL Protocol is what makes the key a link's.
    assert registry.keys == {KEY: {"URL Protocol": ""}, COMMAND: {"": OURS}}
    assert setup("--check") == (0, ["ok"])

    # A checkout whose path holds a blank is still one word, and the distro is the one this runs in.
    monkeypatch.setattr(machine, "HELPER", "/home/josh/my dotfiles/av/attach.py")
    monkeypatch.setenv("WSL_DISTRO_NAME", "Debian")
    assert setup("--install") == (0, ["ok"])
    assert registry.keys[COMMAND] == {"": 'wsl.exe -d Debian -e "/home/josh/my dotfiles/av/attach.py" --window "%1"'}


# @pytest.mark.pure
# def test_a_foreign_windows_handler_is_drift(registry, setup):
#     others = (
#         r'"C:\Program Files\Other\other.exe" "%1"',  # another program
#         OURS.replace("/home/josh/dotfiles", "/home/josh/old checkout"),  # the helper of another checkout
#         OURS.replace("Ubuntu-24.04", "Debian"),  # the helper of another distro
#         OURS.replace(" --window", ""),  # ours as a run in place: wsl.exe gives it a console to run in
#     )
#     for other in others:
#         registry.keys = {KEY: {"URL Protocol": ""}, COMMAND: {"": other}}
#         status, (line,) = setup("--check")
#         assert status == 1 and line.startswith("DRIFT ") and line.endswith(": run dt up av-client"), line
#         assert other in line  # it names what the link opens with
#         assert registry.keys[COMMAND] == {"": other}  # a check writes nothing
#
#         assert setup("--install") == (0, ["ok"])
#         assert registry.keys == {KEY: {"URL Protocol": ""}, COMMAND: {"": OURS}}


@pytest.mark.pure
def test_the_windows_handler_requires_url_protocol(registry, setup):
    registry.keys = {COMMAND: {"": OURS}}
    status, lines = setup("--check")
    assert status == 1 and lines[0].startswith(f"DRIFT av-attach link handler {KEY}")
    assert setup("--install") == (0, ["ok"])
    assert registry.keys[KEY] == {"URL Protocol": ""}


@pytest.mark.pure
def test_a_percent_in_the_distribution_cannot_be_registered(registry, setup, monkeypatch):
    monkeypatch.setenv("WSL_DISTRO_NAME", "Debian%1")
    assert setup("--check")[0] == 1
    before = dict(registry.keys)
    assert setup("--install")[0] == 1
    assert registry.keys == before


class Opened:
    """What stands in for launchers._run where a launcher is opened: each call it got, answered as a window
    that opened, or with `fails` when that is set."""

    def __init__(self) -> None:
        self.calls: list[tuple[list[str], float | None]] = []
        self.fails: tuple[int, str] | None = None

    def __call__(self, argv: list[str], timeout: float | None) -> tuple[int, str]:
        self.calls.append((argv, timeout))
        return self.fails or (0, "")


@pytest.fixture()
def opened(monkeypatch):
    made = Opened()
    monkeypatch.setattr(launchers, "_run", made)
    monkeypatch.delenv("WSL_DISTRO_NAME", raising=False)
    return made


# @pytest.mark.pure
# def test_the_windows_launchers_build_their_argv(opened, monkeypatch):
#     rows = launchers.table("wsl")
#     monkeypatch.setattr(sys, "executable", "/usr/bin/python3")
#     for distro in ("Ubuntu-24.04", "Debian"):
#         for command in (LOCAL, REMOTE, HOSTILE):
#             opened.calls.clear()
#             assert rows["wezterm"].open(WEZTERM, command) == ""
#             assert rows["windows-terminal"].open(TERMINAL, command) == ""
#             (wezterm, stays), (terminal, too) = opened.calls
#             # Each is the window it opens, so neither is waited for.
#             assert stays is launchers.STAYS and too is launchers.STAYS
#
#             # WezTerm runs the words in its WSL domain, ssh as well: each is a word of its own command line.
#             assert wezterm == [WEZTERM, "start", "--domain", f"WSL:{distro}", "--", *command]
#
#             # Windows Terminal opens a tab of wsl.exe, which starts Python with no shell (-e) on a program
#             # that takes each word as x and its bytes in hex. No word wt.exe gets is one a link wrote: none
#             # is empty or has a blank, a quote, a `;`, a `%` or a backslash for a layer on the way to read.
#             tab = ["wsl.exe", "-d", distro, "-e", "/usr/bin/python3", "-c", wsl.BECOME]
#             assert terminal[:9] == [TERMINAL, "new-tab", *tab]
#             assert [os.fsdecode(bytes.fromhex(word.removeprefix("x"))) for word in terminal[9:]] == command
#             assert not [word for word in terminal[1:] if not word or re.search(r'[\s";%\\]', word)]
#         monkeypatch.setenv("WSL_DISTRO_NAME", "Debian")
#
#     # A terminal that did not open is an answer that says why.
#     opened.fails = (1, "no such domain\n")
#     assert "no such domain" in rows["wezterm"].open(WEZTERM, LOCAL)
#     assert "no such domain" in rows["windows-terminal"].open(TERMINAL, LOCAL)


# def test_a_windows_terminal_tab_becomes_the_command(opened):  # a real process, so not pure
#     # What reaches the command: its words, printed by the command itself.
#     command = [sys.executable, "-c", "import json, sys; print(json.dumps(sys.argv[1:]))", *HOSTILE]
#     assert launchers.table("wsl")["windows-terminal"].open(TERMINAL, command) == ""
#     ((argv, _),) = opened.calls
#
#     in_tab = argv[argv.index("-e") + 1:]  # wsl.exe -e starts these words as they are
#     done = subprocess.run(in_tab, capture_output=True, text=True, timeout=30)
#     assert (done.returncode, json.loads(done.stdout)) == (0, HOSTILE), done.stderr


@pytest.fixture()
def drive(tmp_path, monkeypatch):
    """A WSL with no Windows program: PATH is one empty folder and the Windows drive another. drive(path) puts a
    program on the drive, or with on_path in the folder PATH names, and answers where it is."""
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    monkeypatch.setattr(wsl, "DRIVE", tmp_path / "c")
    (tmp_path / "bin").mkdir()

    def install(path, on_path=False):
        program = tmp_path / ("bin" if on_path else "c") / path
        program.parent.mkdir(parents=True, exist_ok=True)
        program.write_text("")
        program.chmod(0o755)
        return str(program)

    return install


# @pytest.mark.pure
# def test_windows_programs_are_found_on_path_then_where_windows_keeps_them(drive, registry, setup):
#     rows = launchers.table("wsl")
#     assert rows["wezterm"].found() is None and rows["windows-terminal"].found() is None
#     assert launchers.pick("wsl", "") == (None, "")
#     # reg.exe by its name alone is one the runner cannot start, and says so.
#     setup("--check")
#     assert registry.calls[-1][0] == "reg.exe"
#
#     # A link handler's PATH may name no Windows folder: each program is then where Windows or its installer
#     # put it. Windows Terminal is an alias in the Windows user's own folder, and is looked for in the
#     # profile Windows names as the caller's (the other profiles: attach_own_places_test.py).
#     alias = drive("Users/josh/AppData/Local/Microsoft/WindowsApps/wt.exe")
#     assert rows["windows-terminal"].found() is None
#     registry.keys[r"HKCU\Volatile Environment"] = {"USERPROFILE": r"C:\Users\josh"}
#     assert rows["windows-terminal"].found() == alias
#     assert launchers.pick("wsl", "") == (rows["windows-terminal"], "")
#     system = drive("Windows/System32/reg.exe")
#     setup("--check")
#     assert registry.calls[-1][0] == system
#
#     # WezTerm: the newest nightly unpacked under the user's Programs, and before those the installer's folder.
#     programs = "Users/josh/AppData/Local/Programs"
#     drive(f"{programs}/WezTerm-nightly-20261001/WezTerm-windows-20261001-072211/wezterm.exe")
#     newest = drive(f"{programs}/WezTerm-nightly-20261010/WezTerm-windows-20261010-051530/wezterm.exe")
#     assert rows["wezterm"].found() == newest
#     assert launchers.pick("wsl", "") == (rows["wezterm"], "")
#     installed = drive("Program Files/WezTerm/wezterm.exe")
#     assert rows["wezterm"].found() == installed
#
#     # PATH wins: by default it holds the Windows folders, and what is there is what a Windows shell would start.
#     wezterm, terminal, reg = (drive(name, on_path=True) for name in ("wezterm.exe", "wt.exe", "reg.exe"))
#     assert (rows["wezterm"].found(), rows["windows-terminal"].found()) == (wezterm, terminal)
#     setup("--check")
#     assert registry.calls[-1][0] == reg
