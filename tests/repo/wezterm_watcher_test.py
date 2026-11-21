"""A test or tool that runs WezTerm once to print something starts no config watcher.

`wezterm --config-file F show-keys` (and `ls-fonts`) loads F with `automatically_reload_config` on, so the
app starts one FSEvents watch per file the config requires before it prints. With fseventsd busy each
watch blocks: wezterm/wezterm.lua took 2.5 to 18 s instead of 0.1 s, and the WezTerm suite 181 s.
`--config automatically_reload_config=false`, before the subcommand, prints the same and starts none.
The live config is not changed: the terminal keeps reloading it.
"""
import os
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
OVERRIDE = "automatically_reload_config=false"
# The name that carries the override for the Python tests beside it.
HELPER, DEFINED_IN = "NO_WATCH", "wezterm/tests/wezterm_support.py"
RUNS = re.compile(r"show-keys|ls-fonts")
CARRIES = re.compile(rf"{re.escape(OVERRIDE)}|\b{HELPER}\b")
# Docs run nothing. PowerShell runs the app on Windows, where the watcher is not FSEvents.
NOT_SCANNED = {".md", ".ps1"}
COMMENT = {".lua": "--", ".js": "//", ".mjs": "//", ".ts": "//"}


def watched_runs() -> list[str]:
    """Each line outside a comment that names a one-shot subcommand without the override or the helper."""
    found = []
    for folder, folders, files in os.walk(REPO):
        folders[:] = [name for name in folders if not name.startswith(".") and name not in ("node_modules", "__pycache__")]
        for path in (Path(folder, name) for name in files):
            if path.suffix in NOT_SCANNED or path == Path(__file__).resolve():
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                if (RUNS.search(line) and not CARRIES.search(line)
                        and not line.lstrip().startswith(COMMENT.get(path.suffix, "#"))):
                    found.append(f"{path.relative_to(REPO)}:{number}: {line.strip()}")
    return sorted(found)


@pytest.mark.pure
def test_a_one_shot_wezterm_run_starts_no_config_watcher():
    assert re.search(rf"^{HELPER} = .*{re.escape(OVERRIDE)}", (REPO / DEFINED_IN).read_text(encoding="utf-8"), re.M), (
        f"{DEFINED_IN} no longer defines {HELPER} with the override")
    found = watched_runs()
    assert not found, "\n".join([
        *found, f"pass `--config {OVERRIDE}` before the subcommand, on the line that names it; in a Python test "
                f"under wezterm/tests that is *{HELPER} (see this file's header)"])
