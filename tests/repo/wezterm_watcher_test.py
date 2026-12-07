"""A test or tool that runs WezTerm once to print something starts no config watcher.

`wezterm --config-file F show-keys` (and `ls-fonts`) loads F with `automatically_reload_config` on, so the
app starts one FSEvents watch per file the config requires before it prints. With fseventsd busy each
watch blocks: wezterm/wezterm.lua took 2.5 to 18 s instead of 0.1 s, and the WezTerm suite 181 s.
`--config automatically_reload_config=false`, before the subcommand, prints the same and starts none.
The live config is not changed: the terminal keeps reloading it.
"""
import re
import subprocess
from pathlib import Path

import repo_scan

REPO = Path(__file__).resolve().parents[2]
OVERRIDE = "automatically_reload_config=false"
# The name that carries the override for the Python tests beside it.
HELPER, DEFINED_IN = "NO_WATCH", "wezterm/tests/wezterm_support.py"
RUNS = re.compile(r"show-keys|ls-fonts")
CARRIES = re.compile(rf"{re.escape(OVERRIDE)}|\b{HELPER}\b")
# Docs run nothing. PowerShell runs the app on Windows, where the watcher is not FSEvents.
NOT_SCANNED = {".md", ".ps1"}
COMMENT = {".lua": "--", ".js": "//", ".mjs": "//", ".ts": "//"}


def watched_runs(root: Path = REPO) -> list[str]:
    """Each line outside a comment that names a one-shot subcommand without the override or the helper."""
    found = []
    # Only a file with such a line can report one; git grep names those, so nothing else is read.
    # The real tree is scanned tracked-only, excluding the unscanned kinds; a scratch tree keeps
    # untracked files, since its check.sh is written after `git init` and never added.
    specs = [".", ":(exclude)*.md", ":(exclude)*.ps1"]
    for name in repo_scan.candidates(RUNS.pattern, root, untracked=root != REPO, pathspecs=specs):
        # Per-checkout agent logs and state are not source invocations.
        if Path(name).parts[0] == ".agent-local":
            continue
        path = root / name
        if path.suffix in NOT_SCANNED or path == Path(__file__).resolve() or path.is_symlink() or not path.is_file():
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            command = RUNS.search(line)
            if (command and not CARRIES.search(line, 0, command.start())
                    and not line.lstrip().startswith(COMMENT.get(path.suffix, "#"))):
                found.append(f"{name}:{number}: {line.strip()}")
    return sorted(found)


def test_a_one_shot_wezterm_run_starts_no_config_watcher():
    assert re.search(rf"^{HELPER} = .*{re.escape(OVERRIDE)}", (REPO / DEFINED_IN).read_text(encoding="utf-8"), re.M), (
        f"{DEFINED_IN} no longer defines {HELPER} with the override")
    found = watched_runs()
    assert not found, "\n".join([
        *found, f"pass `--config {OVERRIDE}` before the subcommand, on the line that names it; in a Python test "
                f"under wezterm/tests that is *{HELPER} (see this file's header)"])


def test_only_unprotected_project_commands_are_reported(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, timeout=5)
    (tmp_path / ".gitignore").write_text("local.lua\n")
    (tmp_path / "local.lua").write_text('return { description = "show-keys" }\n')
    (tmp_path / "check.sh").write_text("wezterm show-keys\n"
                                       f"wezterm ls-fonts --config {OVERRIDE}\n"
                                       f"wezterm --config {OVERRIDE} show-keys\n")
    log = tmp_path / ".agent-local/logs/fast.log"
    log.parent.mkdir(parents=True)
    log.write_text("wezterm show-keys --lua\n")
    assert watched_runs(tmp_path) == ["check.sh:1: wezterm show-keys", f"check.sh:2: wezterm ls-fonts --config {OVERRIDE}"]
