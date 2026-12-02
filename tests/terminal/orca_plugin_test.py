"""Orca hosts the Herdr client in one terminal: its plugin forwards the chords WezTerm's Herdr mode binds,
as the bytes WezTerm sends, and its shortcut preset takes Orca's own defaults off those chords."""

import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "utils/tools"))
import orca_plugin  # noqa: E402

NODE = shutil.which("node")
PLUGIN = ROOT / "orca/plugin"


def herdr_config() -> str:
    """The Herdr config WezTerm's adapter renders: where the prefix and the terminal's title are decided."""
    spec = importlib.util.spec_from_file_location("orca_test_herdr_config", ROOT / "wezterm/herdr/config.py")
    assert spec is not None and spec.loader is not None
    config = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(config)
    return config.render("dark", Path("/Users/me"))


def forwards() -> dict[str, str]:
    """Chord -> the text the plugin types for it, read from the files Orca loads. The manifest writes a
    chord with spaces around each `+`; they are dropped here."""
    manifest = json.loads((PLUGIN / "orca-plugin.json").read_text())
    inputs = orca_plugin.inputs_of((PLUGIN / "forward.mjs").read_text())
    return {key["key"].replace(" ", ""): inputs[key["command"]] for key in manifest["contributes"]["keybindings"]}


@pytest.mark.pure
def test_the_generated_files_match_the_tables_they_come_from():
    for path, text in orca_plugin.outputs().items():
        assert path.read_text() == text, f"stale {path.relative_to(ROOT)}; run python utils/tools/orca_plugin.py"


# @pytest.mark.pure
# def test_a_chord_types_what_wezterm_sends_herdr_for_it():
#     # What herdr_frontend.lua sends after Herdr's prefix for each chord, written out by hand.
#     typed = forwards()
#     # Every chord starts with Ctrl+B, the prefix the Herdr config is rendered with.
#     assert 'prefix = "ctrl+b"' in herdr_config() and all(text.startswith("\x02") for text in typed.values())
#     sent = {chord: text[1:] for chord, text in typed.items()}
#     assert sent["Cmd+D"] == "v" and sent["Cmd+E"] == "e" and sent["Cmd+Shift+G"] == "G"
#     assert sent["Cmd+T"] == "c" and sent["Cmd+F"] == "[/"
#     assert [sent[f"Cmd+{n}"] for n in range(1, 10)] == list("123456789")
#     assert sent["Cmd+Alt+ArrowLeft"] == "\x1b[D" and sent["Cmd+Ctrl+ArrowUp"] == "\x1b[1;2A"
#     assert sent["Cmd+Shift+ArrowDown"] == ")" and sent["Cmd+BracketLeft"] == "\x1b[Z"
#     # Mac chords only: `Mod` is Ctrl elsewhere, where Ctrl+W and Ctrl+E belong to the shell.
#     assert all(chord.startswith("Cmd+") for chord in sent)


WEZTERM = shutil.which("wezterm") or "/Applications/WezTerm.app/Contents/MacOS/wezterm"
SENDS = re.compile(r"\{ key = '((?:[^'\\]|\\.)*)', mods = '([A-Z|]+)', action = act\.SendString '((?:[^'\\]|\\.)*)' \}")


# @pytest.mark.skipif(sys.platform != "darwin" or not Path(WEZTERM).is_file(), reason="missing: WezTerm on a Mac")
# def test_each_chord_types_the_bytes_wezterms_own_key_table_sends(tmp_path):
#     """Not the reference this plugin is generated from: the key table WezTerm resolves from the repo's
#     config in Herdr mode, with no file of the caller's home in it."""
#     env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin", "WEZTERM_FRONTEND": "herdr"}
#     # A one-shot run starts no config watcher: that blocks for seconds when fseventsd is busy.
#     argv = [WEZTERM, "--config-file", str(ROOT / "wezterm/wezterm.lua"),
#             "--config", "automatically_reload_config=false", "show-keys", "--lua"]
#     done = subprocess.run(argv, capture_output=True, text=True, timeout=45, env=env)
#     assert done.returncode == 0, done.stderr[-500:]
#     names = {"SUPER": "Cmd", "SHIFT": "Shift", "ALT": "Alt", "CTRL": "Ctrl"}
#     keys = {"LeftArrow": "ArrowLeft", "RightArrow": "ArrowRight", "UpArrow": "ArrowUp", "DownArrow": "ArrowDown",
#             "[": "BracketLeft", "]": "BracketRight", "/": "Slash"}
#     escapes = {"t": "\t", "f": "\f", "n": "\n", "r": "\r"}
#
#     def plain(text):
#         text = re.sub(r"\\u\{([0-9a-fA-F]+)\}", lambda found: chr(int(found.group(1), 16)), text)
#         return re.sub(r"\\(.)", lambda found: escapes.get(found.group(1), found.group(1)), text)
#
#     wezterm = {}
#     for key, mods, sent in SENDS.findall(done.stdout.split("key_tables", 1)[0]):
#         key, held = plain(key), [names[mod] for mod in mods.split("|")]
#         if len(key) == 1 and key.isalpha() and key.isupper() and "Shift" not in held:
#             held.append("Shift")  # WezTerm writes Shift+letter as the capital letter
#         wezterm[orca_plugin.canonical("+".join([*held, keys.get(key, key)]))] = plain(sent)
#     typed = {orca_plugin.canonical(chord): text for chord, text in forwards().items()}
#     assert len(typed) >= 46
#     assert {chord: wezterm.get(chord) for chord in typed} == typed


