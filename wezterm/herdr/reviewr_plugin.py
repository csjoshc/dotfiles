"""The reviewr plugin pin, the config link attach.py keeps and the drift report dt runs (BOM.md, WezTerm)."""
from __future__ import annotations

import json
import os
import shlex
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


def installed(env: dict[str, str], plugin: str = PLUGIN) -> dict | None:
    """A plugin's entry (reviewr's by default) in Herdr's plugins.json, read without a server; None when absent or unreadable."""
    try:
        registry = json.loads((herdr_home(env) / "plugins.json").read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(registry, list):
        return None
    return next((item for item in registry if isinstance(item, dict) and item.get("plugin_id") == plugin), None)


def link_config(env, target):
    """Link reviewr's config to target once the plugin is installed; whatever is already there stays."""
    link = config_link(env)
    if os.path.lexists(link) or not installed(env):
        return
    try:
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(target)
    except OSError:
        pass  # never fails a WezTerm refresh; dt reports a link this could not make


def problems(env, target, plugin):
    """dt drift lines for reviewr's registry entry (None when not installed) and its config link."""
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
    plugin = installed(env)
    # dt's `installed` probe: the plugin is an opt-in manual install, so a machine without it skips.
    if sys.argv[1:] == ["--installed"]:
        return 0 if plugin else 1
    found = problems(env, runtime_directory(env) / "reviewr.toml", plugin)
    for line in found:
        print(line)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
