"""Portable Wave settings and conservative reconciliation of owned JSON keys."""

from __future__ import annotations

import argparse
import copy
import difflib
import json
import os
import shlex
import shutil
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

CATPPUCCIN_MOCHA = {
    "black": "#45475a", "red": "#f38ba8", "green": "#a6e3a1", "yellow": "#f9e2af",
    "blue": "#89b4fa", "magenta": "#f5c2e7", "cyan": "#94e2d5", "white": "#a6adc8",
    "brightBlack": "#585b70", "brightRed": "#f38ba8", "brightGreen": "#a6e3a1",
    "brightYellow": "#f9e2af", "brightBlue": "#89b4fa", "brightMagenta": "#f5c2e7",
    "brightCyan": "#94e2d5", "brightWhite": "#bac2de", "foreground": "#cdd6f4",
    "background": "#1e1e2e", "cursor": "#f5e0dc", "selectionBackground": "#585b70",
    "display:name": "Catppuccin Mocha (dotfiles)",
}
TERMINAL_SETTINGS = {
    "term:theme": "dotfiles-mocha", "term:fontfamily": "JetBrainsMono Nerd Font",
    "term:fontsize": 14, "term:scrollback": 20000, "term:osc52": "always",
    "term:allowbracketedpaste": True, "term:shiftenternewline": True,
    "telemetry:enabled": False, "app:hideaibutton": True,
}


def desired_local_config() -> dict[str, dict[str, Any]]:
    """macOS: local shells ignore connection init scripts, so zshrc loads the hook instead."""
    # Option as Meta gives iTerm/WezTerm-style Opt+arrow and Opt+Backspace word editing.
    return {
        "settings.json": {**TERMINAL_SETTINGS, "term:macoptionismeta": True},
        "termthemes.json": {"dotfiles-mocha": dict(CATPPUCCIN_MOCHA)},
    }


def default_config_dir(env: dict[str, str], home: Path) -> Path:
    """Mirror Wave v0.14.5 emain-platform.ts getWaveConfigDir."""
    legacy = Path(env.get("WAVETERM_HOME") or home / ".waveterm")
    if (legacy / "wave.lock").exists():
        return legacy / "config"
    if env.get("WAVETERM_CONFIG_HOME"):
        return Path(env["WAVETERM_CONFIG_HOME"])
    if env.get("XDG_CONFIG_HOME"):
        return Path(env["XDG_CONFIG_HOME"]) / "waveterm"
    return home / ".config" / "waveterm"


def desired_config(distro: str, runtime_root: str) -> dict[str, dict[str, Any]]:
    if not distro or distro.startswith("-") or any(ord(char) < 32 or ord(char) == 127 for char in distro):
        raise ValueError("Distro must be a nonempty WSL distribution name")
    if not runtime_root.startswith("/") or any(ord(char) < 32 for char in runtime_root):
        raise ValueError("Runtime root must be an absolute Linux path")
    connection = "wsl://" + distro
    root = runtime_root.rstrip("/")
    colors = dict(CATPPUCCIN_MOCHA)
    return {
        "settings.json": dict(TERMINAL_SETTINGS),
        "connections.json": {connection: {
            "conn:shellpath": "/usr/bin/zsh", "conn:wshenabled": True,
            "conn:askbeforewshinstall": False,
            "cmd:initscript.zsh": "source " + shlex.quote(root + "/wave/wsl.zsh"),
        }},
        "termthemes.json": {"dotfiles-mocha": colors},
        "widgets.json": {"dotfiles-wsl": {
            "icon": "square-terminal", "label": "Dotfiles WSL", "display:order": -10,
            "blockdef": {"meta": {"view": "term", "controller": "shell", "connection": connection}},
        }},
    }


def assert_unlinked(path: Path) -> None:
    # Under HOME, check only HOME's children: an OS alias above it (macOS /var) is not ours to refuse.
    home = Path.home()
    items = (path, *path.parents)
    if home in path.parents:
        items = items[:items.index(home)]
    for item in items:
        if item.is_symlink() or item.is_junction():
            raise ValueError(f"Refusing linked configuration path: {item}")


