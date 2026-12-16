"""Every terminal, tmux and prompt colour comes from theme/palette.json, in the role its file declares.

Each runtime file keeps its native format (Lua, TOML, JSON, iTerm2 plist keys, shell escapes), so the
test normalizes what it finds to lowercase #rrggbb. A new colour goes into the palette first.
Every tracked file is scanned except EXEMPT, so a new file with colours cannot slip past: it fails
until ROLES says which palette roles it uses. A colour shared by two roles (red is also tab.error)
passes when either is declared.
The Rex themes are pinned slot by slot: the app imports the files, so nothing else reads them.
av's pages are in Tokyo Night, which doc_css.colour_variables reads from a generated token block
embedded in doc_css.py itself (emitted from this palette by utils/tools/palette_tokens.py): no av
module holds an authored colour, and the block is proved byte-equal to the generator's output below.
"""
import json
import re
import subprocess
import unittest
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PALETTE = json.loads((ROOT / "theme/palette.json").read_text(encoding="utf-8"))

def _load_palette_tokens():
    import importlib.util
    spec = importlib.util.spec_from_file_location("palette_tokens_gen", ROOT / "utils/tools/palette_tokens.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_palette_tokens = _load_palette_tokens()  # the generator is the one home of the block markers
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
for _group, _prefix in (("tokyo_night", "night"), ("tokyo_night_day", "day")):
    for _name, _hex in PALETTE[_group].items():
        if not _name.startswith("_"):
            HEX_ROLES.setdefault(_hex, set()).add(f"{_prefix}.{_name}")
ANSI = {"base", "blue", "green", "pink", "red", "rosewater", "subtext0", "subtext1", "surface1", "surface2",
        "teal", "text", "yellow"}
TAB = {"tab.waiting", "tab.error", "tab.done"}
TINT = {"tint.waiting", "tint.error", "tint.done"}
TINT_LIGHT = {"tint_light.waiting", "tint_light.error", "tint_light.done"}
LATTE_ANSI = {f"latte.{n}" for n in ("base", "blue", "mauve", "red", "subtext0", "subtext1", "surface1",
                                      "surface2", "text")} | {f"ink.{n}" for n in ("green", "teal", "yellow")}
# Ghostty-format files Rex imports (BOM.md). Palette names for colours 0-15, then REX_KEYS, as the
# WezTerm schemes fill them: the built-in Catppuccin ones (dumped from wezterm 20261010), with
# look.lua's ink accents and grey cursor in light mode. iTerm2's profile differs: Latte's dark greys
# sit on 0 and 8, and Mocha's cursor text is base.
# The files carry no comment lines: the import is unverified and Ghostty's own theme files have none.
REX_KEYS = ("background", "foreground", "cursor-color", "cursor-text", "selection-background",
            "selection-foreground")
REX_THEMES = {
    "rex/themes/catppuccin-mocha": "surface1 red green yellow blue pink teal subtext1"
    " surface2 red green yellow blue pink teal subtext0 base text rosewater crust surface2 text",
    "rex/themes/catppuccin-latte": "latte.surface1 latte.red ink.green ink.yellow latte.blue latte.mauve ink.teal"
    " latte.subtext1 latte.surface2 latte.red ink.green ink.yellow latte.blue latte.mauve ink.teal latte.subtext0"
    " latte.base latte.text latte.overlay2 latte.base latte.surface2 latte.text",
}
ROLES = {
    "iterm2/lib/iterm_profile.py": ANSI | {"sky"} | LATTE_ANSI | {"ink.sky", "latte.overlay2"},
    "iterm2/lib/agent.py": TAB | TINT | TINT_LIGHT,
    "wezterm/lib/look.lua": {"blue", "crust", "mantle", "overlay0", "sky", "subtext0", "surface1", "surface2", "text", "yellow"}
    | {f"latte.{n}" for n in ("base", "blue", "mantle", "mauve", "overlay0", "overlay1", "overlay2", "subtext1", "surface2", "text")}
    | {f"ink.{n}" for n in ("green", "sky", "teal", "yellow")},
    "wezterm/lib/agent_status.lua": TAB | {"crust", "overlay0"},
    "wezterm/lib/broadcast.lua": {"crust", "red"},
    "lib/notify-wezterm.sh": TAB | TINT | TINT_LIGHT,
    "wezterm/wsl_bridge.py": TINT | TINT_LIGHT,
    "skills/todo/assets/workflow.py": {"base", "mantle", "overlay0", "text", "subtext0", "subtext1",
                                       "blue", "sky", "mauve", "green", "red", "teal", "pink", "peach"},
    "lib/tmux/theme-dark.conf": TAB | {"base", "blue", "crust", "mantle", "overlay1", "surface1", "surface2", "text"},
    "lib/tmux/theme-light.conf": {f"latte.{n}" for n in ("base", "blue", "mantle", "red", "subtext0", "surface1", "surface2", "text")} | {"ink.green", "ink.yellow"},
    "lib/notify-tmux.sh": TINT,
    "wezterm/tmux/tmux.conf": TAB | {"crust"},
    "wezterm/tmux/theme-dark.conf": TINT | {"base", "blue", "crust", "mantle", "overlay0", "subtext0", "surface1",
                                            "surface2", "text"},
    "wezterm/tmux/theme-light.conf": TINT_LIGHT | {f"latte.{n}" for n in ("base", "blue", "crust", "mantle", "overlay0",
                                                                          "subtext0", "surface1", "surface2",
                                                                          "text")},
    "zsh/starship.toml": {"blue", "mauve", "overlay0", "red", "yellow"}
    | {f"latte.{n}" for n in ("blue", "mauve", "red", "subtext0")} | {"ink.yellow"},
    **{path: set(names.split()) for path, names in REX_THEMES.items()},
}
# Not terminal colours: the palette itself, tools that keep their own theme on purpose (AGENTS.md),
# diagram render themes, and test fixtures, which may use any colour.
# The generated wezterm token file holds palette hexes by construction; the regeneration test below
# is its lockstep, so the literal scan skips it by exact path. The generated block in doc_css.py is
# stripped in colours() for the same reason (its authored remainder still scans).
EXEMPT = ("theme/palette.json", "theme/claude-orange.json", "obsidian/", "skills/diagram/palettes/",
          "wezterm/herdr/palette_tokens.json")
GEN_BEGIN = _palette_tokens.AV_START
GEN_END = _palette_tokens.AV_END
# Code and config that a terminal, tmux or prompt reads; prose and SVG docs show colours on purpose.
CODE = (".py", ".lua", ".sh", ".zsh", ".conf", ".toml", ".json", ".yaml", ".yml", ".ps1", ".js", ".mjs", ".ts")
HEX = re.compile(r"(?<![0-9A-Za-z])#([0-9A-Fa-f]{6})(?![0-9A-Za-z])")
# iTerm2 profile colours are bare hex strings under "... Color" keys.
ITERM = re.compile(r'Color": "([0-9A-Fa-f]{6})"')


def is_test(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return "tests/" in path or name.startswith("test_") or "_test." in name


def strip_generated(text: str) -> str:
    """`text` without its generated palette block. A begin marker whose end is missing (a diverged
    copy, a truncated file) raises: silently dropping the authored tail would blind the audit."""
    if GEN_BEGIN not in text:
        return text
    head, _, rest = text.partition(GEN_BEGIN)
    if GEN_END not in rest:
        raise ValueError("generated palette block begin marker without its end marker")
    _, _, tail = rest.partition(GEN_END)
    return head + tail


def colours(path: str) -> set[str]:
    # The generated palette block is stripped: the regeneration test is its lockstep.
    text = strip_generated((ROOT / path).read_text(encoding="utf-8"))
    return {"#" + h.lower() for h in HEX.findall(text) + ITERM.findall(text)}


def scanned() -> dict[str, set[str]]:
    """Tracked code files with a colour, minus EXEMPT and tests. zsh/zshrc and the Rex themes have no suffix,
    and av's files are scanned whatever theirs is."""
    listed = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True, check=True)
    found = {}
    for path in listed.stdout.splitlines():
        if path.startswith(EXEMPT) or is_test(path) or not (path.endswith(CODE) or path.startswith(("zsh/", "rex/themes/", "av/"))):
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
    @pytest.mark.slow
    def test_every_file_with_colours_declares_its_roles(self):
        self.assertEqual(set(scanned()), set(ROLES), "add new colour files to ROLES, or drop stale entries")

    @pytest.mark.slow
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

    @pytest.mark.slow
    def test_role_names_exist_in_the_palette(self):
        known = set().union(*HEX_ROLES.values())
        for path, roles in ROLES.items():
            with self.subTest(path=path):
                self.assertEqual(roles - known, set())

    @pytest.mark.slow
    def test_scan_catches_every_native_format(self):
        self.assertIn("#1e1e2e", colours("iterm2/lib/iterm_profile.py"))
        self.assertIn("#89b4fa", colours("lib/tmux/theme-dark.conf"))

    def test_agent_status_colours_match_on_every_frontend(self):
        tab, tint = STATUS["tab"], STATUS["tint"]
        kinds = ("waiting", "error", "done")
        self.assertEqual(kind_colours(read("wezterm/lib/agent_status.lua"), "local KIND_BG"), {k: tab[k] for k in kinds})
        agent = read("iterm2/lib/agent.py")
        self.assertEqual(kind_colours(agent, "KIND_BG ="), {k: tab[k] for k in kinds})
        self.assertEqual(kind_colours(agent, "KIND_TINT ="), {k: tint[k] for k in kinds})
        self.assertEqual(kind_colours(agent, "KIND_TINT_LIGHT ="), STATUS["tint_light"])
        # notify.sh lists the light tints first, then the dark ones.
        pairs = re.findall(r"(\w+)\) printf '(#[0-9a-f]{6})' ;;", read("lib/notify-wezterm.sh"))
        self.assertEqual(pairs, list(STATUS["tint_light"].items()) + list(tint.items()))
        for mode, want in (("dark", tint), ("light", STATUS["tint_light"])):
            theme = dict(re.findall(r"@th_tint_(\w+) '(#[0-9a-f]{6})'", read(f"wezterm/tmux/theme-{mode}.conf")))
            self.assertEqual(theme, dict(want), mode)
        bridge = read("wezterm/wsl_bridge.py")
        self.assertEqual(kind_colours(bridge, "colors ="), dict(tint))
        summary = {k: c for c, k in re.findall(r"#\[fg=(#[0-9a-f]{6})\]#\{E:@agents_(\w+)\}", read("lib/tmux/theme-dark.conf"))}
        self.assertEqual(summary, {k: tab[k] for k in ("waiting", "done", "processing", "error")})
        tmux = dict(re.findall(r"@bootstrap_agent\},(\w+)\},#\[fg=(#[0-9a-f]{6})\]", read("lib/tmux/theme-dark.conf")))
        self.assertEqual({k: tmux.get(k) for k in kinds}, {k: tab[k] for k in kinds})
        pill = dict(re.findall(r"#\{==:#\{E:@bar_kind\},(\w+)\},(#[0-9a-f]{6})", read("wezterm/tmux/tmux.conf")))
        self.assertEqual(pill, {k: tab[k] for k in kinds})
        badge = dict(re.findall(r"@bar_seg_(\w+) '#\[fg=(#[0-9a-f]{6})", read("wezterm/tmux/tmux.conf")))
        self.assertEqual({k: badge[k] for k in kinds}, {k: tab[k] for k in kinds})

    @pytest.mark.slow
    def test_rex_themes_fill_each_slot_from_the_palette(self):
        role_hex = {role: colour for colour, roles in HEX_ROLES.items() for role in roles}
        slots = [f"palette = {n}=" for n in range(16)] + [f"{key} = " for key in REX_KEYS]
        for path, names in REX_THEMES.items():
            want = [slot + role_hex[name] for slot, name in zip(slots, names.split(), strict=True)]
            self.assertEqual(read(path).splitlines(), want, path)

    @pytest.mark.slow
    def test_rex_latte_takes_the_accents_and_cursor_wezterm_sets(self):
        look, latte = read("wezterm/lib/look.lua"), read("rex/themes/catppuccin-latte").splitlines()
        ink = kind_colours(look, "ink = {")
        for slot, name in ((2, "green"), (3, "yellow"), (5, "magenta"), (6, "cyan")):
            for n in (slot, slot + 8):
                self.assertEqual(latte[n], f"palette = {n}={ink[name]}")
        [(cursor, cursor_text)] = re.findall(r'cursor_fg = "(#[0-9a-f]{6})", "#[0-9a-f]{6}", "(#[0-9a-f]{6})"', look)
        self.assertEqual(latte[18:20], [f"cursor-color = {cursor}", f"cursor-text = {cursor_text}"])

    def test_generated_tokens_match_the_palette(self):
        # Regeneration equality: committed tokens are the palette generator's output, byte for byte.
        # Hand-editing a token file (or a stale one after a palette change) fails here.
        gen = _palette_tokens
        rendered = gen.render(PALETTE)
        self.assertTrue(rendered, "palette token generator rendered no files")
        for rel, text in rendered.items():
            with self.subTest(path=rel):
                committed = (ROOT / rel).read_text(encoding="utf-8")
                if rel == gen.AV_FILE:  # the av tokens are a block inside doc_css.py, not a whole file
                    committed = gen.extract_block(committed)
                self.assertEqual(committed, text,
                                 f"{rel} is not the palette generator's output; run python3 utils/tools/palette_tokens.py")

    def test_strip_generated_fails_loudly_without_the_end_marker(self):
        with self.assertRaises(ValueError):
            strip_generated(f"authored\n{GEN_BEGIN}\n#123456\n")
        self.assertEqual(strip_generated("no markers\n#123456\n"), "no markers\n#123456\n")

    def test_extract_and_splice_require_unique_line_anchored_markers(self):
        gen = _palette_tokens
        block = gen.av_block(PALETTE)
        # A marker mentioned inside an authored string above the block is not the block's marker.
        text = f'head = "{gen.AV_START}"\n' + block + "authored tail\n"
        self.assertEqual(gen.splice(text, block), text)
        self.assertEqual(gen.splice(gen.splice(text, block), block), gen.splice(text, block))
        # Duplicate whole-line markers, a missing end, and end-before-begin all fail loudly.
        for broken in (block + block, f"{gen.AV_START}\nx = 1\n", f"{gen.AV_END}\nx = 1\n{gen.AV_START}\n"):
            with self.subTest(broken=broken[:30]):
                with self.assertRaises(ValueError):
                    gen.extract_block(broken)
                with self.assertRaises(ValueError):
                    gen.splice(broken, block)
        with self.assertRaises(ValueError):  # a replacement without marker lines is not a block
            gen.splice(text, "TOKYO_NIGHT = {}\n")

    @pytest.mark.slow
    def test_av_reads_tokyo_night_through_variables_alone(self):
        self.assertEqual(set(PALETTE["tokyo_night"]), set(PALETTE["tokyo_night_day"]), "a role has a colour in both themes")
        # Every av file is scanned (the generated token block in doc_css.py stripped, as regeneration
        # proves it), so one holding an authored colour fails until ROLES declares it, and none may
        # be: a literal in a page or in the board client is a second palette where a variable is meant.
        self.assertEqual([path for path in ROLES if path.startswith("av/")], [])

if __name__ == "__main__":
    unittest.main()
