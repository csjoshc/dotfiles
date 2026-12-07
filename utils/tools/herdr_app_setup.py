"""Apply herdr-app/ to the Herdr app's home: keys, themes, the dotfiles mod, settings and the layout.

The app rewrites and renames files in its home (the escape hatch sets keys.json aside, the theme
picker edits a layout) and reloads on a save there, so these are copies, not links; a rerun puts
them back. A file this did not write, or one changed since it did, is kept aside first.

Usage: herdr_app_setup.py [--dry-run | --check]
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "lib"))
import python_runtime  # noqa: E402

SOURCE = REPO / "herdr-app"  # link-ok: this installs that folder into the app's home, as utils/lib/rex.sh does for rex/
LAYOUT = "dotfiles"
# The shipped layout the personal one is made from, the block the mod sits beside, and its width in px.
BASE, BESIDE, WIDTH = "main", "status", 280
# What the last run wrote, by path under the app's home: a file that still matches is replaced without a copy.
WROTE = ".dotfiles-setup.json"
Node = dict[str, Any]


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def app_home(env: dict[str, str]) -> Path:
    """Where the app keeps its files (its docs/security.md): HERDR_APP_HOME, else under the config root."""
    if env.get("HERDR_APP_HOME"):
        return Path(env["HERDR_APP_HOME"])
    return Path(env.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "herdr-app"


def appearance_file(env: dict[str, str]) -> Path:
    return Path(env.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "dotfiles/appearance"


def find(node: Node, wanted: str) -> tuple[Node, int] | None:
    """The node holding the child with this id, and the child's place in it."""
    for index, child in enumerate(node.get("children", [])):
        if child.get("id") == wanted:
            return node, index
        below = find(child, wanted)
        if below:
            return below
    return None


def shows_mod(node: object) -> bool:
    if not isinstance(node, dict):
        return False
    if node.get("type") == "block":
        content = node.get("content")
        return isinstance(content, dict) and content.get("mod") == LAYOUT
    children = node.get("children")
    return isinstance(children, list) and any(shows_mod(child) for child in children)


def with_mod(layout: Node) -> Node:
    """The shipped layout with the dotfiles mod in the status row: a mod hears its keys only while shown."""
    found = find(layout, BESIDE)
    if found is None:
        raise ValueError(f"the app's {BASE} layout has no {BESIDE!r} block; herdr-app/ needs an update for this version")
    holder, index = found
    status = dict(holder["children"][index])
    row = {"id": f"{BESIDE}-row", "type": "row", "resizable": False, "children": [
        {key: value for key, value in status.items() if key != "size"},
        {"id": LAYOUT, "type": "block", "size": {"px": WIDTH}, "content": {"mod": LAYOUT}},
    ]}
    if "size" in status:
        row["size"] = status["size"]
    holder["children"][index] = row
    return layout


