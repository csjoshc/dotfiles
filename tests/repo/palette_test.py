"""Every terminal, tmux and prompt colour comes from theme/palette.json, in the role its file declares.

Each runtime file keeps its native format (Lua, TOML, JSON, iTerm2 plist keys, shell escapes), so the
test normalizes what it finds to lowercase #rrggbb. A new colour goes into the palette first.
Every tracked file is scanned except EXEMPT, so a new file with colours cannot slip past: it fails
until ROLES says which palette roles it uses. A colour shared by two roles (red is also tab.error)
passes when either is declared.
"""
import json
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PALETTE = json.loads((ROOT / "theme/palette.json").read_text(encoding="utf-8"))
STATUS = PALETTE["agent_status"]
# hex -> every role name it fills: Catppuccin names, then tab.<kind> and tint.<kind>.
HEX_ROLES: dict[str, set[str]] = {}
for _name, _hex in PALETTE["catppuccin_mocha"].items():
    HEX_ROLES.setdefault(_hex, set()).add(_name)
for _name, _hex in PALETTE["catppuccin_latte"].items():
    if not _name.startswith("_"):
        HEX_ROLES.setdefault(_hex, set()).add(f"latte.{_name}")
for _name, _hex in PALETTE["latte_ink"].items():
    if not _name.startswith("_"):
        HEX_ROLES.setdefault(_hex, set()).add(f"ink.{_name}")
for _group in ("tab", "tint", "tint_light"):
    for _name, _hex in STATUS[_group].items():
        HEX_ROLES.setdefault(_hex, set()).add(f"{_group}.{_name}")
ANSI = {"base", "blue", "green", "pink", "red", "rosewater", "subtext0", "subtext1", "surface1", "surface2",
        "teal", "text", "yellow"}
TAB = {"tab.waiting", "tab.error", "tab.done"}
TINT = {"tint.waiting", "tint.error", "tint.done"}
TINT_LIGHT = {"tint_light.waiting", "tint_light.error", "tint_light.done"}
LATTE_ANSI = {f"latte.{n}" for n in ("base", "blue", "mauve", "red", "subtext0", "subtext1", "surface1",
                                      "surface2", "text")} | {f"ink.{n}" for n in ("green", "teal", "yellow")}
ORCA_OVERRIDES = {"latte.overlay2", "latte.mauve", "ink.green", "ink.yellow", "ink.teal"}
ROLES = {
    "docs/terminal-bindings.json": ORCA_OVERRIDES,
    "orca/settings.json": ORCA_OVERRIDES,
    "iterm2/lib/iterm_profile.py": ANSI | {"sky"} | LATTE_ANSI | {"ink.sky", "latte.overlay2"},
    "iterm2/lib/agent.py": TAB | TINT | TINT_LIGHT,
    "wezterm/lib/look.lua": {"blue", "crust", "mantle", "overlay0", "subtext0", "surface1", "surface2", "text", "yellow"}
    | {f"latte.{n}" for n in ("base", "blue", "mantle", "mauve", "overlay0", "overlay2", "subtext0", "surface1", "surface2", "text")}
    | {f"ink.{n}" for n in ("green", "teal", "yellow")},
    "wezterm/lib/agent_status.lua": TAB | {"crust", "overlay0"},
    "wezterm/lib/broadcast.lua": {"crust", "red"},
    "wezterm/notify.sh": TAB | TINT | TINT_LIGHT,
    "wezterm/wsl_bridge.py": TINT | TINT_LIGHT,
    "warp/lib/warp_config.py": ANSI - {"base"} | {"mantle"},
    "windows/terminal.json": ANSI | {"mantle", "overlay0", "overlay1"} | LATTE_ANSI | {"latte.mantle", "latte.crust", "latte.overlay0", "latte.overlay2"},
    "wsl/theme-dark.conf": TAB | {"base", "blue", "crust", "mantle", "overlay1", "surface1", "surface2", "text"},
    "wsl/theme-light.conf": {f"latte.{n}" for n in ("base", "blue", "mantle", "red", "subtext0", "surface1", "surface2", "text")} | {"ink.green", "ink.yellow"},
    "wsl/notify.sh": TINT,
    "wezterm/tmux/tmux.conf": TAB | {"crust"},
    "wezterm/tmux/theme-dark.conf": TINT | {"base", "blue", "crust", "mantle", "overlay0", "subtext0", "surface1",
                                            "surface2", "text"},
    "wezterm/tmux/theme-light.conf": TINT_LIGHT | {f"latte.{n}" for n in ("base", "blue", "crust", "mantle", "overlay0",
                                                                          "subtext0", "surface1", "surface2",
                                                                          "text")},
    "zsh/starship.toml": {"blue", "mauve", "overlay0", "red", "yellow"}
    | {f"latte.{n}" for n in ("blue", "mauve", "red", "subtext0")} | {"ink.yellow"},
}
# Not terminal colours: the palette itself, tools that keep their own theme on purpose (AGENTS.md),
# diagram render themes, and test fixtures, which may use any colour.
EXEMPT = ("theme/palette.json", "claude/themes/", "obsidian/", "skills/diagram/palettes/")
# Code and config that a terminal, tmux or prompt reads; prose and SVG docs show colours on purpose.
CODE = (".py", ".lua", ".sh", ".zsh", ".conf", ".toml", ".json", ".yaml", ".yml", ".ps1", ".js", ".mjs", ".ts")
HEX = re.compile(r"(?<![0-9A-Za-z])#([0-9A-Fa-f]{6})(?![0-9A-Za-z])")
# iTerm2 profile colours are bare hex strings under "... Color" keys.
ITERM = re.compile(r'Color": "([0-9A-Fa-f]{6})"')


