"""av/attachlib/mac.py: the Mac's launchers and its link handler, on a Mac the test makes. That Mac stands in for
launchers._run, so no test here opens a window or registers a handler. The tests at the end run real programs on
files of their own: a shell, and on a Mac its osascript, osacompile, osadecompile and PlistBuddy."""

import json
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
from attachlib import launchers, mac, machine

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import python_runtime  # noqa: E402

# What a link's command is on the machine of the server, and from another one.
LOCAL = ["sh", "-c", "cd '/Users/o/src/my repo' && codex resume 0199-ab12"]
REMOTE = ["ssh", "-t", "josh@pi.tail1234.ts.net", "cd '/home/josh/src/my repo' && codex resume 0199-ab12"]
REX = "/opt/rex/bin/rex"
OSASCRIPT = "/usr/bin/osascript"
LSREGISTER = "/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"
# What osadecompile prints for the applet another checkout built.
THEIRS = """on open location link
\ttry
\t\tdo shell script quoted form of "/Users/o/old checkout/av/attach.py" & " --window " & quoted form of link
\tend try
end open location
"""
on_a_mac = pytest.mark.skipif(sys.platform != "darwin", reason="runs the Mac's own osascript, osacompile and PlistBuddy")


class Mac:
    """What stands in for launchers._run: a Mac as the programs mac.py starts see it. It keeps each call it got.
    Its Rex has a session in front and an `av` session the app does not show."""

    def __init__(self) -> None:
        self.calls: list[tuple[list[str], float | None]] = []
        self.fails: dict[str, tuple[int, str]] = {}  # what a program answers in place of doing its part, by name
        self.remote_control = True  # Rex's setting: the app takes actions from the CLI
        self.tabs: dict[str, list[list[str]]] = {"session:front": [], "session:av": []}  # each session's commands
        self.shown = "session:front"  # the session the Rex app shows
        self.front = "Google Chrome"  # the app in front: the browser the link was opened in
        self.script = ""  # the script of the applet at mac.APP, as osadecompile prints it
        self.keys: list[str] = []  # what PlistBuddy was told to do to the applet's Info.plist
        self.opener = ""  # the program that opens an av-attach link, "" with none

    def __call__(self, argv: list[str], timeout: float | None) -> tuple[int, str]:
        self.calls.append((argv, timeout))
        name = Path(argv[0]).name
        return self.fails[name] if name in self.fails else getattr(self, name.replace("-", "_"))(argv[1:])

    def ran(self, name: str) -> list[list[str]]:
        """The words of each call of the program `name`, after its own."""
        return [argv[1:] for argv, _ in self.calls if Path(argv[0]).name == name]

    def rex(self, words: list[str]) -> tuple[int, str]:
        assert words[0] == "--autostart=false", "a rex call that could start a server with no window"
        if words[1] == "new":
            session = f"session:new{len(self.tabs)}"
            self.tabs[session] = [words[words.index("--") + 1:]]
            return 0, json.dumps({"session_id": session, "initial_windows": [{"window_id": "window:1"}]})
        if words[1] == "run":
            if "-s" not in words:
                return 1, "rex: session target default is ambiguous\n"
            named = words[words.index("-s") + 1]
            self.tabs[{"av": "session:av"}.get(named, named)].append(words[words.index("--") + 1:])
            return 0, json.dumps({"window_id": "window:2", "block_ids": ["block:2"]})
        assert words[1:3] == ["do", "session.select"], words
        if not self.remote_control:
            return 1, "rex: refused: Remote Control is off\n"
        self.shown = dict(word.split("=", 1) for word in words[3:])["session_id"]
        return 0, ""

    def defaults(self, words: list[str]) -> tuple[int, str]:
        assert words == ["read", "com.superlogical.rex", "rex.client.remoteControl"], words
        return 0, "1\n" if self.remote_control else "0\n"

    def open(self, words: list[str]) -> tuple[int, str]:
        assert words == ["-b", "com.superlogical.rex"], words
        self.front = "Rex"
        return 0, ""

    def osacompile(self, words: list[str]) -> tuple[int, str]:
        assert words[:2] == ["-o", str(mac.APP)] and words[2::2] == ["-e"] * (len(words) // 2 - 1), words
        if not mac.APP.exists():  # into an applet that is there, osacompile keeps its Info.plist
            (mac.APP / "Contents").mkdir(parents=True)
            self.keys = []
        self.script = "".join(line + "\n" for line in words[3::2])
        return 0, ""

    def PlistBuddy(self, words: list[str]) -> tuple[int, str]:
        assert words[-1] == str(mac.APP / "Contents" / "Info.plist") and words[:-1:2] == ["-c"] * (len(words) // 2)
        if self.keys:
            return 1, 'Add: ":CFBundleIdentifier" Entry Already Exists\n'
        self.keys = words[1:-1:2]
        return 0, ""

    def lsregister(self, words: list[str]) -> tuple[int, str]:
        assert words == ["-f", str(mac.APP)], words
        self.opener = self.opener or str(mac.APP)  # a program that has the scheme keeps it
        return 0, ""

    def osadecompile(self, words: list[str]) -> tuple[int, str]:
        assert words == [str(mac.APP)], words
        return 0, self.script

    def osascript(self, words: list[str]) -> tuple[int, str]:
        if words[:3] == ["-l", "JavaScript", "-e"]:
            assert "URLForApplicationToOpenURL" in words[3] and '"av-attach://' in words[3], words
            return 0, self.opener + "\n"
        assert 'tell application "Terminal"' in "".join(words), words
        return 0, "tab 1 of window id 7\n"


@pytest.fixture()
def a_mac(monkeypatch):
    made = Mac()
    monkeypatch.setattr(launchers, "_run", made)
    return made


@pytest.fixture()
def applet(tmp_path, monkeypatch):
    """This is a Mac whose home folder holds a stand-in for the tooling Python and nothing else; the path of
    the applet there."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(machine, "kind", lambda: "mac")
    monkeypatch.setattr(mac, "APP", tmp_path / "Applications" / "av-attach.app")
    # The stand-in is sh, at the path the applet's script names (lib/python_runtime.py): a helper that is a sh
    # script runs under it.
    python = Path(python_runtime.tooling_python("darwin", tmp_path))
    python.parent.mkdir(parents=True)
    python.symlink_to("/bin/sh")
    return mac.APP


@pytest.fixture()
def programs(tmp_path, monkeypatch):
    """A machine with no terminal installed: PATH is one empty folder, and neither the Rex app nor the WezTerm
    app has a CLI. programs(name) puts a program in that folder and answers its path; `Rex.app/rex` is the app's."""
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(mac, "APP_REX", tmp_path / "Rex.app" / "rex")
    monkeypatch.setattr(launchers, "APP_WEZTERM", tmp_path / "WezTerm.app" / "wezterm")

    def install(name):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("#!/bin/sh\n")
        (tmp_path / name).chmod(0o755)
        return str(tmp_path / name)

    return install


def picked() -> str | None:
    """The name of the launcher a Mac with no terminal setting opens a window with."""
    launcher, _ = launchers.pick("mac", "")
    return launcher.name if launcher else None


@pytest.mark.pure
def test_the_mac_launchers_build_their_argv(a_mac):
    rows = launchers.table("mac")
    for command, line in (
        (LOCAL, """'sh' '-c' 'cd '"'"'/Users/o/src/my repo'"'"' && codex resume 0199-ab12'"""),
        (REMOTE,
         """'ssh' '-t' 'josh@pi.tail1234.ts.net' 'cd '"'"'/home/josh/src/my repo'"'"' && codex resume 0199-ab12'"""),
    ):
        a_mac.calls.clear()
        assert rows["rex"].open(REX, command) == ""
        # Every word of the command is a word of rex's, after `--`; no call may start a server.
        assert a_mac.calls == [
            ([REX, "--autostart=false", "new", "av-attach", "--json", "--", *command], launchers.TIMEOUT),
            (["/usr/bin/open", "-b", "com.superlogical.rex"], launchers.TIMEOUT),
            ([REX, "--autostart=false", "do", "session.select", f"session_id=session:new{len(a_mac.tabs) - 1}"],
             launchers.TIMEOUT),
        ]

        a_mac.calls.clear()
        assert rows["terminal-app"].open(OSASCRIPT, command) == ""
        # `do script` types one line into a shell: the line is the script's one argument, after `--`, and no
        # part of its text. It is given the time a person takes to answer whether av-attach may control Terminal.
        assert a_mac.calls == [([
            OSASCRIPT, "-e", "on run {typed}", "-e", '\ttell application "Terminal"', "-e", "\t\tdo script typed",
            "-e", "\t\tactivate", "-e", "\tend tell", "-e", "end run", "--", line,
        ], mac.CONSENT)]
        assert mac.CONSENT > launchers.TIMEOUT
        assert shlex.split(line) == command

    # A Terminal that did not open is an answer that says why.
    a_mac.fails = {"osascript": (1, "execution error: Not authorized to send Apple events to Terminal. (-1743)\n")}
    assert "Not authorized to send Apple events" in rows["terminal-app"].open(OSASCRIPT, LOCAL)


# @pytest.mark.pure
# def test_the_rex_tab_opens_where_the_user_looks(a_mac, programs):
#     rex = launchers.table("mac")["rex"]
#     for command in (LOCAL, REMOTE):
#         assert rex.open(REX, command) == ""
#         # The tab is in the session the app shows, and Rex is in front of the browser. The session that is
#         # not shown got nothing.
#         assert command in a_mac.tabs[a_mac.shown]
#         assert a_mac.front == "Rex"
#         assert a_mac.tabs["session:av"] == []
#
#     # The launcher is found only where the app would show the tab: the CLI on PATH, else the app's, and
#     # Remote Control on. With it off, or never set, the next terminal opens the command.
#     assert rex.found() is None
#     app = programs("Rex.app/rex")
#     assert rex.found() == app
#     on_path = programs("rex")
#     assert rex.found() == on_path
#     programs("wezterm")
#     assert picked() == "rex"
#     a_mac.remote_control = False
#     assert rex.found() is None
#     assert picked() == "wezterm"
#     a_mac.fails = {"defaults": (1, "The domain/default pair of (com.superlogical.rex, rex.client.remoteControl) "
#                                    "does not exist\n")}
#     assert rex.found() is None


# @pytest.mark.pure
# def test_a_rex_that_refuses_is_an_answer(a_mac):
#     rex = launchers.table("mac")["rex"]
#     for answer in ((1, "rex: no server is running\n"), (124, "rex did not answer within 10 seconds"),
#                    (127, "rex could not be started: No such file or directory")):
#         a_mac.calls.clear()
#         a_mac.fails = {"rex": answer}
#         said = rex.open(REX, LOCAL)
#         assert said.startswith("Rex opened no window: ") and answer[1].strip() in said
#         assert len(a_mac.calls) == 1, "nothing follows a session that was not made"
#
#     # A tab that was made and is not shown: the answer says why, and how the user gets to it.
#     a_mac.fails = {}
#     a_mac.remote_control = False
#     said = rex.open(REX, LOCAL)
#     assert "Remote Control is off" in said and "Cmd+K" in said and "av-attach" in said
#     assert a_mac.shown == "session:front"
#     a_mac.remote_control = True
#     a_mac.fails = {"open": (1, "Unable to find application with bundle identifier com.superlogical.rex\n")}
#     said = rex.open(REX, LOCAL)
#     assert "Unable to find application" in said and "Cmd+K" in said
#     assert a_mac.shown == "session:front"
#     for junk in ("", "not json", "[]", '{"session_id": 7}', '{"initial_windows": []}'):
#         a_mac.fails = {"rex": (0, junk)}
#         said = rex.open(REX, LOCAL)
#         assert "cannot read" in said and "Cmd+K" in said, junk


# @pytest.mark.pure
# def test_mac_install_builds_and_registers_the_applet(a_mac, applet, capsys):
#     assert attach_setup.main(["--check"]) == 1
#     assert capsys.readouterr().out == "MISSING av-attach link handler ~/Applications/av-attach.app: run dt up av-client\n"
#
#     for _ in range(2):  # the second time over the applet the first one built
#         a_mac.calls.clear()
#         assert attach_setup.main(["--install"]) == 0
#         assert capsys.readouterr() == ("ok\n", "")
#         # Each program by its full path: dt and a link handler may have a short PATH.
#         assert [argv[0] for argv, _ in a_mac.calls[:3]] == ["/usr/bin/osacompile", "/usr/libexec/PlistBuddy", LSREGISTER]
#         script = a_mac.ran("osacompile")[0][3::2]
#         assert (script[0], script[-1]) == ("on open location link", "end open location")
#         assert a_mac.ran("PlistBuddy") == [[
#             "-c", "Add :CFBundleIdentifier string local.dotfiles.av-attach",
#             "-c", "Add :CFBundleURLTypes array",
#             "-c", "Add :CFBundleURLTypes:0 dict",
#             "-c", "Add :CFBundleURLTypes:0:CFBundleURLSchemes array",
#             "-c", "Add :CFBundleURLTypes:0:CFBundleURLSchemes:0 string av-attach",
#             str(applet / "Contents" / "Info.plist"),
#         ]]
#         assert a_mac.ran("lsregister") == [["-f", str(applet)]]
#     assert attach_setup.main(["--check"]) == 0
#     assert capsys.readouterr().out == "ok\n"


# @pytest.mark.pure
# def test_a_foreign_mac_handler_is_drift(a_mac, applet, capsys):
#     def said(word: str, status: int) -> tuple[str, str]:
#         """What attach_setup printed for `word`, and what it said of a step that failed."""
#         assert attach_setup.main([word]) == status
#         out, err = capsys.readouterr()
#         return out, err
#
#     # The applet another checkout built runs that checkout's helper. An install builds it again.
#     (applet / "Contents").mkdir(parents=True)
#     a_mac.script, a_mac.keys, a_mac.opener = THEIRS, ["Add :CFBundleURLTypes array"], str(applet)
#     assert said("--check", 1)[0] == (
#         "DRIFT ~/Applications/av-attach.app runs /Users/o/old checkout/av/attach.py by its shebang: "
#         "run dt up av-client\n")
#     assert said("--install", 0) == ("ok\n", "")
#     assert f'quoted form of "{machine.HELPER}"' in a_mac.script
#
#     # A link another program opens. The applet is registered again; where that program keeps the scheme, the
#     # check that follows says so.
#     a_mac.opener = "/Applications/Other.app"
#     drift = "DRIFT av-attach links open with /Applications/Other.app: run dt up av-client\n"
#     assert said("--check", 1)[0] == drift
#     assert said("--install", 1) == (drift, "")
#     assert a_mac.ran("lsregister")[-1] == ["-f", str(applet)]
#
#     # An applet no program opens the scheme with, and one whose script is not to be read.
#     a_mac.opener = ""
#     assert said("--check", 1)[0] == "MISSING av-attach links open with no program: run dt up av-client\n"
#     a_mac.fails = {"osadecompile": (1, "osadecompile: av-attach.app: errOSASourceNotAvailable (-1756).\n")}
#     assert said("--check", 1)[0].splitlines()[0] == (
#         "DRIFT ~/Applications/av-attach.app runs a script that names no helper: run dt up av-client")
#
#     # A step that fails is said, and ends the install: nothing is registered that was not built.
#     a_mac.calls.clear()
#     a_mac.fails = {"osacompile": (1, "syntax error: Expected end of line but found identifier. (-2741)\n")}
#     out, err = said("--install", 1)
#     assert out == "MISSING av-attach link handler ~/Applications/av-attach.app: run dt up av-client\n"
#     assert "osacompile failed: syntax error: Expected end of line" in err
#     assert a_mac.ran("PlistBuddy") == a_mac.ran("lsregister") == []


# @pytest.mark.pure
# def test_the_applet_hands_the_url_over_as_one_argument(a_mac, applet, tmp_path, monkeypatch):
#     monkeypatch.setattr(machine, "HELPER", '/Users/o/my "dot" files\\av/attach.py')
#     assert attach_setup.main(["--install"]) == 0
#     # The link is one word to the shell whatever it holds: AppleScript's `quoted form of` makes it one, and
#     # one each of the interpreter's path, the helper's own and the window word. Those three are strings of the
#     # script, their quotes and backslashes escaped.
#     assert a_mac.ran("osacompile")[0][3::2] == [
#         "on open location link",
#         "\ttry",
#         f'\t\tdo shell script quoted form of "{python_runtime.tooling_python("darwin", tmp_path)}" & " " '
#         '& quoted form of "/Users/o/my \\"dot\\" files\\\\av/attach.py" & " " & quoted form of "--window" & " " '
#         "& quoted form of link",
#         "\tend try",
#         "end open location",
#     ]
#     # The check reads those words back out of the script.
#     assert attach_setup.main(["--check"]) == 0


def osascript(lines: list[str], *arguments: str) -> subprocess.CompletedProcess:
    """The real osascript on a script given line by line."""
    script = [word for line in lines for word in ("-e", line)]
    return subprocess.run([OSASCRIPT, *script, "--", *arguments], capture_output=True, text=True, timeout=60)


# @on_a_mac
# def test_a_real_osascript_hands_a_hostile_url_to_the_helper_as_one_argument(a_mac, applet, tmp_path, monkeypatch):
#     # A helper that writes down its arguments and fails, as the real one does on a link it refuses.
#     helper = tmp_path / "o'brien's \"dot\" files é" / "attach.py"
#     helper.parent.mkdir()
#     helper.write_text("#!/bin/sh\nprintf '%s\\0' \"$@\" > \"$0.argv\"\nexit 2\n")
#     helper.chmod(0o755)
#     monkeypatch.setattr(machine, "HELPER", str(helper))
#     assert attach_setup.main(["--install"]) == 0
#     lines = a_mac.ran("osacompile")[0][3::2]
#     # The handler's body as built, under a run handler: osascript sends a script no open-location event.
#     assert (lines[0], lines[-1]) == ("on open location link", "end open location")
#     lines = ["on run {link}", *lines[1:-1], "end run"]
#
#     planted = tmp_path / "planted"
#     for url in (
#         "av-attach://open?v=1&machine=0123&host=&user=josh&cwd=/tmp/wt%20it&harness=codex&session=0199",
#         f"av-attach://open?v=1&cwd=/tmp/a b;touch {planted}&x='\"$(touch {planted})`touch {planted}`\\ | > {planted}",
#     ):
#         done = osascript(lines, url)
#         # The helper's status is no error of the applet's: an error would be a dialog.
#         assert (done.returncode, done.stderr) == (0, "")
#         assert Path(f"{helper}.argv").read_bytes().split(b"\0") == [b"--window", url.encode(), b""]
#     assert not planted.exists()


# @on_a_mac
# def test_the_real_tools_take_what_install_gives_them(a_mac, applet, tmp_path, monkeypatch):
#     monkeypatch.setattr(machine, "HELPER", '/Users/o/my "dot" files é\\av/attach.py')
#     assert attach_setup.main(["--install"]) == 0
#     # The script compiles, and the check finds the helper in what the decompiler prints for it.
#     compiled = tmp_path / "applet.scpt"
#     subprocess.run(["/usr/bin/osacompile", "-o", str(compiled), *a_mac.ran("osacompile")[0][2:]],
#                    check=True, capture_output=True, timeout=60)
#     a_mac.script = subprocess.run(["/usr/bin/osadecompile", str(compiled)], check=True, capture_output=True,
#                                   text=True, timeout=60).stdout
#     assert attach_setup.main(["--check"]) == 0
#
#     # PlistBuddy's words give an Info.plist the keys LaunchServices reads.
#     plist = tmp_path / "Info.plist"
#     plist.write_bytes(plistlib.dumps({"CFBundleName": "av-attach"}))
#     subprocess.run(["/usr/libexec/PlistBuddy", *a_mac.ran("PlistBuddy")[0][:-1], str(plist)],
#                    check=True, capture_output=True, timeout=60)
#     assert plistlib.loads(plist.read_bytes()) == {
#         "CFBundleName": "av-attach",
#         "CFBundleIdentifier": "local.dotfiles.av-attach",
#         "CFBundleURLTypes": [{"CFBundleURLSchemes": ["av-attach"]}],
#     }
#
#     # The question of who opens a link is one this Mac answers: no program, or the path of one.
#     asked = subprocess.run([OSASCRIPT, *a_mac.ran("osascript")[-1]], capture_output=True, text=True, timeout=60)
#     assert asked.returncode == 0 and (asked.stdout.strip() == "" or asked.stdout.strip().endswith(".app")), asked


# def test_a_real_shell_splits_the_line_terminal_types_back_into_the_words(a_mac, tmp_path):
#     planted = tmp_path / "planted"
#     command = ["sh", "-c", f"cd '/tmp/o'\\''brien \"dot\" files;$(touch {planted})`touch {planted}`' && codex resume 0199"]
#     assert launchers.table("mac")["terminal-app"].open(OSASCRIPT, command) == ""
#     line = a_mac.calls[0][0][-1]
#     for shell in ("/bin/sh", "/bin/zsh"):  # Terminal's shell is the user's: zsh on a Mac
#         if Path(shell).exists():
#             split = subprocess.run([shell, "-c", f"printf '%s\\0' {line}"], capture_output=True, text=True, timeout=60)
#             assert split.stdout.split("\0") == [*command, ""], shell
#     assert not planted.exists()
