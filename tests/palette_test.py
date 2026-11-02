"""Every terminal, tmux and prompt colour comes from theme/palette.json.

Each runtime file keeps its native format (Lua, TOML, JSON, iTerm2 plist keys, shell escapes), so the
test normalizes what it finds to lowercase #rrggbb. A new colour goes into the palette first.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PALETTE = json.loads((ROOT / "theme/palette.json").read_text(encoding="utf-8"))
MOCHA = set(PALETTE["catppuccin_mocha"].values())
STATUS = PALETTE["agent_status"]
ALLOWED = MOCHA | set(STATUS["tab"].values()) | set(STATUS["tint"].values())
RUNTIME = (
    "iterm2/lib/iterm_profile.py", "iterm2/lib/agent.py",
    "wezterm/lib/look.lua", "wezterm/lib/agent_status.lua", "wezterm/lib/broadcast.lua",
    "wezterm/lib/shortcuts.lua", "wezterm/notify.sh", "wezterm/wsl_bridge.py",
    "warp/lib/warp_config.py", "windows/terminal.json",
    "wsl/tmux.conf", "wsl/agent-summary.py", "zsh/starship.toml",
)
HEX = re.compile(r"(?<![0-9A-Za-z])#([0-9A-Fa-f]{6})(?![0-9A-Za-z])")
# iTerm2 profile colours are bare hex strings under "... Color" keys.
ITERM = re.compile(r'Color": "([0-9A-Fa-f]{6})"')


def colours(path: str) -> set[str]:
    text = (ROOT / path).read_text(encoding="utf-8")
    found = HEX.findall(text) + (ITERM.findall(text) if path.endswith("iterm_profile.py") else [])
    return {"#" + h.lower() for h in found}


class PaletteTests(unittest.TestCase):
    def test_every_runtime_colour_is_in_the_palette(self):
        for path in RUNTIME:
            with self.subTest(path=path):
                found = colours(path)
                self.assertTrue(found, f"{path} has no colours; drop it from RUNTIME")
                self.assertEqual(found - ALLOWED, set(), f"{path} uses colours outside theme/palette.json")

    def test_scan_catches_every_native_format(self):
        self.assertIn("#1e1e2e", colours("iterm2/lib/iterm_profile.py"))
        self.assertIn("#89b4fa", colours("wsl/tmux.conf"))
        self.assertIn("#f38ba8", colours("windows/terminal.json"))

    def test_agent_status_colours_match_on_every_frontend(self):
        tab, tint = STATUS["tab"], STATUS["tint"]
        lua = (ROOT / "wezterm/lib/agent_status.lua").read_text(encoding="utf-8")
        self.assertIn(f'local KIND_BG = {{ waiting = "{tab["waiting"]}", error = "{tab["error"]}", '
                      f'done = "{tab["done"]}" }}', lua)
        agent = (ROOT / "iterm2/lib/agent.py").read_text(encoding="utf-8")
        self.assertIn(f'KIND_BG = {{"waiting": "{tab["waiting"]}", "error": "{tab["error"]}", '
                      f'"done": "{tab["done"]}"}}', agent)
        self.assertIn(f'KIND_TINT = {{"waiting": "{tint["waiting"]}", "error": "{tint["error"]}", '
                      f'"done": "{tint["done"]}"}}', agent)
        notify = (ROOT / "wezterm/notify.sh").read_text(encoding="utf-8")
        for kind, colour in tint.items():
            self.assertIn(f"{kind}) printf '{colour}' ;;", notify)
        bridge = (ROOT / "wezterm/wsl_bridge.py").read_text(encoding="utf-8")
        for kind, colour in tint.items():
            self.assertIn(f'"{kind}": "\\x1b]11;{colour}\\x1b\\\\"', bridge)
        summary = (ROOT / "wsl/agent-summary.py").read_text(encoding="utf-8")
        for kind in ("waiting", "done", "processing", "error"):
            self.assertIn(f"'{kind}': '{tab[kind]}'", summary)
        tmux = (ROOT / "wsl/tmux.conf").read_text(encoding="utf-8")
        for kind in ("waiting", "done", "error"):
            self.assertIn(f"#{{==:#{{@bootstrap_agent}},{kind}}},#[fg={tab[kind]}]", tmux)


if __name__ == "__main__":
    unittest.main()
