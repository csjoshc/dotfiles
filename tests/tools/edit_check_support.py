"""Support for the split test files: shared imports, fixtures and helpers."""

import contextlib
import io
import json
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[2] / "lib/tools"  # link-ok: base package owns the repository tooling

sys.path.insert(0, str(HERE))

import edit_check  # noqa: E402  # link-ok: base package owns the repository tooling

SCRIPT = HERE / "edit_check.py"

def git(repo: Path, *args: str) -> str:
    cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(repo), *args]
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout

def new_repo(path: Path) -> Path:
    # No template: the machine's guard hooks have no place in a throwaway repo.
    subprocess.run(["git", "init", "-q", "--template=", "-b", "main", str(path)], check=True)
    return path

@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One repo for the module: no ruff config at the root, `cfg/` configures ruff with F and B."""
    root = new_repo(tmp_path_factory.mktemp("edit-check") / "repo")
    (root / "README.md").write_text("readme\n")
    (root / "cfg").mkdir()
    (root / "cfg/pyproject.toml").write_text('[tool.ruff.lint]\nselect = ["F", "B"]\n')
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root

@pytest.fixture(scope="module")
def configured(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A repo that turns on mypy and selene, and whose .shellcheckrc disables SC2034."""
    root = new_repo(tmp_path_factory.mktemp("edit-check") / "configured")
    # pretty wraps mypy's messages over lines; the hook must still read them whole.
    (root / "pyproject.toml").write_text("[tool.mypy]\npretty = true\n")
    (root / "selene.toml").write_text("")
    (root / ".shellcheckrc").write_text("disable=SC2034\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root

def needs(*tools: str) -> pytest.MarkDecorator:
    missing = [tool for tool in tools if not shutil.which(tool)]
    return pytest.mark.skipif(bool(missing), reason=f"not installed: {', '.join(missing)}")

def committed(repo: Path, rel: str, text: str) -> Path:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    git(repo, "add", rel)
    git(repo, "commit", "-q", "-m", rel)
    return path

def hook(stdin: str, tool_timeout: float = 60.0) -> str:
    """main() in this process, returning stdout; it must exit 0 whatever the input."""
    out = io.StringIO()
    with pytest.MonkeyPatch.context() as patch, contextlib.redirect_stdout(out):
        patch.setattr(sys, "stdin", io.StringIO(stdin))
        # A probe timeout skips the file silently, and a tool timeout replaces its findings with one
        # line, so a loaded machine must not turn either into "". A test that wants a timeout asks here.
        patch.setattr(edit_check, "PROBE_TIMEOUT", 60.0)
        patch.setattr(edit_check, "TOOL_TIMEOUT", tool_timeout)
        assert edit_check.main() == 0
    return out.getvalue()

def hook_real_budgets(stdin: str) -> tuple[str, float]:
    """main() at the shipped probe and tool budgets (no raises), timed."""
    out = io.StringIO()
    start = time.perf_counter()
    with pytest.MonkeyPatch.context() as patch, contextlib.redirect_stdout(out):
        patch.setattr(sys, "stdin", io.StringIO(stdin))
        assert edit_check.main() == 0
    return out.getvalue(), time.perf_counter() - start

def edit(path: Path) -> str:
    """The hook's stdout after a Devin edit of path."""
    return hook(json.dumps({"tool_name": "edit", "cwd": str(path.parent),
                            "tool_input": {"file_path": str(path), "old_string": "a", "new_string": "b"}}))

def context(out: str) -> str:
    data = json.loads(out)
    assert data["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    return data["hookSpecificOutput"]["additionalContext"]

PATCH = """*** Begin Patch
*** Update File: src/a.py
@@
-x = 1
+x = 2
*** Add File: b.py
+y = 1
*** Update File: old.py
*** Move to: pkg/new.py
*** End Patch"""

@pytest.fixture
def git_only_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A bin dir holding only git, set as PATH; a test adds its own ruff there or leaves it out."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    git_path = shutil.which("git")
    assert git_path
    (bin_dir / "git").symlink_to(git_path)
    monkeypatch.setenv("PATH", str(bin_dir))
    yield bin_dir

TYPE_ERROR = 'x: int = 1\ny: int = "s"\n'

MYPY_LINE = 'assignment Incompatible types in assignment (expression has type "str", variable has type "int")'

SC2034 = "SC2034 x appears unused. Verify use (or export if used externally)."

UNUSED_LUA = "local function f()\n  local unused = 1\n  return 1\nend\nreturn f\n"

TOOL_CODES = {"mypy": "assignment", "shellcheck": "SC2034", "luac": "luac", "selene": "unused_variable"}

TOOL_PATHS = {tool: shutil.which(tool) for tool in TOOL_CODES}  # read before git_only_path narrows PATH

RATCHET_CONFIG = """[tool.ruff.lint]
select = ["F"]

[tool.edit_check]
ruff-select = ["ANN201"]
exclude = ["**/test_*.py"]
"""

NEW_FUNCTION = "x = 1\n\n\ndef public():\n    return 1\n"

ANN201 = "ANN201 Missing return type annotation for public function `public`"

@pytest.fixture
def ratcheted(tmp_path: Path) -> Path:
    """A repo whose [tool.edit_check] adds ANN201 on changed lines; its own repo, as CLI tests stage files."""
    root = new_repo(tmp_path / "ratcheted")
    (root / "pyproject.toml").write_text(RATCHET_CONFIG)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root

@pytest.fixture
def coupled(tmp_path: Path) -> Path:
    """A repo that turns the coupling check on: the root reads app, app reads lib, and four folders read nothing."""
    root = new_repo(tmp_path / "coupled")
    files = {"pyproject.toml": "[tool.edit_check]\ncoupling = true\n", "top.zsh": '. "$REPO/app/run.zsh"\n',
             "app/run.zsh": '. "$REPO/lib/common.zsh"\n', "lib/common.zsh": "echo shared\n",
             "lib/private.zsh": "echo private\n", "one/a.txt": "", "two/b.txt": "", "three/c.txt": "", "four/d.txt": ""}
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root

COUPLING = "edit-check: this edit adds coupling between top-level folders, or between files inside one:"

def cli(*args: str | Path) -> tuple[int, str]:
    """main(args) in this process: the exit code and stdout."""
    out = io.StringIO()
    with pytest.MonkeyPatch.context() as patch, contextlib.redirect_stdout(out):
        patch.setattr(edit_check, "PROBE_TIMEOUT", 60.0)
        patch.setattr(edit_check, "TOOL_TIMEOUT", 60.0)
        code = edit_check.main([str(arg) for arg in args])
    return code, out.getvalue()

OLD_FUNCTION = "def old():\n    return 1\n\n\nx = 1\n"

WIDE_FUNCTION = ("def wide(first: int, second: int, third: int, fourth: int, fifth: int, sixth: int) -> int:\n"
                 "    return first\n")

ACT_HEADER = "from collections.abc import Callable\nfrom pathlib import Path\nfrom typing import Any\n\n\n"

ACT_BASE = ACT_HEADER + "def step(project: Path) -> None:\n    return None\n"

ACT_SIGNATURE = ("def step(project: Path, verb: Any, bead: Any, harness: Any = None, folder: Any = None,  # noqa: PLR0913\n"
                 "         changed: Callable[[Path], None] | None = None, request: Any = None) -> None:\n"
                 "    return None\n")

@pytest.fixture
def shipped_ratchet(tmp_path: Path) -> Path:
    """A repo carrying this repo's own pyproject, so the ratchet rules under test are the shipped ones."""
    root = new_repo(tmp_path / "shipped")
    shutil.copyfile(Path(__file__).resolve().parents[2] / "pyproject.toml", root / "pyproject.toml")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root

def staged_change(root: Path, rel: str, before: str, after: str) -> Path:
    path = committed(root, rel, before)
    path.write_text(after)
    git(root, "add", rel)
    return path

def moved_repo(tmp_path: Path, refs: dict[str, str]) -> Path:
    """A repo whose oldlib/tool.sh moves to lib/tool.sh; refs are committed before the move."""
    root = new_repo(tmp_path / "moved")
    committed(root, "oldlib/tool.sh", "#!/bin/sh\necho tool\n")
    for rel, text in refs.items():
        committed(root, rel, text)
    (root / "lib").mkdir()
    git(root, "mv", "oldlib/tool.sh", "lib/tool.sh")
    return root