class Setup:
    def __init__(self, env: dict[str, str], dry: bool) -> None:
        self.env, self.dry, self.home = env, dry, app_home(env)
        self.stamp = time.strftime("%Y%m%d-%H%M%S")
        try:
            self.wrote: dict[str, str] = json.loads((self.home / WROTE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.wrote = {}
        if not isinstance(self.wrote, dict):
            self.wrote = {}

    def write(self, target: Path, text: str, note: str = "") -> None:
        """Put text at target; a file this did not write goes aside as <name>.before-dotfiles-<stamp>-*."""
        name = str(target.relative_to(self.home))
        before = target.read_text(encoding="utf-8") if target.is_file() else None
        ours = before is None or self.wrote.get(name) == digest(before)
        self.wrote[name] = digest(text)
        if before == text:
            print(f"ok       {target}")
            return
        print(f"write    {target}" + (f" ({note})" if note else ""))
        if self.dry:
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        if not ours:
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix=f"{target.name}.before-dotfiles-{self.stamp}-", delete=False) as kept:
                shutil.copy2(target, kept.name)
            print(f"kept     {kept.name}")
        scratch = target.with_name(f".{target.name}.dotfiles-tmp")
        scratch.write_text(text, encoding="utf-8")
        scratch.replace(target)

    def appearance_word(self) -> str:
        """The light or dark word the terminals share; dark when nothing wrote it yet."""
        try:
            word = appearance_file(self.env).read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return "dark"
        return "light" if word == "light" else "dark"

    def settings(self) -> bool:
        """Only the keys herdr-app/settings.json names, and the light or dark word the terminals share."""
        target = self.home / "settings.json"
        try:
            now = json.loads(target.read_text(encoding="utf-8")) if target.is_file() else {}
        except ValueError:
            now = None
        if not isinstance(now, dict):
            print(f"SKIP     {target} is not a JSON object; fix it and rerun")
            return False
        wanted = json.loads((SOURCE / "settings.json").read_text(encoding="utf-8"))
        wanted["appearance"] = self.appearance_word()
        changed = ", ".join(key for key, value in wanted.items() if now.get(key) != value)
        if not changed:
            print(f"ok       {target}")
            return True
        self.write(target, json.dumps({**now, **wanted}, indent=2) + "\n", note=changed)
        return True

    def layout(self) -> bool:
        shipped = self.home / "layouts" / f"{BASE}.json"
        if not shipped.is_file():
            print(f"WAIT     {shipped} is not there yet: open Herdr once, then rerun")
            return False
        made = with_mod(json.loads(shipped.read_text(encoding="utf-8")))
        self.write(self.home / "layouts" / f"{LAYOUT}.json", json.dumps(made, indent=2) + "\n")
        return True

    def show(self) -> None:
        """Switch a running window to the layout; a closed app keeps the one it last showed."""
        if self.dry:
            print(f"[dry-run] herdr-app do layout.switch {LAYOUT}")
            return
        binary = shutil.which("herdr-app") or "/Applications/Herdr.app/Contents/MacOS/Herdr"
        try:
            done = subprocess.run([binary, "do", "layout.switch", json.dumps({"name": LAYOUT})],
                                  capture_output=True, text=True, timeout=15, check=False)
        except (OSError, subprocess.SubprocessError):
            done = None
        if done is not None and done.returncode == 0 and '"error"' not in done.stdout:
            print(f"ok       the window shows the {LAYOUT} layout")
        else:
            print(f"herdr-app: no window to switch; open Herdr and press Ctrl+Shift+L until the status row shows the {LAYOUT} mod")

    def wanted(self) -> dict[str, str]:
        """Every file this writes whole, by its path under the app's home."""
        copied = ("keys.json", "themes/catppuccin-mocha.json", "themes/catppuccin-latte.json",
                  f"mods/{LAYOUT}/main.js", f"mods/{LAYOUT}/mod.json")
        # The mod runs this checkout's helper: a worktree's setup points it at that worktree.
        paths = dict(helper=str(REPO / "wsl/herdr_app_commands.py"), python=python_runtime.tooling_python(),
                     appearance=str(appearance_file(self.env)))
        return {**{name: (SOURCE / name).read_text(encoding="utf-8") for name in copied},
                f"mods/{LAYOUT}/paths.json": json.dumps(paths, indent=2) + "\n"}

    def check(self) -> int:
        """What dt reports: a file that is not what a run would write, or a setting that is not ours."""
        stale = [name for name, text in self.wanted().items()
                 if not (self.home / name).is_file() or (self.home / name).read_text(encoding="utf-8") != text]
        try:
            now = json.loads((self.home / "settings.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            now = {}
        if not isinstance(now, dict):
            now = {}
        managed = json.loads((SOURCE / "settings.json").read_text(encoding="utf-8"))
        managed["appearance"] = self.appearance_word()
        stale += [f"settings.json {key}" for key, value in managed.items() if now.get(key) != value]
        try:
            layout = json.loads((self.home / "layouts" / f"{LAYOUT}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            layout = None
        if not shows_mod(layout):
            stale.append(f"layouts/{LAYOUT}.json")
        for name in stale:
            print(f"DRIFT    {self.home}: {name} (run dt up, or utils/tools/herdr_app_setup.py)")
        return 1 if stale else 0

    def run(self) -> int:
        for name, text in self.wanted().items():
            self.write(self.home / name, text)
        configured = self.settings()
        shown = self.layout()
        if not self.dry:
            (self.home / WROTE).write_text(json.dumps(self.wrote, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if shown and configured:
            self.show()
            return 0
        return 1


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--dry-run"], ["--check"]):
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        sys.exit(2)
    try:
        setup = Setup(dict(os.environ), sys.argv[1:] == ["--dry-run"])
        sys.exit(setup.check() if sys.argv[1:] == ["--check"] else setup.run())
    except (OSError, ValueError) as error:
        print(f"herdr-app setup: {error}", file=sys.stderr)
        sys.exit(1)