# @pytest.mark.pure
# def test_every_behavior_wezterm_forwards_on_a_chord_is_forwarded_here():
#     reference = json.loads((ROOT / "docs/terminal-bindings.json").read_text())["behaviors"]
#     # herdr_frontend.lua forwards a behavior of bindings.json that has a code.
#     entries = json.loads((ROOT / "herdr/bindings.json").read_text())
#     herdr = {entry["behavior"] for entry in entries if "behavior" in entry and "code" in entry}
#     chorded = {
#         row["id"]
#         for row in reference
#         if row["targets"]["wezterm-mac"].get("bindings") and (row["id"] in herdr or row["id"] == "tab.select")
#     }
#     manifest = json.loads((PLUGIN / "orca-plugin.json").read_text())
#     commands = {command["id"] for command in manifest["contributes"]["commands"]}
#     # Tab N is one behavior in the reference and a command per tab here.
#     assert {re.sub(r"^tab\.select\.\d$", "tab.select", name) for name in commands} == chorded
#     assert len(chorded) >= 38, "the reference lost behaviors"


# @pytest.mark.pure
# def test_no_default_orca_shortcut_is_left_on_a_forwarded_chord():
#     defaults = json.loads((ROOT / "orca/defaults.json").read_text())["darwin"]
#     preset = json.loads((ROOT / "orca/keybindings.json").read_text())["platforms"]["darwin"]
#     taken = {orca_plugin.canonical(chord) for chord in forwards()}
#     for action, chords in {**defaults, **preset}.items():
#         for chord in chords:
#             assert not orca_plugin.collisions(action, chord, taken), f"{action} keeps {chord}"
#     # What Orca keeps is its own: a default the preset changes loses only the chords that collide.
#     assert preset["workspace.create"] == ["Mod+N"] and preset["terminal.splitRight"] == []


# @pytest.mark.pure
# def test_the_settings_give_wezterms_dark_translucency_and_leave_agent_hooks_to_the_harness():
#     settings = json.loads((ROOT / "orca/settings.json").read_text())
#     # look.lua's dark theme: `opacity = 0.95` with a blur behind it.
#     [dark, _light] = re.findall(r"^\t\topacity = ([0-9.]+),$", (ROOT / "wezterm/lib/look.lua").read_text(), re.M)
#     assert settings["terminalBackgroundOpacity"] == float(dark) == 0.95 and settings["windowMaterial"] == "blur"
#     # A plugin chord reaches a focused terminal only under this policy, and harness/ alone writes agent hooks.
#     assert settings["terminalShortcutPolicy"] == "orca-first" and settings["agentStatusHooksEnabled"] is False


DRIVER = """
import activate from %s
const [terminals, command, accepted] = JSON.parse(process.argv[2])
const registered = {}, calls = []
const answers = { "workspace.readContext": { terminals }, "terminal.sendText": { accepted } }
const orca = {
  commands: { register: (id, run) => { registered[id] = run } },
  host: { call: async (name, params) => { calls.push([name, params]); return answers[name] } },
}
activate(orca)
let failed = null
try { await registered[command]() } catch (error) { failed = error.message }
console.log(JSON.stringify({ count: Object.keys(registered).length, calls, failed }))
"""


# @pytest.mark.skipif(not NODE, reason="missing: node")
# def test_the_worker_types_into_the_one_herdr_terminal_and_refuses_to_guess(tmp_path):
#     driver = tmp_path / "driver.mjs"
#     driver.write_text(DRIVER % json.dumps(str(PLUGIN / "main.mjs")))
#
#     def press(terminals, accepted=True):
#         assert NODE
#         argv = [NODE, str(driver), json.dumps([terminals, "pane.clone_right", accepted])]
#         done = subprocess.run(argv, capture_output=True, text=True, timeout=30)
#         assert done.returncode == 0, done.stderr
#         return json.loads(done.stdout)
#
#     # The title the worker looks for is the one the Herdr config asks for.
#     assert 'window_title = "{workspace} - Herdr"' in herdr_config()
#     shell, herdr = {"id": "t1", "title": "zsh"}, {"id": "t2", "title": "dotfiles - Herdr"}
#     seen = press([shell, herdr])
#     manifest = json.loads((PLUGIN / "orca-plugin.json").read_text())
#     assert seen["failed"] is None and seen["count"] == len(manifest["contributes"]["commands"])
#     assert seen["calls"][-1] == ["terminal.sendText", {"terminalId": "t2", "text": "\x02e"}]
#     # No Herdr terminal, or two: nothing is typed anywhere, and Orca shows that the command failed.
#     for terminals in ([shell], [herdr, {"id": "t3", "title": "work - Herdr"}]):
#         seen = press(terminals)
#         assert "Herdr" in seen["failed"] and [name for name, _ in seen["calls"]] == ["workspace.readContext"]
#     # A terminal that did not take the bytes is a failed command, which Orca shows, not a silent one.
#     assert "did not take" in press([shell, herdr], accepted=False)["failed"]
