"""One tooling interpreter: lib/python_runtime.py names it, platform.lua and the manifest agree."""
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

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


@pytest.mark.pure
def test_tooling_python_resolves_the_platform_path(tmp_path):
    assert python_runtime.tooling_python("darwin", tmp_path) == str(
        tmp_path / ".local/bin" / f"python{python_runtime.VERSION}"
    )
    assert python_runtime.tooling_python("linux", tmp_path) == "/usr/bin/python3"


@pytest.mark.pure
@pytest.mark.parametrize(("platform", "version", "expected", "remedy"), [
    ("darwin", None, "MISSING  {path} ({remedy})", f"uv python install {python_runtime.VERSION}"),
    ("darwin", "3.9", "DRIFT    {path} is Python 3.9, want {pin} ({remedy})",
     f"uv python install {python_runtime.VERSION}"),
    ("darwin", python_runtime.VERSION, "", ""),
    ("darwin", "3.14", "DRIFT    {path} is Python 3.14, want {pin} ({remedy})",
     f"uv python install {python_runtime.VERSION}"),
    ("linux", "3.9", "DRIFT    {path} is Python 3.9, want {pin} or newer ({remedy})",
     "apt owns it; use a supported Ubuntu release"),
    ("linux", "3.14", "", ""),
])
def test_check_reports_platform_interpreter_problems(tmp_path, monkeypatch, platform, version, expected, remedy):
    path = tmp_path / "python3"
    if version is not None:
        path.touch(mode=0o755)

    def run(argv, **kwargs):
        assert version is not None
        assert argv[0] == str(path) and argv[1] == "-c"
        return subprocess.CompletedProcess(argv, 0, stdout=version + "\n")

    monkeypatch.setattr(python_runtime.subprocess, "run", run)
    assert python_runtime.check(str(path), platform) == (
        [expected.format(path=path, pin=python_runtime.VERSION, remedy=remedy)] if expected else []
    )


@pytest.mark.pure
@pytest.mark.parametrize(("platform", "downloads"), [("darwin", True), ("linux", False)])
def test_install_checks_the_interpreter_and_only_downloads_on_mac(tmp_path, monkeypatch, platform, downloads):
    calls: list[list[str]] = []
    path = str(tmp_path / ".local/bin" / f"python{python_runtime.VERSION}") if downloads else "/usr/bin/python3"

    def missing(candidate, mode):
        assert candidate == path and mode == os.X_OK
        return False

    def run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(python_runtime, "os", SimpleNamespace(access=missing, X_OK=os.X_OK))
    monkeypatch.setattr(python_runtime.subprocess, "run", run)
    assert python_runtime.install(platform, tmp_path) == [f"MISSING  {path} ({python_runtime.remedy(platform)})"]
    assert calls == ([["uv", "python", "install", python_runtime.VERSION]] if downloads else [])
