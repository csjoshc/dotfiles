"""The Linux link handler with the real xdg-mime and xdg-open, on a display that is only a name: the entry
an install writes takes an av-attach:// link to its program as one argument, and that program's terminal
gets the command. The home is the test's, so no handler of this machine changes.

The program is a stand-in for the helper (av/attach.py): it writes down its arguments, then opens a window
as the helper does, through attachlib's Linux launcher with $TERMINAL naming a second recorder.
"""
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "av"))
from attachlib import linux, machine  # noqa: E402

# WSL's handler is the Windows one (attachlib/wsl.py), and a machine with no xdg-utils has no desktop that
# opens a link. The suite's container has both (tests/container/Dockerfile).
pytestmark = pytest.mark.skipif(
    machine.kind() != "linux" or not (shutil.which("xdg-mime") and shutil.which("xdg-open")),
    reason="requires Linux outside WSL with xdg-utils",
)

# No browser hands over a link like this one (a real link is percent-encoded): from its first space on, it
# holds the characters a shell or a reader of desktop entries gives a meaning to.
LINK = "av-attach://open?v=1&cwd=/home/o/my repo&session=it's \"q\" $(id) `id` ;*|<>\\ %u %%"
COMMAND = ["sh", "-c", "cd '/home/o/my repo' && codex resume 0199-ab12"]
SCHEME = "x-scheme-handler/av-attach"

# A program that writes its arguments to a file, whole or not at all.
RECORDER = """#!{python}
import json, os, sys
with open({seen!r} + ".part", "w") as part:
    json.dump(sys.argv[1:], part)
os.replace({seen!r} + ".part", {seen!r})
"""
# The helper's stand-in: its arguments, then a window for COMMAND from the terminal $TERMINAL names.
HELPER = RECORDER + """sys.path.insert(0, {av!r})
from attachlib import launchers
terminal = launchers.table("linux")["linux"]
sys.exit(1 if terminal.open(terminal.found(), {command!r}) else 0)
"""


def program(path: Path, seen: Path, text: str) -> str:
    path.write_text(text.format(python=sys.executable, seen=str(seen), av=str(ROOT / "av"), command=COMMAND))
    path.chmod(0o755)
    return str(path)


def recorded(seen: Path) -> list[str]:
    """What a recorder wrote, waited for: the launcher leaves a terminal running and does not wait for it."""
    deadline = time.monotonic() + 10
    while not seen.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    return json.loads(seen.read_text())


def test_xdg_open_takes_a_link_to_the_helper_and_its_terminal(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    # No server is behind the name. With no DISPLAY at all, xdg-open reads no desktop entry.
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setenv("TERMINAL", program(tmp_path / "terminal", tmp_path / "terminal.json", RECORDER))
    monkeypatch.setattr(machine, "HELPER", program(tmp_path / "attach.py", tmp_path / "helper.json", HELPER))
    handler = linux.HANDLER
    assert handler is not None

    entry = home / ".local" / "share" / "applications" / "av-attach.desktop"
    missing = f"MISSING av-attach link handler {entry}: run dt up av-client"
    assert handler.check() == [missing, "MISSING default handler for av-attach links: run dt up av-client"]

    # Another program's entry holds the scheme, by xdg-mime's own word, until the install.
    entry.parent.mkdir(parents=True)
    other = f"[Desktop Entry]\nType=Application\nName=other\nExec=/bin/true %u\nMimeType={SCHEME};\n"
    (entry.parent / "other.desktop").write_text(other)
    subprocess.run(["xdg-mime", "default", "other.desktop", SCHEME], check=True, timeout=60)
    assert handler.check() == [
        missing,
        "DRIFT av-attach links open with other.desktop, not av-attach.desktop: run dt up av-client",
    ]
    handler.install()
    assert handler.check() == []

    opened = subprocess.run(["xdg-open", LINK], capture_output=True, text=True, timeout=60)
    assert opened.returncode == 0, opened.stderr
    assert recorded(tmp_path / "helper.json") == ["--window", LINK]
    assert recorded(tmp_path / "terminal.json") == ["-e", *COMMAND]
