"""Every terminal, tmux and prompt colour comes from theme/palette.json.

Each runtime file keeps its native format (Lua, TOML, JSON, iTerm2 plist keys, shell escapes), so the
test normalizes what it finds to lowercase #rrggbb. A new colour goes into the palette first.
The runtime scan checks membership in the palette union only, not which role a file uses; the
agent-status test below pins the per-kind roles. RUNTIME is a hand-kept list: a new file with
colours must be added (a glob would sweep in files that legitimately have none).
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


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def kind_colours(text: str, anchor: str) -> dict[str, str]:
    """kind -> colour pairs of the table starting at `anchor` (Lua, Python or escape-wrapped)."""
    start = text.index(anchor)
    end = text.index("}", start)
    pairs = re.findall(r"[\"']?(\w+)[\"']?\s*[:=]\s*[\"'](?:\\x1b\]11;)?(#[0-9a-f]{6})", text[start:end])
    return dict(pairs)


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
        kinds = ("waiting", "error", "done")
        self.assertEqual(kind_colours(read("wezterm/lib/agent_status.lua"), "local KIND_BG"), {k: tab[k] for k in kinds})
        agent = read("iterm2/lib/agent.py")
        self.assertEqual(kind_colours(agent, "KIND_BG ="), {k: tab[k] for k in kinds})
        self.assertEqual(kind_colours(agent, "KIND_TINT ="), {k: tint[k] for k in kinds})
        notify = read("wezterm/notify.sh")
        self.assertEqual(dict(re.findall(r"(\w+)\) printf '(#[0-9a-f]{6})' ;;", notify)), dict(tint))
        bridge = read("wezterm/wsl_bridge.py")
        self.assertEqual(kind_colours(bridge, "colors ="), dict(tint))
        summary = kind_colours(read("wsl/agent-summary.py"), "COLORS =")
        self.assertEqual(summary, {k: tab[k] for k in ("waiting", "done", "processing", "error")})
        tmux = dict(re.findall(r"@bootstrap_agent\},(\w+)\},#\[fg=(#[0-9a-f]{6})\]", read("wsl/tmux.conf")))
        self.assertEqual({k: tmux.get(k) for k in kinds}, {k: tab[k] for k in kinds})

if __name__ == "__main__":
    unittest.main()
