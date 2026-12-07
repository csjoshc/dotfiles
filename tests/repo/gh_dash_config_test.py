"""config/gh-dash/config.yml keeps gh-dash from moving the primary clone off main."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
CONFIG = REPO / "config/gh-dash/config.yml"
YQ = shutil.which("yq")


@pytest.fixture(scope="module")
def config() -> dict:
    if YQ is None:
        pytest.skip("missing: yq")
    result = subprocess.run([str(YQ), "-o=json", ".", str(CONFIG)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_checkout_key_makes_a_worktree_instead_of_the_builtin(config: dict):
    # The built-in checkout is `gh pr checkout` in the primary clone (global AGENTS.md forbids that).
    keys = {k["key"]: k for k in config["keybindings"]["prs"]}
    assert "builtin" not in keys["c"]
    assert "worktree add" in keys["c"]["command"]
    assert all(k.get("builtin") != "checkout" for k in config["keybindings"]["prs"])


@pytest.mark.slow
def test_merge_and_approve_keys_reach_the_real_gh(config: dict):
    # gh-dash execs `gh`; with the guard first on PATH both die for lack of a terminal.
    keys = {k["key"]: k for k in config["keybindings"]["prs"]}
    for key, verb in (("m", "pr merge"), ("v", "pr review")):
        assert keys[key]["command"].startswith("PATH=/opt/homebrew/bin"), key
        assert verb in " ".join(keys[key]["command"].split())


@pytest.mark.slow
def test_merge_key_never_prompts_and_pauses_only_on_failure(config: dict):
    # gh asks for a method and branch deletion without flags; a failure must stay on screen.
    command = " ".join({k["key"]: k for k in config["keybindings"]["prs"]}["m"]["command"].split())
    assert "--merge" in command
    assert "--squash" not in command and "--rebase" not in command
    assert "--delete-branch" in command
    assert "GH_PROMPT_DISABLED=1" in command
    assert "|| {" in command and "read -r" in command and "exit 1" in command
    for unsafe in (" & ", "nohup", "disown", "HeadRefName"):
        assert unsafe not in command, unsafe


@pytest.mark.slow
def test_the_config_is_linked_on_the_mac():
    links = (REPO / "utils/lib/links_tables.sh").read_text()  # link-ok: the link tables are root-owned data
    assert 'config/gh-dash/config.yml   "$HOME/.config/gh-dash/config.yml"' in links
