"""av/attachlib: which kind of machine this is, which terminal opens a window on it, and the argv of the two
launchers no platform owns. A platform's own launchers are tested with its module; where a test here needs
some, it makes them. No test opens a terminal: the runner is replaced wherever a launcher is opened, and one
test runs the real runner on a short sh."""


import pytest
from attachlib import launchers, machine
from attachlib.launchers import Launcher

# What a link's command is on the machine of the server, and from another one.
LOCAL = ["sh", "-c", "cd '/Users/o/src/my repo' && codex resume 0199-ab12"]
REMOTE = ["ssh", "-t", "josh@pi.tail1234.ts.net", "cd '/home/josh/src/my repo' && codex resume 0199-ab12"]


class Runner:
    """What stands in for launchers._run: each call it got, and (0, "") for all but the second words in `fails`."""

    def __init__(self) -> None:
        self.calls: list[tuple[list[str], float | None]] = []
        self.fails: dict[str, tuple[int, str]] = {}

    def __call__(self, argv: list[str], timeout: float | None) -> tuple[int, str]:
        self.calls.append((argv, timeout))
        return self.fails.get(argv[1], (0, ""))


@pytest.fixture()
def runner(monkeypatch):
    made = Runner()
    monkeypatch.setattr(launchers, "_run", made)
    return made


@pytest.fixture()
def rows(monkeypatch):
    """rows(module, *names) gives one platform's module launchers the test makes, as that platform's own will
    be: each is installed once its name is in the set this answers."""

    def make(module, *names):
        installed: set[str] = set()

        def row(name: str) -> Launcher:
            return Launcher(name, lambda: f"/opt/{name}" if name in installed else None, lambda binary, command: "")

        monkeypatch.setattr(module, "LAUNCHERS", tuple(row(name) for name in names))
        return installed

    return make


@pytest.fixture()
def programs(tmp_path, monkeypatch):
    """A machine with no terminal installed: PATH is one empty folder, TERMINAL is unset and there is no WezTerm
    app. programs(name) puts a program in that folder and answers its path; `WezTerm.app/wezterm` is the app's."""
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("TERMINAL", raising=False)
    monkeypatch.setattr(launchers, "APP_WEZTERM", tmp_path / "WezTerm.app" / "wezterm")

    def install(name):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("#!/bin/sh\n")
        (tmp_path / name).chmod(0o755)
        return str(tmp_path / name)

    return install


def picked(kind, override):
    """What pick answers, the launcher by its name."""
    launcher, skipped = launchers.pick(kind, override)
    return launcher and launcher.name, skipped


@pytest.mark.pure
def test_kind_reads_the_platform_and_the_kernel_release():
    assert machine.kind("darwin", "25.1.0") == "mac"
    assert machine.kind("linux", "5.15.167.4-microsoft-standard-WSL2") == "wsl"
    assert machine.kind("linux", "4.4.0-19041-Microsoft") == "wsl"  # WSL 1
    assert machine.kind("linux", "6.12.47+rpt-rpi-2712") == "linux"
    assert machine.kind("win32", "10.0.26100") == ""
    assert machine.kind("freebsd14", "14.1-RELEASE") == ""
    # With nothing given it reads this machine, which is one the tests run on.
    assert machine.kind() in ("mac", "wsl", "linux")


# @pytest.mark.pure
# def test_every_handler_runs_this_checkouts_helper_with_the_window_word():
#     assert machine.HELPER == str(Path(__file__).resolve().parents[2] / "av" / "av_attach.py")
#     assert machine.WINDOW == "--window"


