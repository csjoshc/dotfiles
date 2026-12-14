"""VS Code defaults: settings and keybindings are copied once, extensions are only added.

vscode_setup runs from vscode/vscode.sh in bash, against a throwaway user dir and a stub `code` that
records install requests; one bootstrap.sh run checks that bootstrap.sh calls it with this repo's files.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
# bootstrap.sh's own shell options, so vscode_setup fails here the way it would fail there.  # link-ok: base package owns the shared shell library
SETUP = 'set -euo pipefail; . "$LIB_COMMON/common.sh"; . "$LIB_VSCODE/vscode.sh"; vscode_setup'
# vscode_setup starts a process or two per extension, about 30 ms each under load, so the library
# tests read this short list; the pure tests and the bootstrap.sh run read the real one.
EXTENSIONS = "# A comment\nPublisher.One\n\npublisher.two\n"
SETTINGS = '{"editor.fontSize": 12}\n'
KEYBINDINGS = '[{"key": "cmd+k"}]\n'


def listed_extensions() -> list[str]:
    lines = (REPO / "vscode/extensions.txt").read_text().splitlines()
    return sorted(line for line in lines if line and not line.startswith("#"))


def code_stub(installed: Path, have: Path) -> str:
    """A `code` that appends each install to `installed` and lists `have` as already installed."""
    return ("case \"$1\" in\n"
            f"  --install-extension) printf '%s\\n' \"$2\" >> '{installed}' ;;\n"
            f"  --list-extensions) cat '{have}' 2>/dev/null ;;\n"
            "esac\n"
            "exit 0")


class VSCode:
    """vscode_setup with REPO, HOME, the user dir and a stub `code` under `root`."""

    def __init__(self, root: Path) -> None:
        self.repo = root / "repo"
        self.home = root / "home"
        self.user = root / "vs"
        self.installed = root / "installed"
        self.have = root / "have"
        self.bin = root / "bin"
        (self.repo / "vscode").mkdir(parents=True)
        for name, text in {"settings.json": SETTINGS, "keybindings.json": KEYBINDINGS,
                           "extensions.txt": EXTENSIONS}.items():
            (self.repo / "vscode" / name).write_text(text)
        self.home.mkdir()
        self.bin.mkdir()
        code = self.bin / "code"
        code.write_text(f"#!/bin/sh\n{code_stub(self.installed, self.have)}\n")
        code.chmod(0o755)

    def run(self, dry: bool = False) -> list[str]:
        """Runs vscode_setup and returns its output lines, stdout and stderr interleaved."""
        env = {**os.environ, "HOME": str(self.home), "BOOTSTRAP_VSCODE_USER_DIR": str(self.user),
               "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}", "LIB_VSCODE": str(REPO / "vscode"), "LIB_COMMON": str(REPO / "lib" / "shell"),
               "REPO": str(self.repo), "DRY": str(int(dry))}
        result = subprocess.run(["bash", "-c", SETUP], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, timeout=60)
        assert result.returncode == 0, result.stdout
        return result.stdout.splitlines()

    def installs(self) -> list[str]:
        return sorted(self.installed.read_text().splitlines()) if self.installed.exists() else []


@pytest.fixture
def vscode(tmp_path: Path) -> VSCode:
    return VSCode(tmp_path)


def settings_of(path: Path) -> dict:
    text = "\n".join(line for line in path.read_text().splitlines() if not line.lstrip().startswith("//"))
    return json.loads(text)


def test_a_fresh_machine_gets_real_copies_and_every_listed_extension(vscode):
    out = vscode.run()
    user = vscode.user
    assert out == [f"copy     vscode/settings.json -> {user}/settings.json",
                   f"copy     vscode/keybindings.json -> {user}/keybindings.json"]
    assert not (user / "settings.json").is_symlink()
    assert (user / "settings.json").read_text() == SETTINGS
    assert (user / "keybindings.json").read_text() == KEYBINDINGS
    # The comment and the blank line are not extensions.
    assert vscode.installs() == ["Publisher.One", "publisher.two"]


@pytest.mark.slow
def test_edits_survive_a_rerun_and_nothing_is_backed_up(vscode):
    vscode.user.mkdir()
    (vscode.user / "settings.json").write_text('{"editor.fontSize": 9}\n')
    (vscode.user / "keybindings.json").write_text("[]\n")
    out = vscode.run()
    assert out == ["ok       vscode settings.json exists, left as is",
                   "ok       vscode keybindings.json exists, left as is"]
    assert (vscode.user / "settings.json").read_text() == '{"editor.fontSize": 9}\n'
    assert (vscode.user / "keybindings.json").read_text() == "[]\n"
    assert sorted(p.name for p in vscode.user.iterdir()) == ["keybindings.json", "settings.json"]


@pytest.mark.slow
def test_installed_extensions_are_not_reinstalled_whatever_their_case(vscode):
    vscode.have.write_text("PUBLISHER.ONE\nPUBLISHER.TWO\n")
    out = vscode.run()
    assert vscode.installs() == []
    assert out == [f"copy     vscode/settings.json -> {vscode.user}/settings.json",
                   f"copy     vscode/keybindings.json -> {vscode.user}/keybindings.json",
                   "ok       vscode ext Publisher.One", "ok       vscode ext publisher.two"]


@pytest.mark.slow
def test_a_dry_run_copies_and_installs_nothing(vscode):
    out = vscode.run(dry=True)
    user, src = vscode.user, vscode.repo / "vscode"
    assert out == [f"copy     vscode/settings.json -> {user}/settings.json",
                   f"[dry-run] mkdir -p {user}",
                   f"[dry-run] cp {src}/settings.json {user}/settings.json",
                   f"copy     vscode/keybindings.json -> {user}/keybindings.json",
                   f"[dry-run] mkdir -p {user}",
                   f"[dry-run] cp {src}/keybindings.json {user}/keybindings.json"]
    assert not user.exists()
    assert vscode.installs() == []


@pytest.mark.slow
@pytest.mark.pure
def test_the_shipped_settings_use_project_environments_and_explicit_formatting():
    settings = settings_of(REPO / "vscode/settings.json")
    assert settings["python.defaultInterpreterPath"] == "${workspaceFolder}/.venv"
    assert settings["editor.formatOnSave"] is True
    assert settings["editor.codeActionsOnSave"] == {"source.fixAll.eslint": "explicit"}
    assert settings["prettier.requireConfig"] is True
    default = settings["editor.defaultFormatter"]
    assert settings.get("[typescript]", {}).get("editor.defaultFormatter", default) == "esbenp.prettier-vscode"
    assert settings.get("[typescriptreact]", {}).get("editor.defaultFormatter", default) == "esbenp.prettier-vscode"
    assert settings["[python]"]["editor.defaultFormatter"] == "ms-python.black-formatter"
    assert settings["workbench.diffEditorAssociations"]["*.md"] == "default"
    assert settings["telemetry.telemetryLevel"] == "off"


@pytest.mark.slow
@pytest.mark.pure
def test_the_extension_list_covers_shell_toml_and_editorconfig_without_format_code_action():
    want = listed_extensions()
    assert {"timonwong.shellcheck", "tamasfe.even-better-toml", "editorconfig.editorconfig"} <= set(want)
    assert "rohit-gohri.format-code-action" not in want


@pytest.mark.slow
def test_bootstrap_copies_the_defaults_and_installs_the_extensions(sandbox):
    installed = sandbox.root / "installed"
    sandbox.stub("code", code_stub(installed, sandbox.root / "have"))
    user = sandbox.root / "vs"
    home = sandbox.home("fresh")
    out = sandbox.run(home, "--no-sync", env={"BOOTSTRAP_VSCODE_USER_DIR": str(user)})
    # --no-sync returns before the skills call-out and the MCP starter.
    assert "sync: skipped (--no-sync)" in out, out
    assert not (home / ".secrets").exists()
    for name in ("settings.json", "keybindings.json"):
        assert (user / name).read_bytes() == (REPO / "vscode" / name).read_bytes(), name
    assert sorted(installed.read_text().splitlines()) == listed_extensions()
