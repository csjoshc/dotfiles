"""The agentglass Herdr plugin: the pinned install both bootstraps run and the drift report dt runs (BOM.md, WezTerm)."""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "wsl"))
from herdr_agentglass import COMMIT, INSTALL, PLUGIN
from reviewr_plugin import installed


def problem(plugin: dict | None) -> str | None:
    """The dt drift line for the plugin's registry entry (None when not installed); None at the pin."""
    if plugin is None:
        return f"MISSING agentglass plugin; rerun bootstrap, or run: {INSTALL}"
    commit = (plugin.get("source") or {}).get("resolved_commit")
    if commit != COMMIT:
        return (f"DRIFT agentglass plugin is {'at ' + commit if commit else 'not a GitHub install'}, "
                f"pinned {COMMIT}; rerun bootstrap, or run: {INSTALL}")
    return None


def main() -> int:
    herdr = shutil.which("herdr")
    # dt's `installed` probe: without Herdr there is nothing to install the plugin into.
    if sys.argv[1:] == ["--installed"]:
        return 0 if herdr else 1
    found = problem(installed(dict(os.environ), PLUGIN))
    if sys.argv[1:] != ["--install"]:
        if found:
            print(found)
        return 1 if found else 0
    if not found:
        print("ok       agentglass Herdr plugin")
        return 0
    if not herdr:
        print("SKIP     herdr not found; install Herdr, then rerun to add the agentglass plugin")
        return 0
    # --yes: bootstrap has no prompt to answer. The install replaces one at another commit.
    return subprocess.run([herdr, *shlex.split(INSTALL)[1:], "--yes"]).returncode


if __name__ == "__main__":
    sys.exit(main())