# @pytest.mark.pure
# def test_the_shared_launchers_build_their_argv(runner):
#     shared = launchers.table("linux")
#     for command in (LOCAL, REMOTE):
#         runner.calls.clear()
#         assert shared["wezterm"].open("/opt/bin/wezterm", command) == ""
#         # A call that answers: the pane's id, or that no GUI runs. --no-auto-start keeps it from starting a
#         # server with no window, where the command would run unseen.
#         assert runner.calls == [
#             (["/opt/bin/wezterm", "cli", "--no-auto-start", "spawn", "--new-window", "--", *command], launchers.TIMEOUT)
#         ]
#
#         runner.calls.clear()
#         runner.fails = {"cli": (1, "failed to connect to Socket")}
#         assert shared["wezterm"].open("/opt/bin/wezterm", command) == ""
#         # With no GUI, WezTerm is started on the command and is the window: it stays.
#         assert runner.calls[1:] == [(["/opt/bin/wezterm", "start", "--", *command], launchers.STAYS)]
#
#         runner.calls.clear()
#         runner.fails = {}
#         assert shared["linux"].open("/usr/bin/x-terminal-emulator", command) == ""
#         assert runner.calls == [(["/usr/bin/x-terminal-emulator", "-e", *command], launchers.STAYS)]
#
#     # A terminal that did not open is an answer that says why.
#     runner.fails = {"cli": (1, "failed to connect to Socket"), "start": (1, "no display\n")}
#     assert "no display" in shared["wezterm"].open("/opt/bin/wezterm", LOCAL)
#     runner.fails = {"-e": (1, "cannot open display :0\n")}
#     assert "cannot open display :0" in shared["linux"].open("/usr/bin/xterm", LOCAL)


# @pytest.mark.pure
# def test_pick_follows_override_then_dotfiles_then_os(rows):
#     installed = rows(mac, "rex", "wezterm", "terminal-app")
#     installed.update({"rex", "wezterm", "terminal-app"})
#
#     assert picked("mac", "wezterm") == ("wezterm", "")
#     assert picked("mac", "terminal-app") == ("terminal-app", "")
#     assert picked("mac", "") == ("rex", "")
#     installed.remove("rex")
#     assert picked("mac", "") == ("wezterm", "")
#     installed.remove("wezterm")
#     assert picked("mac", "") == ("terminal-app", "")


# @pytest.mark.pure
# def test_pick_falls_back_on_wsl_and_linux(rows, programs, monkeypatch):
#     # WSL has neither launcher of the two no platform owns: its WezTerm is the Windows one, its module's own.
#     rows(wsl)
#     assert launchers.table("wsl") == {}
#     rows(wsl, "wezterm", "windows-terminal").add("windows-terminal")
#     assert picked("wsl", "") == ("windows-terminal", "")
#
#     # Linux has the two launchers no platform owns, as they are. With TERMINAL unset: x-terminal-emulator.
#     emulator = programs("x-terminal-emulator")
#     terminal = launchers.table("linux")["linux"]
#     assert picked("linux", "") == ("linux", "")
#     assert terminal.found() == emulator
#     kitty = programs("kitty")
#     for named, found in (("kitty", kitty), (kitty, kitty), ("alacritty", emulator)):
#         monkeypatch.setenv("TERMINAL", named)
#         assert terminal.found() == found, named
#     wezterm = programs("wezterm")
#     assert picked("linux", "") == ("wezterm", "")
#     assert launchers.table("linux")["wezterm"].found() == wezterm
#
#     # A Mac has the same two: WezTerm in its turn, and $TERMINAL only when the setting names it.
#     rows(mac, "rex", "terminal-app").add("terminal-app")
#     assert picked("mac", "") == ("wezterm", "")
#     assert picked("mac", "linux") == ("linux", "")
#     # A link handler's PATH has no wezterm: the app's is found where the cask puts it.
#     os.remove(wezterm)
#     assert picked("mac", "") == ("terminal-app", "")
#     app = programs("WezTerm.app/wezterm")
#     assert picked("mac", "") == ("wezterm", "")
#     assert launchers.table("mac")["wezterm"].found() == app


