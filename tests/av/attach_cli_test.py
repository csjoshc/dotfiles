"""av/av_attach.py, the av-attach helper, from its command line: a link becomes its command in a new window of
this machine's terminal or in the terminal it was pasted in, a refused link becomes nothing, and each run
leaves one line in attach.log. Whether a link is asked about first is attach_trust_test.py's; the links here
are known ones. No test opens a terminal: launchers._run is replaced, and so are the two things the helper
reads to run a command in place. Two tests run the helper as a program, one of them on a pseudo-terminal."""

import importlib.util
import io
import os
import pty
import shlex
import stat
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from attach_support import ELSEWHERE, HOSTILE, HOSTILE_START, IDENTITY, SESSION, SESSION_LINK, changed
from attachlib import launchers, machine
from avlib import attach

HELPER = Path(__file__).resolve().parents[2] / "av" / "av_attach.py"
# What SESSION_LINK stands for, as one line of sh.
LINE = "cd '/tmp/wt it' && codex resume 0199aaaa-bbbb-cccc-dddd-eeeeffff0000"


def load():
    """av/av_attach.py under a name of its own: `attach` is avlib's module here, and wezterm/herdr has one too."""
    spec = importlib.util.spec_from_file_location("av_attach_helper", HELPER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


helper = load()


class Runner:
    """What stands in for launchers._run: each argv it got, and (0, "") for all but the programs in `fails`."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.fails: dict[str, tuple[int, str]] = {}

    def __call__(self, argv: list[str], timeout: float | None) -> tuple[int, str]:
        self.calls.append(argv)
        return self.fails.get(Path(argv[0]).name, (0, ""))


class Unasked(io.StringIO):
    """A stdin no one may read: a link that is known is not asked about."""

    def readline(self, *args):
        raise AssertionError("a question was asked of a stdin the test did not fill")


def make_desk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A Linux machine of the test's own, whose id is IDENTITY's: a home with nothing in it, one terminal
    (x-terminal-emulator, the `linux` launcher), a runner that records, and an output that is no terminal
    until `terminal` says so. `replaced` is each command that would have replaced the helper, and
    `answer(text)` is what a person types next; until then stdin is not to be read."""
    assert ".worktrees" not in tmp_path.resolve().parts, "under a .worktrees every temp folder is a worktree's"
    made = SimpleNamespace(home=tmp_path / "home", runner=Runner(), replaced=[], terminal=False,
                           emulator=str(tmp_path / "bin" / "x-terminal-emulator"),
                           answer=lambda text: monkeypatch.setattr(sys, "stdin", io.StringIO(text)))
    (made.home / ".config" / "av").mkdir(parents=True)
    (made.home / ".config" / "av" / "machine-id").write_text(IDENTITY.machine + "\n")
    Path(made.emulator).parent.mkdir()
    Path(made.emulator).write_text("#!/bin/sh\n")
    Path(made.emulator).chmod(0o755)
    monkeypatch.setenv("HOME", str(made.home))
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    monkeypatch.delenv("TERMINAL", raising=False)
    monkeypatch.setattr(sys, "stdin", Unasked())
    monkeypatch.setattr(launchers, "APP_WEZTERM", tmp_path / "WezTerm.app" / "wezterm")
    monkeypatch.setattr(launchers, "_run", made.runner)
    monkeypatch.setattr(machine, "kind", lambda: "linux")
    monkeypatch.setattr(helper, "_terminal", lambda: made.terminal)
    monkeypatch.setattr(helper, "_replace", made.replaced.append)
    return made


@pytest.fixture()
def desk(tmp_path, monkeypatch):
    return make_desk(tmp_path, monkeypatch)


def logged(desk: SimpleNamespace) -> list[list[str]]:
    """Each line of attach.log after its time, as its fields."""
    return [line.split("\t")[1:] for line in (desk.home / ".local/state/av/attach.log").read_text().splitlines()]


def elsewhere(desk: SimpleNamespace) -> None:
    """Make this another machine than the one whose id the links of attach_support.py carry."""
    (desk.home / ".config" / "av" / "machine-id").write_text(ELSEWHERE + "\n")


def worktree(tmp_path: Path) -> Path:
    """A task's worktree as the board makes one: a folder under a repository's .worktrees, with a .git entry."""
    folder = tmp_path / "repo" / ".worktrees" / "task-1"
    folder.mkdir(parents=True)
    (folder / ".git").write_text("gitdir: ../../.git/worktrees/task-1\n")
    return folder


def dt_remote(home: Path, alias: str, host: str) -> None:
    """The ssh config dt remote writes in `home` once it has set `host` up under `alias` (dt_remote.ssh_config)."""
    config = home / ".ssh" / "dt-remote" / "ssh_config"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(f"Host {alias}\n    HostName {host}\n    User josh\n    StrictHostKeyChecking yes\nHost *\n")


@pytest.mark.pure
def test_a_local_link_opens_its_command(desk, tmp_path):
    folder = worktree(tmp_path)
    link = attach.link(IDENTITY, folder, "codex", SESSION)
    assert helper.main(["--window", link]) == 0
    # The launcher's own words, then the link's command, each word an argument of its own.
    assert desk.runner.calls == [[desk.emulator, "-e", "sh", "-c", f"cd '{folder}' && codex resume {SESSION}"]]
    assert desk.replaced == []


@pytest.mark.pure
def test_a_copied_hosted_resume_link_reaches_the_remote_launcher(desk, tmp_path):
    folder = worktree(tmp_path)
    folder = folder.rename(folder.with_name("task with spaces"))
    link = attach.link_start(IDENTITY, folder, "freebuff", again=True)
    assert isinstance(link, str)
    program, *args = shlex.split(attach.snippet(link))
    assert program == "av-attach"

    elsewhere(desk)
    dt_remote(desk.home, "pi-av", IDENTITY.host)
    assert helper.main(args) == 0
    assert desk.runner.calls == [
        [desk.emulator, "-e", "ssh", "-t", "pi-av", f"cd '{folder}' && freebuff-worktree --continue"],
    ]


@pytest.mark.pure
def test_a_remote_link_opens_through_ssh(desk):
    # The same link, read on a machine whose id is not the link's, where dt remote has set its host up.
    elsewhere(desk)
    dt_remote(desk.home, "pi-av", IDENTITY.host)
    assert helper.main(["--window", SESSION_LINK]) == 0
    assert desk.runner.calls == [[desk.emulator, "-e", "ssh", "-t", "pi-av", LINE]]
    assert desk.replaced == []


@pytest.mark.pure
def test_a_refused_link_opens_nothing(desk, monkeypatch, capsys):
    for what, link, field in (*HOSTILE, *HOSTILE_START):
        desk.runner.calls.clear()
        assert helper.main(["--window", link]) == 2, what
        # The one program started is the notifier, not a launcher, and its last word says the refusal.
        (said,) = desk.runner.calls
        assert said[:2] == ["notify-send", "av-attach"] and len(said) == 3, what
        assert said[2].startswith(f"the link is refused ({field}): "), what
    assert desk.replaced == [] and capsys.readouterr().err == ""

    # Where no notification can be shown, the words go to stderr.
    desk.runner.fails = {"notify-send": (127, "notify-send could not be started: No such file or directory")}
    assert helper.main(["--window", HOSTILE[0][1]]) == 2
    assert capsys.readouterr().err == "av-attach: the link is refused (scheme): this is not an av-attach link\n"

    # A Mac shows it with osascript, the words as an argument of the script and never text of it; a
    # machine of no known kind has stderr.
    desk.runner.fails = {}
    monkeypatch.setattr(machine, "kind", lambda: "mac")
    assert helper.main(["--window", HOSTILE[0][1]]) == 2
    assert desk.runner.calls[-1] == [
        "osascript", "-e", "on run argv", "-e", 'display notification (item 1 of argv) with title "av-attach"',
        "-e", "end run", "the link is refused (scheme): this is not an av-attach link"]
    monkeypatch.setattr(machine, "kind", lambda: "")
    assert helper.main(["--window", HOSTILE[0][1]]) == 2
    assert capsys.readouterr().err == "av-attach: the link is refused (scheme): this is not an av-attach link\n"

    # Pasted in a terminal, the refusal is said there, and no program starts at all.
    monkeypatch.setattr(machine, "kind", lambda: "linux")
    desk.runner.calls.clear()
    desk.terminal = True
    assert helper.main([changed(SESSION_LINK, "session", "--yolo")]) == 2
    assert capsys.readouterr().err == "av-attach: the link is refused (session): it is not a session id\n"
    assert desk.runner.calls == [] == desk.replaced

    # A link that parses and still has no command: its server has no Tailscale name, and this is another machine.
    elsewhere(desk)
    assert helper.main([changed(SESSION_LINK, "host", "")]) == 2
    assert capsys.readouterr().err.startswith("av-attach: the link is refused (host): ")

    # Anything but one link, with --window before it or not, is refused the same way.
    for argv in ([], ["--window"], [SESSION_LINK, "--window"], [SESSION_LINK, SESSION_LINK], ["--help"]):
        assert helper.main(argv) == 2, argv
        assert capsys.readouterr().err.startswith("av-attach: the link is refused ("), argv
    assert desk.runner.calls == [] == desk.replaced


@pytest.mark.pure
def test_one_word_follows_the_window_word(desk, capsys):
    # A handler passes --window and the one word the browser gave it. More words than that are refused whatever
    # they are, and the word after --window is only ever read as a link: one that looks like an option is a
    # link that is refused. SESSION_LINK is a whole link, so a helper that took a word too many would open a window.
    desk.terminal = True
    refused = "av-attach: the link is refused "
    for argv in (["--window", SESSION_LINK, SESSION_LINK], ["--window", SESSION_LINK, "--window"],
                 ["--window", "--window", SESSION_LINK], ["--window", "--", SESSION_LINK]):
        assert helper.main(argv) == 2, argv
        said = capsys.readouterr().err
        assert said == refused + "(link): av-attach takes one link, with --window before it for a new window\n", argv
    for argv in (["--window", "--window"], ["--window", "--help"], ["--window", "--"]):
        assert helper.main(argv) == 2, argv
        assert capsys.readouterr().err == refused + "(scheme): this is not an av-attach link\n", argv
    assert desk.runner.calls == [] == desk.replaced
    assert [fields[:3] for fields in logged(desk)] == [["refused", "-", "link"]] * 4 + [["refused", "-", "scheme"]] * 3


@pytest.mark.pure
def test_each_run_leaves_one_log_line(desk, tmp_path):
    folder = worktree(tmp_path)
    link = attach.link(IDENTITY, folder, "codex", SESSION)
    assert isinstance(link, str), link  # what link answers: text, or a Refusal of the folder
    log = desk.home / ".local" / "state" / "av" / "attach.log"
    assert helper.main(["--window", link]) == 0
    assert helper.main(["--window", changed(link, "session", "not%20one")]) == 2
    opened, refused = (line.split("\t") for line in log.read_text().splitlines())
    assert opened[1:] == ["local", "linux", "codex", "0199aaaa"]
    assert refused[1:] == ["refused", "-", "session", "it is not a session id"]
    for when in (opened[0], refused[0]):
        time.strptime(when, "%Y-%m-%dT%H:%M:%S%z")  # the time, with its offset
    assert SESSION not in log.read_text() and "0199aaaa-" not in log.read_text()
    # The folder is the av server's state folder too, which keeps its token there: the owner's alone.
    assert stat.S_IMODE(log.parent.stat().st_mode) == 0o700

    # A run in place, a start link, a remote link, and a run no terminal opened for: one more line each.
    desk.terminal = True
    assert helper.main([link]) == 0
    assert helper.main([attach.link_start(IDENTITY, folder, "freebuff")]) == 0
    desk.terminal = False
    Path(desk.emulator).unlink()
    assert helper.main(["--window", link]) == 1
    elsewhere(desk)
    dt_remote(desk.home, "pi-av", IDENTITY.host)
    desk.terminal = True
    assert helper.main([SESSION_LINK]) == 0
    assert [line.split("\t")[1:] for line in log.read_text().splitlines()[2:]] == [
        ["local", "here", "codex", "0199aaaa"],
        ["local", "here", "freebuff", "start"],
        ["local", "-", "codex", "0199aaaa"],
        ["remote mac.tail1.ts.net", "here", "codex", "0199aaaa"],
    ]
    assert SESSION not in log.read_text()


@pytest.mark.pure
def test_a_pasted_command_runs_in_this_terminal(desk, tmp_path):
    folder = worktree(tmp_path)
    link = attach.link(IDENTITY, folder, "codex", SESSION)
    command = ["sh", "-c", f"cd '{folder}' && codex resume {SESSION}"]
    desk.terminal = True
    assert helper.main([link]) == 0
    assert desk.replaced == [command] and desk.runner.calls == []

    # --window opens a window from a terminal too: a link handler's run can have one (wsl.exe gives it a console).
    assert helper.main(["--window", link]) == 0
    assert desk.replaced == [command] and desk.runner.calls == [[desk.emulator, "-e", *command]]
    # An output that is no terminal has nowhere to run the command but a window.
    desk.terminal = False
    assert helper.main([link]) == 0
    assert desk.replaced == [command] and desk.runner.calls == [[desk.emulator, "-e", *command]] * 2


@pytest.mark.pure
def test_a_skipped_override_is_said(desk, tmp_path, capsys):
    link = attach.link(IDENTITY, worktree(tmp_path), "codex", SESSION)
    command = ["sh", "-c", f"cd '{tmp_path}/repo/.worktrees/task-1' && codex resume {SESSION}"]
    setting = desk.home / ".config" / "av" / "attach.json"
    setting.write_text('{"terminal": "rex"}\n')
    assert helper.main(["--window", link]) == 0
    assert desk.runner.calls == [[desk.emulator, "-e", *command]]
    assert capsys.readouterr().err == "av-attach: the terminal setting names rex, which is not installed here\n"

    # With WezTerm installed too, the setting decides: `linux` keeps this machine's own terminal, and
    # nothing is said; unset, or a file that holds no setting, is the dotfiles choice.
    wezterm = tmp_path / "bin" / "wezterm"
    wezterm.write_text("#!/bin/sh\n")
    wezterm.chmod(0o755)
    spawned = [str(wezterm), "cli", "--no-auto-start", "spawn", "--new-window", "--", *command]
    for held, opened in (('{"terminal": "linux"}', [desk.emulator, "-e", *command]), (None, spawned), ("{", spawned),
                         ("[]", spawned), ('{"terminal": 3}', spawned)):
        desk.runner.calls.clear()
        setting.unlink(missing_ok=True)
        if held is not None:
            setting.write_text(held)
        assert helper.main(["--window", link]) == 0, held
        assert desk.runner.calls == [opened], held
    assert capsys.readouterr().err == ""


@pytest.mark.pure
def test_what_cannot_start_is_said_not_raised(desk, tmp_path, monkeypatch, capsys):
    link = attach.link(IDENTITY, worktree(tmp_path), "codex", SESSION)

    def missing(command):
        raise FileNotFoundError(2, "No such file or directory")

    desk.terminal = True
    monkeypatch.setattr(helper, "_replace", missing)
    assert helper.main([link]) == 1
    assert capsys.readouterr().err == "av-attach: sh could not be started: No such file or directory\n"

    # A terminal that opens no window says why, and so does a machine with none.
    desk.terminal = False
    desk.runner.fails = {"x-terminal-emulator": (1, "cannot open display :0\n")}
    assert helper.main(["--window", link]) == 1
    said = "x-terminal-emulator opened no window: cannot open display :0"
    assert desk.runner.calls[-1] == ["notify-send", "av-attach", said]
    Path(desk.emulator).unlink()
    assert helper.main(["--window", link]) == 1
    assert "no terminal" in desk.runner.calls[-1][2]

    # A home where the machine id cannot be kept.
    (desk.home / ".config" / "av" / "machine-id").unlink()
    (desk.home / ".config" / "av").rmdir()
    (desk.home / ".config" / "av").write_text("a file where the folder would be\n")
    assert helper.main(["--window", link]) == 1
    assert "this machine's id" in desk.runner.calls[-1][2]


def test_the_helper_loads_no_server_code(tmp_path):
    """The helper as a program, on a link it refuses. PATH holds no notifier, so the refusal is on stderr
    beside the list of what was imported."""
    (tmp_path / "bin").mkdir()
    env = {"HOME": str(tmp_path), "PATH": str(tmp_path / "bin")}
    link = changed(SESSION_LINK, "session", "not%20one")
    done = subprocess.run([sys.executable, "-B", "-X", "importtime", str(HELPER), "--window", link], env=env,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 2, done.stderr
    assert done.stderr.splitlines()[-1] == "av-attach: the link is refused (session): it is not a session id"
    loaded = {line.rpartition("|")[2].strip() for line in done.stderr.splitlines() if line.startswith("import time:")}
    assert {"avlib.attach", "attachlib.launchers", "attachlib.machine"} <= loaded
    assert not loaded & {"avlib.server", "avlib.act", "avlib.board"}
    (line,) = (tmp_path / ".local" / "state" / "av" / "attach.log").read_text().splitlines()
    assert line.split("\t")[1:] == ["refused", "-", "session", "it is not a session id"]


def test_on_a_real_terminal_the_command_takes_the_helpers_place(tmp_path):
    """The helper as a program on a pseudo-terminal, so the two things the other tests replace are real:
    its output is a terminal, and the command runs in its place. A stub codex writes down how it ran."""
    folder, plain, out = worktree(tmp_path), tmp_path / "a repo", tmp_path / "out"
    (plain / ".git").mkdir(parents=True)
    (tmp_path / "home" / ".config" / "av").mkdir(parents=True)
    (tmp_path / "home" / ".config" / "av" / "machine-id").write_text(IDENTITY.machine + "\n")
    codex = tmp_path / "stubs" / "codex"
    codex.parent.mkdir()
    codex.write_text('#!/bin/sh\n{ echo "$$ $PPID"; pwd; printf "%s\\n" "$@"; } >"$OUT"\n')
    codex.chmod(0o755)
    env = {"HOME": str(tmp_path / "home"), "PATH": f"{codex.parent}:/bin:/usr/bin", "OUT": str(out)}

    def pasted(where: Path, typed: bytes) -> subprocess.Popen:
        """Run av-attach '<link>' for a link to `where`, with `typed` waiting on the terminal's keyboard."""
        keyboard, terminal = pty.openpty()
        try:
            os.write(keyboard, typed)
            link = attach.link(IDENTITY, where, "codex", SESSION)
            assert isinstance(link, str), link  # what link answers: text, or a Refusal of the folder
            done = subprocess.Popen([sys.executable, "-B", str(HELPER), link], env=env, stdin=terminal, stdout=terminal,
                                    stderr=terminal)
            done.wait(60)
        finally:
            os.close(keyboard)
            os.close(terminal)
        return done

    # A folder that is no worktree is asked about on the terminal, and any answer but y runs nothing.
    assert pasted(plain, b"n\n").returncode == 1 and not out.exists()
    ran = pasted(folder, b"")
    assert ran.returncode == 0
    pids, where, *words = out.read_text().splitlines()
    assert os.path.samefile(where, folder) and words == ["resume", SESSION]
    # No process between the helper and the command: sh took the helper's place, and codex is sh's child or sh itself.
    assert str(ran.pid) in pids.split()
    log = [line.split("\t")[1:] for line in (tmp_path / "home/.local/state/av/attach.log").read_text().splitlines()]
    assert log == [["local", "declined", "codex", "0199aaaa"], ["local", "here", "codex", "0199aaaa"]]
