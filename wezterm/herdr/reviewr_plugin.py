"""The reviewr plugin pin, the config link attach.py keeps and the drift report dt runs (BOM.md, WezTerm)."""
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

PLUGIN, SOURCE = "persiyanov.reviewr", "persiyanov/herdr-reviewr"
# v0.49.0 (2026-10-29), the newest release at least 7 days old on 2026-11-07; a commit, because a tag can move.
COMMIT = "1760576166ac0e76e80a70ed76a31cae3f75a6a3"
INSTALL = shlex.join(["herdr", "plugin", "install", SOURCE, "--ref", COMMIT])


def herdr_home(env):
    # Herdr keeps plugins.json and plugin config here whatever HERDR_CONFIG_PATH says.
    return Path(env.get("XDG_CONFIG_HOME") or Path(env["HOME"]) / ".config") / "herdr"


def config_link(env):
    """reviewr's config.toml, in the directory `herdr plugin config-dir persiyanov.reviewr` prints."""
    return herdr_home(env) / "plugins/config" / PLUGIN / "config.toml"


def link_config(env, target):
    """Link reviewr's config to target once the plugin is installed; whatever is already there stays."""
    link = config_link(env)
    if os.path.lexists(link):
        return
    try:
        registry = json.loads((herdr_home(env) / "plugins.json").read_text())
        if any(isinstance(item, dict) and item.get("plugin_id") == PLUGIN for item in registry):
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(target)
    except (OSError, ValueError, TypeError):
        pass  # never fails a WezTerm refresh; dt reports a link this could not make


def problems(env, target, listed):
    """dt drift lines from the output of `herdr plugin list --json`."""
    plugin = next((item for item in json.loads(listed)["result"]["plugins"] if item.get("plugin_id") == PLUGIN), None)
    found = []
    if plugin is None:
        found.append(f"MISSING reviewr plugin; install it yourself, it runs a networked third-party build: {INSTALL}")
    elif (commit := (plugin.get("source") or {}).get("resolved_commit")) != COMMIT:
        found.append(f"DRIFT reviewr plugin is {'at ' + commit if commit else 'not a GitHub install'}, "
                     f"pinned {COMMIT}; reinstall: {INSTALL}")
    link = config_link(env)
    if not os.path.lexists(link):
        if plugin is not None:
            found.append(f"MISSING {link}; reload WezTerm and attach.py links it to {target}")
    elif os.path.realpath(link) != os.path.realpath(target):
        found.append(f"WRONG {link} is not a link to {target}; move it aside to follow the Herdr theme")
    return found


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "wsl"))
    from herdr_backend import runtime_directory

    env = dict(os.environ)
    target = runtime_directory(env) / "reviewr.toml"
    listed = subprocess.run(["herdr", "plugin", "list", "--json"], env=env, capture_output=True, text=True, timeout=10)
    try:
        found = problems(env, target, listed.stdout)
    except (ValueError, KeyError, TypeError, AttributeError):
        found = [f"ERROR herdr plugin list --json gave no plugin list: {(listed.stdout + listed.stderr).strip()}"]
    for line in found:
        print(line)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
