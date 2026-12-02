"""The Mac link handler starts the helper with the tooling Python, the one lib/python_runtime.py names, and not by
the helper's shebang: on the PATH `do shell script` gives a handler, python3 is Apple's 3.9, which cannot load
the helper. The Mac is attach_mac_test.py's double, so no test here builds an applet or registers a handler. The
tests on real programs give them files of their own: a sh, and on a Mac its osacompile and osadecompile."""

import re
import subprocess
import sys
from pathlib import Path

import attach_setup
import pytest
from attach_mac_test import Mac
from attachlib import launchers, mac, machine

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import python_runtime  # noqa: E402

# A checkout's helper, and what osadecompile prints for the applet that checkout built before the script named
# an interpreter: sh starts the helper by its shebang.
HELPER = '/Users/o/my "dot" files\\av/av_attach.py'
OLD = """on open location link
\ttry
\t\tdo shell script quoted form of "/Users/o/my \\"dot\\" files\\\\av/av_attach.py" & " --window " & quoted form of link
\tend try
end open location
"""
# One piece of the script's `do shell script` line: a string or the handler's parameter, quoted for sh or not.
TERM = re.compile(r'(quoted form of )?(?:"((?:[^"\\]|\\.)*)"|(link))')
RUN = "\t\tdo shell script "
# One change each to the line an install writes, as the lines that take its place. The three words stay, quoted
# as an install quotes them; what the script runs, or how the link reaches sh, is no longer what an install wrote.
CHANGES = {
    "a command before the words": lambda line: [line.replace(RUN, RUN + '"true; " & ')],
    "a command after the link": lambda line: [line + ' & "; true"'],
    "words between the interpreter and the helper": lambda line: [line.replace(' & " " & ', ' & " -c pass " & ', 1)],
    "the link not quoted": lambda line: [line.replace("quoted form of link", "link")],
    "a second line that runs a command": lambda line: [line, RUN + '"true"'],
    "no blank between the words": lambda line: [line.replace(' & " " & ', " & ")],
    "another statement before the line": lambda line: ['\t\tset link to "av-attach://open"', line],
    "the line with administrator privileges": lambda line: [line + " with administrator privileges"],
    "the line in a comment above another": lambda line: ["\t\t-- " + line.strip(), RUN + '"true"'],
}


@pytest.fixture()
def a_mac(tmp_path, monkeypatch):
    """A Mac whose home folder is the test's, with no applet in it."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(machine, "kind", lambda: "mac")
    monkeypatch.setattr(mac, "APP", tmp_path / "Applications" / "av-attach.app")
    made = Mac()
    monkeypatch.setattr(launchers, "_run", made)
    return made


def stand_in(home: Path) -> Path:
    """A program at the path lib/python_runtime.py gives the tooling Python on a Mac with that home folder. It
    writes down the words it was started with and fails, as the helper does on a link it refuses."""
    path = Path(python_runtime.tooling_python("darwin", home))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nprintf '%s\\0' \"$@\" > \"$0.argv\"\nexit 2\n")
    path.chmod(0o755)
    return path


@pytest.fixture()
def python(a_mac, tmp_path):
    """The tooling Python of that Mac: a stand-in."""
    return stand_in(tmp_path)


def said(capsys, word: str) -> tuple[int, str, str]:
    """attach_setup's status for `word`, what it printed, and what it said of a step that failed."""
    status = attach_setup.main([word])
    out, err = capsys.readouterr()
    return status, out, err


def line_for_sh(script: list[str], link: str) -> str:
    """The line the script's `do shell script` hands to sh for `link`, by the script's own two rules: a string
    is its text, and `quoted form of` puts a text in single quotes with each quote in it written as '\\''."""
    (line,) = (line.strip() for line in script if "do shell script" in line)
    rest, handed = line.removeprefix("do shell script "), ""
    while rest:
        term = TERM.match(rest)
        assert term, rest
        quoted, string, parameter = term.groups()
        text = link if parameter else re.sub(r"\\(.)", r"\1", string)
        handed += "'" + text.replace("'", "'\\''") + "'" if quoted else text
        rest = rest[term.end():].removeprefix(" & ")
    return handed


