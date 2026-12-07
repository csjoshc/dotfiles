"""The Windows link handler of av-attach, installed and used with the real runner: av/attach_setup.py writes
it through a reg.exe that is a file on PATH here, and the command it registered is run the way Windows would
run it, through a wsl.exe that is another, with links no page should get past it.

This is the Linux half of the boundary: the registered command, split by the rules Windows documents for the
words of a command line, starts the helper and gives it the link as one word. That the Windows shell and
wsl.exe split a real command line by those rules is seen on Windows only.
"""

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "av"))

import attach_setup
from attachlib import machine, wsl

KEY = r"HKCU\Software\Classes\av-attach"

# reg.exe: `add` and `query` as reg.exe takes them, over the JSON file $AV_TEST_REGISTRY, answered the way
# reg.exe is expected to.
REG = r'''
import json, os, sys
store = os.environ["AV_TEST_REGISTRY"]
keys = json.load(open(store)) if os.path.exists(store) else {}
verb, key, *words = sys.argv[1:]
name = "" if "/ve" in words else words[words.index("/v") + 1]
if verb == "query":
    if name not in keys.get(key, {}):
        sys.exit("ERROR: The system was unable to find the specified registry key or value.")
    print(f"\n{key.replace('HKCU', 'HKEY_CURRENT_USER')}\n    {name or '(Default)'}    REG_SZ    {keys[key][name]}\n")
elif verb == "add" and "/f" in words:  # without /f reg.exe asks before it replaces a value
    keys.setdefault(key, {})[name] = words[words.index("/d") + 1] if "/d" in words else ""
    json.dump(keys, open(store, "w"))
else:
    sys.exit(f"ERROR: Invalid syntax: {sys.argv[1:]}")
'''

# wsl.exe. Windows hands a program its command line as one string, so this takes one. Its own options are
# read word by word as they are written, since wsl.exe takes no quote off a distro's name
# (WINDOWS_FOOTGUNS.md); what follows -e is a command, split by Windows' rules, which this becomes.
# $AV_TEST_DISTRO is the one distro there is.
WSL = r'''
import os, sys


def words(line):
    """The words of a command line by the rules Windows documents (CommandLineToArgvW): a blank parts two
    words outside quotes, a quote opens or closes a quoted run, 2n backslashes before a quote are n and the
    quote counts, 2n+1 are n and the quote is a character, and any other backslash is itself."""
    found, word, quoted, at = [], None, False, 0
    while at < len(line):
        slashes = len(line) - at - len(line[at:].lstrip("\\"))
        if slashes:
            at += slashes
            quote = line[at:at + 1] == '"'
            word = (word or "") + "\\" * (slashes // 2 if quote else slashes)
            if quote and slashes % 2:
                word, at = word + '"', at + 1
        elif line[at] == '"':
            word, quoted, at = word or "", not quoted, at + 1
        elif line[at] in " \t" and not quoted:
            found, word, at = found + ([] if word is None else [word]), None, at + 1
        else:
            word, at = (word or "") + line[at], at + 1
    return found + ([] if word is None else [word])


rest = sys.argv[1]
while True:
    option, _, rest = rest.lstrip(" ").partition(" ")
    if option == "-e":
        break
    if option != "-d":
        sys.exit(f"Invalid command line argument: {option}")
    distro, _, rest = rest.lstrip(" ").partition(" ")
    if distro != os.environ["AV_TEST_DISTRO"]:
        sys.exit("There is no distribution with the supplied name.")
command = words(rest)
os.execv(command[0], command)
'''

# The helper: what it was started with, as the one line of $AV_TEST_SEEN.
HELPER = r'''
import json, os, sys
with open(os.environ["AV_TEST_SEEN"], "a") as seen:
    seen.write(json.dumps(sys.argv[1:]) + "\n")
'''


@pytest.fixture()
def windows(tmp_path, monkeypatch):
    """This machine as a WSL whose Windows is two files: PATH names one folder, which holds reg.exe and
    wsl.exe, the Windows drive is an empty folder, and the helper is a file that tells what it was started
    with. Answers where the registry and the helper are, and open(link), which opens a link as Windows would
    and answers the lines the helper told."""
    programs = {tmp_path / "bin" / "reg.exe": REG, tmp_path / "bin" / "wsl.exe": WSL,
                tmp_path / "my checkout" / "av" / "attach.py": HELPER}  # a checkout path with a blank in it
    for path, source in programs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!{sys.executable}{source}")
        path.chmod(0o755)
    registry, seen = tmp_path / "registry.json", tmp_path / "seen"
    for name, value in (("PATH", tmp_path / "bin"), ("AV_TEST_REGISTRY", registry), ("AV_TEST_SEEN", seen),
                        ("AV_TEST_DISTRO", "Ubuntu-24.04")):
        monkeypatch.setenv(name, str(value))
    monkeypatch.delenv("WEZTERM_WSL_DISTRO", raising=False)
    # On a real WSL the suite runs beside a real Windows: nothing here may reach its reg.exe.
    monkeypatch.setattr(wsl, "DRIVE", tmp_path / "c")
    monkeypatch.setattr(machine, "kind", lambda: "wsl")
    monkeypatch.setattr(machine, "HELPER", str(tmp_path / "my checkout" / "av" / "attach.py"))

    def open_link(link):
        command = json.loads(registry.read_text())[KEY + r"\shell\open\command"][""]
        # Windows writes the link where the command says %1 and starts the program its first word names.
        program, _, rest = command.replace("%1", link).partition(" ")
        seen.write_text("")
        done = subprocess.run([str(tmp_path / "bin" / program), rest], capture_output=True, text=True, timeout=30)
        assert done.returncode == 0, done.stderr
        return [json.loads(line) for line in seen.read_text().splitlines()]

    return SimpleNamespace(registry=registry, helper=machine.HELPER, open=open_link)


def test_the_installed_handler_gives_the_helper_a_hostile_link_as_one_word(windows, tmp_path, capsys):
    assert attach_setup.main(["--install"]) == 0
    assert capsys.readouterr().out == "ok\n"
    assert json.loads(windows.registry.read_text()) == {
        KEY: {"URL Protocol": ""},
        KEY + r"\shell\open\command": {"": f'wsl.exe -d Ubuntu-24.04 -e "{windows.helper}" --window "%1"'},
    }

    # Whatever a link holds but a quote, it is the one word after --window: blanks, what a shell or cmd.exe
    # reads, an option of wsl.exe, a %1 of its own.
    pwned = tmp_path / "pwned"
    link = (f"av-attach://open?v=1&cwd=/tmp/a b&c;touch {pwned}|d>{pwned}^ %PATH% %1 $(touch {pwned}) `touch {pwned}`"
            rf" 'q' \\srv\x\ -d Elsewhere -e /usr/bin/touch {pwned} --window")
    assert windows.open(link) == [["--window", link]]
    assert not pwned.exists()

    # A link that ends in a backslash is still one word, though not the link: the backslash takes the quote
    # Windows closes it with.
    assert windows.open("av-attach://open?cwd=/tmp/a b\\") == [["--window", 'av-attach://open?cwd=/tmp/a b"']]

    # A quote ends the word Windows opened, so such a link is several. Each is still a word of the helper,
    # which is the one program started: -d and -e were read before the link, and are not read again.
    link = f'av-attach://open?x" -d Elsewhere -e /usr/bin/touch {pwned} "y z'
    words = ["av-attach://open?x", "-d", "Elsewhere", "-e", "/usr/bin/touch", str(pwned), "y z"]
    assert windows.open(link) == [["--window", *words]]
    assert not pwned.exists()