def read_object(path: Path) -> dict[str, Any]:
    assert_unlinked(path)
    if not path.exists():
        return {}

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in items:
            if key in result:
                raise ValueError(f"Duplicate configuration key in {path}: {key}")
            result[key] = value
        return result

    def invalid_constant(value: str) -> None:
        raise ValueError(f"Invalid JSON constant in {path}: {value}")

    value = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=pairs,
                       parse_constant=invalid_constant)
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object; preserved: {path}")
    return value


def merge_owned(existing: dict[str, Any], wanted: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    result = copy.deepcopy(existing)
    conflicts: list[str] = []
    for key, value in wanted.items():
        if isinstance(value, dict):
            current = existing.get(key, {})
            if not isinstance(current, dict):
                raise ValueError(f"Expected object at managed key: {key}")
            result[key], nested = merge_owned(current, value)
            conflicts.extend(key + "." + item for item in nested)
        else:
            if key in existing and (type(existing[key]) is not type(value) or existing[key] != value):
                conflicts.append(key)
            result[key] = value
    return result, conflicts


def render(value: dict[str, Any]) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


@dataclass
class Change:
    path: Path
    before: dict[str, Any]
    after: dict[str, Any]
    conflicts: list[str]


def plan(directory: Path, desired: dict[str, dict[str, Any]]) -> list[Change]:
    changes = []
    for name, wanted in desired.items():
        path = directory / name
        before = read_object(path)
        after, conflicts = merge_owned(before, wanted)
        if render(before) != render(after):
            changes.append(Change(path, before, after, conflicts))
    return changes


def apply(changes: list[Change], *, replace_owned: bool = False) -> list[Path]:
    if not replace_owned and any(change.conflicts for change in changes):
        raise ValueError("Conflicting owned keys preserved; review --dry-run before --replace-owned")
    backups = []
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    for change in changes:
        assert_unlinked(change.path)
        if render(read_object(change.path)) != render(change.before):
            raise ValueError(f"Configuration changed since planning; preserved: {change.path}")
        change.path.parent.mkdir(parents=True, exist_ok=True)
        if change.path.exists():
            backup = change.path.with_name(change.path.name + ".pre-wave." + stamp)
            shutil.copy2(change.path, backup)
            backups.append(backup)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                             dir=change.path.parent, delete=False) as output:
                temporary = Path(output.name)
                output.write(render(change.after))
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, change.path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    return backups


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-dir", type=Path)
    parser.add_argument("--local", action="store_true", help="macOS local-shell configuration")
    parser.add_argument("--distro")
    parser.add_argument("--runtime-root")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--status", action="store_true")
    parser.add_argument("--replace-owned", action="store_true")
    args = parser.parse_args()
    try:
        if args.local == bool(args.distro or args.runtime_root):
            parser.error("choose --local, or --distro with --runtime-root")
        if not args.local and not (args.distro and args.runtime_root and args.config_dir):
            parser.error("--distro, --runtime-root and --config-dir are required without --local")
        desired = (desired_local_config() if args.local
                   else desired_config(args.distro, args.runtime_root))
        config_dir = args.config_dir or default_config_dir(dict(os.environ), Path.home())
        changes = plan(config_dir, desired)
        for change in changes:
            print(f"DRIFT {change.path}")
            # Only project managed keys, so unrelated credentials never enter the diff.
            keys = desired[change.path.name]
            def project(value: dict[str, Any], template: dict[str, Any]) -> dict[str, Any]:
                return {key: project(value[key], wanted) if isinstance(wanted, dict) else value[key]
                        for key, wanted in template.items() if key in value}
            print("".join(difflib.unified_diff(render(project(change.before, keys)).splitlines(True),
                                             render(project(change.after, keys)).splitlines(True),
                                             fromfile="existing", tofile="desired")), end="")
        if args.status:
            return int(bool(changes))
        if args.dry_run:
            return 0
        for backup in apply(changes, replace_owned=args.replace_owned):
            print(f"BACKUP {backup}")
        print("ok Wave configuration")
        return 0
    except (OSError, ValueError) as error:
        print(f"Wave configuration failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