def is_test(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return "tests/" in path or name.startswith("test_") or "_test." in name


def colours(path: str) -> set[str]:
    text = (ROOT / path).read_text(encoding="utf-8")
    return {"#" + h.lower() for h in HEX.findall(text) + ITERM.findall(text)}


def scanned() -> dict[str, set[str]]:
    """Tracked code files with at least one colour, minus EXEMPT and tests. zsh/zshrc has no suffix."""
    listed = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True, check=True)
    found = {}
    for path in listed.stdout.splitlines():
        if path.startswith(EXEMPT) or is_test(path) or not (path.endswith(CODE) or path.startswith("zsh/")):
            continue
        try:
            hexes = colours(path)
        except (UnicodeDecodeError, IsADirectoryError, FileNotFoundError):
            continue  # binary files, submodule paths and files deleted in the working tree
        if hexes:
            found[path] = hexes
    return found


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def kind_colours(text: str, anchor: str) -> dict[str, str]:
    """kind -> colour pairs of the table starting at `anchor` (Lua, Python or escape-wrapped)."""
    start = text.index(anchor)
    end = text.index("}", start)
    pairs = re.findall(r"[\"']?(\w+)[\"']?\s*[:=]\s*[\"'](?:\\x1b\]11;)?(#[0-9a-f]{6})", text[start:end])
    return dict(pairs)


class PaletteTests(unittest.TestCase):
    def test_every_file_with_colours_declares_its_roles(self):
        self.assertEqual(set(scanned()), set(ROLES), "add new colour files to ROLES, or drop stale entries")

    def test_every_colour_is_in_the_palette_in_a_declared_role(self):
        for path, hexes in scanned().items():
            with self.subTest(path=path):
                self.assertEqual({h for h in hexes if h not in HEX_ROLES}, set(),
                                 f"{path} uses colours outside theme/palette.json")
                declared = ROLES.get(path, set())
                wrong = {h: sorted(HEX_ROLES[h]) for h in hexes if h in HEX_ROLES and not HEX_ROLES[h] & declared}
                self.assertEqual(wrong, {}, f"{path} uses a palette colour in a role ROLES does not declare")
                used = set().union(*(HEX_ROLES.get(h, set()) for h in hexes))
                self.assertEqual(declared - used, set(), f"{path} no longer uses these ROLES entries")

    def test_role_names_exist_in_the_palette(self):
        known = set().union(*HEX_ROLES.values())
        for path, roles in ROLES.items():
            with self.subTest(path=path):
                self.assertEqual(roles - known, set())

    def test_scan_catches_every_native_format(self):
        self.assertIn("#1e1e2e", colours("iterm2/lib/iterm_profile.py"))
        self.assertIn("#89b4fa", colours("wsl/theme-dark.conf"))
        self.assertIn("#f38ba8", colours("windows/terminal.json"))

    def test_agent_status_colours_match_on_every_frontend(self):
        tab, tint = STATUS["tab"], STATUS["tint"]
        kinds = ("waiting", "error", "done")
        self.assertEqual(kind_colours(read("wezterm/lib/agent_status.lua"), "local KIND_BG"), {k: tab[k] for k in kinds})
        agent = read("iterm2/lib/agent.py")
        self.assertEqual(kind_colours(agent, "KIND_BG ="), {k: tab[k] for k in kinds})
        self.assertEqual(kind_colours(agent, "KIND_TINT ="), {k: tint[k] for k in kinds})
        self.assertEqual(kind_colours(agent, "KIND_TINT_LIGHT ="), STATUS["tint_light"])
        # notify.sh lists the light tints first, then the dark ones.
        pairs = re.findall(r"(\w+)\) printf '(#[0-9a-f]{6})' ;;", read("wezterm/notify.sh"))
        self.assertEqual(pairs, list(STATUS["tint_light"].items()) + list(tint.items()))
        for mode, want in (("dark", tint), ("light", STATUS["tint_light"])):
            theme = dict(re.findall(r"@th_tint_(\w+) '(#[0-9a-f]{6})'", read(f"wezterm/tmux/theme-{mode}.conf")))
            self.assertEqual(theme, dict(want), mode)
        bridge = read("wezterm/wsl_bridge.py")
        self.assertEqual(kind_colours(bridge, "colors ="), dict(tint))
        summary = {k: c for c, k in re.findall(r"#\[fg=(#[0-9a-f]{6})\]#\{E:@agents_(\w+)\}", read("wsl/theme-dark.conf"))}
        self.assertEqual(summary, {k: tab[k] for k in ("waiting", "done", "processing", "error")})
        tmux = dict(re.findall(r"@bootstrap_agent\},(\w+)\},#\[fg=(#[0-9a-f]{6})\]", read("wsl/theme-dark.conf")))
        self.assertEqual({k: tmux.get(k) for k in kinds}, {k: tab[k] for k in kinds})
        pill = dict(re.findall(r"#\{==:#\{E:@bar_kind\},(\w+)\},(#[0-9a-f]{6})", read("wezterm/tmux/tmux.conf")))
        self.assertEqual(pill, {k: tab[k] for k in kinds})
        badge = dict(re.findall(r"@bar_seg_(\w+) '#\[fg=(#[0-9a-f]{6})", read("wezterm/tmux/tmux.conf")))
        self.assertEqual({k: badge[k] for k in kinds}, {k: tab[k] for k in kinds})

if __name__ == "__main__":
    unittest.main()