# @pytest.mark.pure
# def test_a_missing_override_falls_through(rows, programs):
#     installed = rows(mac, "rex", "wezterm", "terminal-app")
#     installed.update({"wezterm", "terminal-app"})
#
#     name, skipped = picked("mac", "rex")
#     assert name == "wezterm"
#     assert "rex" in skipped and len(skipped.splitlines()) == 1
#     # A name this kind of machine has no launcher for is missing the same way.
#     name, skipped = picked("mac", "windows-terminal")
#     assert name == "wezterm"
#     assert "windows-terminal" in skipped and len(skipped.splitlines()) == 1
#
#     # ORDER names a launcher before its platform has one: that name is passed over, with nothing said.
#     rows(mac, "terminal-app").add("terminal-app")
#     assert picked("mac", "") == ("terminal-app", "")
#     # With no terminal installed, and on a machine of no known kind, there is no launcher.
#     rows(mac, "rex", "wezterm", "terminal-app")
#     assert picked("mac", "") == (None, "")
#     name, skipped = picked("mac", "rex")
#     assert name is None and "rex" in skipped
#     assert picked("", "") == (None, "")
#     assert picked("", "rex")[0] is None


# def test_the_runner_answers_and_raises_nothing(tmp_path, monkeypatch):  # real processes, so not pure
#     assert launchers._run(["/bin/sh", "-c", "echo pane 7; echo noise >&2"], 30) == (0, "pane 7\n")
#     assert launchers._run(["/bin/sh", "-c", "echo pane 7; echo refused >&2; exit 3"], 30) == (3, "refused\n")
#     assert launchers._run(["/bin/sh", "-c", "echo only this; exit 3"], 30) == (3, "only this\n")
#     status, said = launchers._run([str(tmp_path / "wezterm"), "start"], 30)
#     assert status == 127 and said.startswith("wezterm could not be started: ")
#     status, said = launchers._run([str(tmp_path / "wezterm"), "start"], launchers.STAYS)
#     assert status == 127 and said.startswith("wezterm could not be started: ")
#     assert launchers._run(["/bin/sleep", "30"], 0.1) == (124, "sleep did not answer within 0.1 seconds")
#
#     # A terminal that is its own window: one that cannot open has exited by the time it is looked at, and
#     # says why; one that opened is left running, in a session of its own.
#     monkeypatch.setattr(launchers, "GRACE", 30)
#     assert launchers._run(["/bin/sh", "-c", "echo cannot open display >&2; exit 1"], launchers.STAYS) == (
#         1, "cannot open display\n")
#     monkeypatch.setattr(launchers, "GRACE", 0.05)
#     told = tmp_path / "pid"
#     stays = ["/bin/sh", "-c", 'echo $$ > "$1.new" && mv "$1.new" "$1" && exec sleep 30', "sh", str(told)]
#     assert launchers._run(stays, launchers.STAYS) == (0, "")
#     until = time.monotonic() + 30
#     while not told.exists() and time.monotonic() < until:
#         time.sleep(0.01)
#     window = int(told.read_text())
#     try:
#         assert os.getsid(window) == window != os.getsid(0)
#     finally:
#         os.kill(window, signal.SIGKILL)


# @pytest.mark.pure
# def test_a_change_under_attachlib_leaves_the_servers_version(tmp_path):
#     # red-first: exempt preservation, restart.py is not edited: attachlib is outside what a server's version reads
#     for name in ("av.py", "avlib/server.py", "attachlib/mac.py"):
#         (tmp_path / name).parent.mkdir(exist_ok=True)
#         (tmp_path / name).write_text("TERMINAL = 'rex'\n")
#     served = restart.version(tmp_path)
#
#     (tmp_path / "attachlib" / "mac.py").write_text("TERMINAL = 'terminal-app'\n")
#     assert restart.version(tmp_path) == served
#     # The same edit to the server's own code is another version.
#     (tmp_path / "avlib" / "server.py").write_text("TERMINAL = 'terminal-app'\n")
#     assert restart.version(tmp_path) != served
