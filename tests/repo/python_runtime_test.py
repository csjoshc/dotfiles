"""One tooling interpreter: lib/python_runtime.py names it, platform.lua and the manifest agree."""
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "lib"))
import python_runtime  # noqa: E402


@pytest.mark.pure
def test_lua_and_manifest_name_the_same_interpreter_as_the_python_helper():
    lua = (REPO / "wezterm/lib/platform.lua").read_text()
    assert f'"/.local/bin/python{python_runtime.VERSION}"' in lua
    assert '"/usr/bin/python3"' in lua, "Linux keeps the distro interpreter, as tooling_python does"
    assert f'"/.local/bin/python{python_runtime.VERSION}"' in (REPO / "rex/init.lua").read_text()
    component = next(c for c in json.loads((REPO / "lib/component.json").read_text())["components"]
                     if c["id"] == "python-tooling")
    assert component["platforms"] == ["linux", "mac", "wsl"]
    assert component["check"] == ["python3", "lib/python_runtime.py", "--check"]
    assert component["apply"] == ["python3", "lib/python_runtime.py", "--install"]
    assert component["risk"] == "ask", "it downloads an interpreter"
    bom = (REPO / "BOM.md").read_text()
    assert f"uv python install {python_runtime.VERSION}" in bom
    assert f"~/.local/bin/python{python_runtime.VERSION}" in bom


# @pytest.mark.pure
# def test_path_is_uv_managed_on_a_mac_and_the_distro_interpreter_on_linux(tmp_path):
#     assert python_runtime.tooling_python("darwin", tmp_path) == str(tmp_path / ".local/bin" / f"python{python_runtime.VERSION}")
#     assert python_runtime.tooling_python("linux", tmp_path) == "/usr/bin/python3"


# def test_check_reports_missing_then_wrong_version_then_nothing(tmp_path):  # the probe is a real process, so not pure
#     path, uv = tmp_path / f"python{python_runtime.VERSION}", f"uv python install {python_runtime.VERSION}"
#     assert python_runtime.check(str(path), "darwin") == [f"MISSING  {path} ({uv})"]
#     path.write_text("#!/bin/sh\necho 3.9\n")
#     path.chmod(0o755)
#     assert python_runtime.check(str(path), "darwin") == [f"DRIFT    {path} is Python 3.9, want {python_runtime.VERSION} ({uv})"]
#     # A Linux drift names apt, not uv: the distro owns the interpreter and nothing here can change it.
#     assert python_runtime.check(str(path), "linux") == [
#         f"DRIFT    {path} is Python 3.9, want 3.12 or newer ({python_runtime.remedy('linux')})"]
#     assert "apt" in python_runtime.remedy("linux")
#     path.write_text(f"#!/bin/sh\necho {python_runtime.VERSION}\n")
#     assert python_runtime.check(str(path), "darwin") == []


# def test_linux_accepts_newer_distro_python_but_macos_keeps_its_pin(tmp_path):
#     path = tmp_path / "python3"
#     path.write_text("#!/bin/sh\necho 3.14\n")
#     path.chmod(0o755)
#     assert python_runtime.check(str(path), "linux") == []
#     assert python_runtime.check(str(path), "darwin")


# def test_install_runs_uv_on_a_mac_and_only_checks_on_linux(monkeypatch, tmp_path):
#     """dt up on WSL must not claim success while the check still fails, and must never call uv there."""
#     calls: list[list[str]] = []
#     real_run = subprocess.run
#
#     def run(argv, **kwargs):
#         calls.append(list(argv))
#         return subprocess.CompletedProcess(argv, 0) if argv[0] == "uv" else real_run(argv, **kwargs)
#
#     monkeypatch.setattr(python_runtime.subprocess, "run", run)
#     expected = python_runtime.tooling_python("darwin", tmp_path)
#     assert python_runtime.install("darwin", tmp_path) == [f"MISSING  {expected} ({python_runtime.remedy('darwin')})"]
#     assert calls == [["uv", "python", "install", python_runtime.VERSION]]
#     calls.clear()
#     assert python_runtime.install("linux", tmp_path) == python_runtime.check("/usr/bin/python3", "linux")
#     assert "uv" not in {argv[0] for argv in calls}


# @pytest.mark.pure
# def test_rendered_commands_never_trust_a_bare_python3():
#     """The consumers the component exists for: the Herdr macro renderer and the harness hook chokepoint."""
#     herdr = (REPO / "wezterm/herdr/config.py").read_text()
#     assert "tooling_python(home=home)" in herdr and '"python3"' not in herdr
#     for name in ("harnesslib.py", "claude.py", "codex.py"):
#         text = (REPO / "harness" / name).read_text()
#         assert not re.search(r'command\("python3"', text), name
#     panes = (REPO / "wezterm/lib/panes.lua").read_text()
#     assert "platform.python" in panes and '"python3"' not in panes