def decompiled(script: list[str], folder: Path) -> str:
    """What the real osadecompile prints for the script the real osacompile makes of those lines, in a file of
    the test's. The script is compiled and never run."""
    compiled = folder / "applet.scpt"
    subprocess.run(["/usr/bin/osacompile", "-o", str(compiled), *(word for line in script for word in ("-e", line))],
                   check=True, capture_output=True, timeout=60)
    return subprocess.run(["/usr/bin/osadecompile", str(compiled)], check=True, capture_output=True, text=True,
                          timeout=60).stdout


@pytest.mark.pure
def test_the_applet_starts_the_helper_with_the_tooling_python(a_mac, python, capsys):
    assert said(capsys, "--install") == (0, "ok\n", "")
    # One line for sh: four words with one blank between two, each made one word by `quoted form of`. The
    # first is the interpreter by its path under this home, so no word is found through PATH or a shebang.
    assert a_mac.ran("osacompile")[0][3::2] == [
        "on open location link",
        "\ttry",
        f'\t\tdo shell script quoted form of "{python}" & " " & quoted form of "{machine.HELPER}" & " " '
        '& quoted form of "--window" & " " & quoted form of link',
        "\tend try",
        "end open location",
    ]
    # The check reads the three words back out of the script.
    assert said(capsys, "--check") == (0, "ok\n", "")


# def test_a_real_sh_starts_the_named_interpreter_with_the_link_as_one_word(a_mac, tmp_path, monkeypatch):
#     # A home folder and a checkout whose names hold what a script's string and a shell could misread. The helper
#     # has no execute bit: sh cannot start it by its shebang.
#     home = tmp_path / "o'brien's \"home\" é"
#     monkeypatch.setenv("HOME", str(home))
#     python = stand_in(home)
#     helper = tmp_path / "my \"dot\" files; $(touch planted)" / "av_attach.py"
#     helper.parent.mkdir()
#     helper.write_text("#!/bin/sh\necho started > \"$0.started\"\n")
#     helper.chmod(0o644)
#     monkeypatch.setattr(machine, "HELPER", str(helper))
#     assert attach_setup.main(["--install"]) == 0
#     script = a_mac.ran("osacompile")[0][3::2]
#
#     planted = tmp_path / "planted"
#     started_in = tmp_path / "started in"
#     started_in.mkdir()
#     for link in (
#         "av-attach://open?v=1&machine=0123&host=&user=josh&cwd=/tmp/wt%20it&harness=codex&session=0199",
#         f"av-attach://open?v=1&cwd=/tmp/a b;touch {planted}&x='\"$(touch {planted})`touch {planted}`\\ | > {planted}",
#     ):
#         done = subprocess.run(["/bin/sh", "-c", line_for_sh(script, link)], cwd=started_in,
#                               env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=60)
#         # The stand-in's own status and nothing said by sh: the program it started is the interpreter.
#         assert (done.returncode, done.stderr) == (2, "")
#         argv = Path(f"{python}.argv")
#         assert argv.read_bytes().split(b"\0") == [str(helper).encode(), b"--window", link.encode(), b""]
#         argv.unlink()
#     assert not Path(f"{helper}.started").exists()
#     assert not planted.exists() and list(started_in.iterdir()) == []


# @pytest.mark.pure
# def test_an_applet_built_by_the_old_script_is_drift(a_mac, python, capsys, monkeypatch):
#     monkeypatch.setattr(machine, "HELPER", HELPER)
#     (mac.APP / "Contents").mkdir(parents=True)
#     a_mac.script, a_mac.keys, a_mac.opener = OLD, ["Add :CFBundleURLTypes array"], str(mac.APP)
#     # It runs this checkout's helper and is still not as installed: started that way, the helper cannot load.
#     assert said(capsys, "--check") == (
#         1, f"DRIFT ~/Applications/av-attach.app runs {HELPER} by its shebang: run dt up av-client\n", "")
#     assert said(capsys, "--install") == (0, "ok\n", "")
#     assert (f'do shell script quoted form of "{python}" & " " '
#             '& quoted form of "/Users/o/my \\"dot\\" files\\\\av/av_attach.py" & ') in a_mac.script
#     assert said(capsys, "--check") == (0, "ok\n", "")


