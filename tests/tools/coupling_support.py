"""Support for the split test files: shared imports, fixtures and helpers."""

import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[2] / "lib/tools"  # link-ok: base package owns the repository tooling

sys.path.insert(0, str(HERE))

import coupling  # noqa: E402  # link-ok: base package owns the repository tooling

TREE = ["Manifest", "cfg/managed.json", "suite/run.sh", "base/lib/packs.sh", "base/tools/cli.py",
        "term/lib/panes.lua", "term/suite/run.sh", "core/lease.py", "core/lib/packs.sh", "core/notify.sh"]

REPO = coupling.Checkout(Path("."), frozenset(TREE),
                         frozenset(d.as_posix() for p in TREE for d in Path(p).parents) - {"."},
                         {"cli": "base/tools/cli.py", "lease": "core/lease.py"})

BINARY = {"a": {"b", "c"}, "b": {"d", "e"}, "c": {"f", "g"}}

RING = {"a": {"b"}, "b": {"c"}, "c": {"a"}}

@pytest.fixture(autouse=True)
def git_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """GIT_TIMEOUT is the edit hook's budget, not what these tests check. Fast runs at load 17 and more took
    one `git ls-files` on these small repos to 3.8 s while the skills suite ran 250 s; the runs that failed
    here ran it for up to 560 s and so went past 5 s. 60 s still stops a git that hangs."""
    monkeypatch.setattr(coupling, "GIT_TIMEOUT", 60.0)

PACKAGED = {
    "app/run.py": "from pkg import server\n",
    "app/pkg/__init__.py": "",
    "app/pkg/server.py": "from pkg import store\n",
    "app/pkg/store.py": "ROWS = []\n",
    "app/pkg/x.py": "import y\n",
    "app/pkg/y.py": "from . import z\n",
    "app/pkg/z.py": "from pkg.x import start\n",
    "lib/util.py": "LIMIT = 3\n",
}

TWICE = [*PACKAGED, "other/pkg/store.py"]

NESTED = {
    "app/pkg/__init__.py": "",
    "app/pkg/act.py": "from pkg import board\n",
    "app/pkg/board/__init__.py": "from pkg.board import state\n",
    "app/pkg/board/state.py": "RUN_KEYS = ()\n",
}

SHADOWED = {
    "app/pkg/__init__.py": "",
    "app/pkg/act/__init__.py": "from pkg.act import lifecycle\n",
    "app/pkg/act/lifecycle.py": "from pkg.act import press\n",
    "app/pkg/act/press.py": "TIMEOUT = 5\n",
    "tests/app/act/press_test.py": "from pkg.act import press\n",
}

def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(root), *args], check=True)

def committed(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    # No template: the machine's guard hooks have no place in a throwaway repo.
    subprocess.run(["git", "init", "-q", "--template=", "-b", "main", str(root)], check=True)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root

@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The root reads app and lib, app reads lib twice and docs through its test, and lib reads app once."""
    return committed(tmp_path_factory.mktemp("coupling") / "repo", {
        "bootstrap.sh": '. "$REPO/lib/common.sh"\npython3 "$REPO/app/main.py"\n',
        "app/main.py": 'import helper\nCONFIG = "lib/settings.json"\n',
        "app/tests/test_main.py": 'FIXTURE = "docs/guide.md"\n',
        "lib/helper.py": '"""Shared."""\n',
        "lib/common.sh": "# sourced by bootstrap.sh\n",
        "lib/settings.json": '{"hook": "app/main.py"}\n',
        "docs/guide.md": "Run app/main.py.\n",
    })

LAYERED = {
    "top.sh": '. "$REPO/app/run.sh"\n',
    "app/run.sh": '. "$REPO/lib/common.sh"\n',
    "app/extra.sh": "echo extra\n",
    "lib/common.sh": "echo shared\n",
    "lib/private.sh": "echo private\n",
    "leaf/data.json": "{}\n",
    "one/a.sh": '. "$REPO/two/b.sh"\n',
    "two/b.sh": '. "$REPO/three/c.sh"\n',
    "three/c.sh": '. "$REPO/one/a.sh"\n',
}

@pytest.fixture
def layered(tmp_path: Path) -> Path:
    return committed(tmp_path / "repo", LAYERED)

def staged(root: Path, edits: dict[str, str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> tuple[int, list[str]]:
    """Exit status and output lines of `coupling.py --staged` once `edits` are written and added."""
    for name, text in edits.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    git(root, "add", "-A")
    monkeypatch.chdir(root)
    return coupling.main(["--staged"]), capsys.readouterr().out.splitlines()

@pytest.fixture
def packaged(tmp_path: Path) -> Path:
    return committed(tmp_path / "repo", PACKAGED)

LOOP = ("app/pkg/store.py", 3, "loop", "this file now reads app/pkg/server.py, which already reaches it (app/pkg/server.py -> "
        "app/pkg/store.py); move what both need below them, or say why on this line: link-ok: <reason>")

BACK = '"""Rows the server keeps."""\nROWS = []\nfrom pkg import server\n'

def against(root: Path, edits: dict[str, str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> tuple[int, list[str]]:
    for name, text in edits.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    monkeypatch.chdir(root)
    # The budget path is passed in (here a missing one, so no ceilings, as before); coupling names none.
    return coupling.main(["--against", "main", "--budget", str(root / "budget.toml")]), capsys.readouterr().out.splitlines()