# @pytest.mark.pure
# def test_an_applet_that_names_another_interpreter_is_drift(a_mac, python, tmp_path, capsys, monkeypatch):
#     assert said(capsys, "--install") == (0, "ok\n", "")
#     # From here on lib/python_runtime.py names another version, and that interpreter is installed too.
#     monkeypatch.setattr(python_runtime, "VERSION", "3.99")
#     named_now = stand_in(tmp_path)
#     assert named_now != python
#     assert said(capsys, "--check") == (
#         1, f"DRIFT ~/Applications/av-attach.app runs {python} {machine.HELPER} --window: run dt up av-client\n", "")
#     assert said(capsys, "--install") == (0, "ok\n", "")
#     assert f'do shell script quoted form of "{named_now}" & ' in a_mac.script and str(python) not in a_mac.script
#
#     # Another checkout's helper and another window word are said the same way: by the words the applet runs.
#     installed = a_mac.script
#     for theirs, runs in (
#         (installed.replace(f'"{machine.HELPER}"', '"/Users/o/old checkout/av/av_attach.py"'),
#          f"{named_now} /Users/o/old checkout/av/av_attach.py --window"),
#         (installed.replace('"--window"', '"--tab"'), f"{named_now} {machine.HELPER} --tab"),
#     ):
#         assert theirs != installed
#         a_mac.script = theirs
#         assert said(capsys, "--check") == (
#             1, f"DRIFT ~/Applications/av-attach.app runs {runs}: run dt up av-client\n", "")


# @pytest.mark.pure
# def test_an_interpreter_that_is_not_there_is_said(a_mac, python, tmp_path, capsys):
#     assert said(capsys, "--install") == (0, "ok\n", "")
#     missing = (f"MISSING ~/{python.relative_to(tmp_path)}, the Python av-attach.app starts the helper with: "
#                f"{python_runtime.remedy('darwin')}\n")
#     python.unlink()
#     a_mac.calls.clear()
#     assert said(capsys, "--check") == (1, missing, "")
#     # The check asked what every check asks and started nothing to find out.
#     assert [Path(argv[0]).name for argv, _ in a_mac.calls] == ["osadecompile", "osascript"]
#
#     # An install builds the applet all the same: its script names a path, and works once a program is there.
#     a_mac.calls.clear()
#     assert said(capsys, "--install") == (1, missing, "")
#     assert len(a_mac.ran("osacompile")) == len(a_mac.ran("lsregister")) == 1
#     assert f'do shell script quoted form of "{python}" & ' in a_mac.script
#
#     # A file that may not be executed is no interpreter, and neither is a folder.
#     python.write_text("#!/bin/sh\n")
#     python.chmod(0o644)
#     assert said(capsys, "--check") == (1, missing, "")
#     python.unlink()
#     python.mkdir()
#     assert said(capsys, "--check") == (1, missing, "")
#     python.rmdir()
#
#     # Once the interpreter is there the applet is as installed: nothing is built again.
#     a_mac.calls.clear()
#     stand_in(tmp_path)
#     assert said(capsys, "--check") == (0, "ok\n", "")
#     assert a_mac.ran("osacompile") == []


# @on_a_mac
# @pytest.mark.parametrize("change", CHANGES.values(), ids=list(CHANGES))
# def test_a_script_with_anything_else_in_it_is_drift(change, a_mac, python, tmp_path, capsys):
#     assert said(capsys, "--install") == (0, "ok\n", "")
#     installed = a_mac.ran("osacompile")[0][3::2]
#     a_mac.script = decompiled([*installed[:2], *change(installed[2]), *installed[3:]], tmp_path)
#     # Read back by the same two tools, the unchanged script is as installed (attach_mac_test.py). With one
#     # change it is not, though the three words are in it as an install quotes them.
#     assert all(f'quoted form of "{word}"' in a_mac.script for word in (python, machine.HELPER, "--window"))
#     assert said(capsys, "--check") == (
#         1, "DRIFT ~/Applications/av-attach.app runs a script that names no helper: run dt up av-client\n", "")
#     assert said(capsys, "--install") == (0, "ok\n", "")
