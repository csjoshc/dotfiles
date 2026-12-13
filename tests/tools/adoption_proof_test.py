"""Adoption proof: coupling advice on a foreign repo, vendored single-file, clean env.

Builds a minimal repo in a scratch dir (Python module, JS source, a subprocess
test, one intentional app/shared cycle, one broad import, one ownerless root
state module, one unsupported Rust file), vendors `lib/tools/coupling.py`
alone into it, and runs the advisory with a scratch HOME, no hooks, no
Dotfiles checkout on PATH/PYTHONPATH and no network or Docker. Asserts the
cycle finding with file/line evidence, partial coverage naming the
unsupported file, a byte-identical clean tree after advice, and that
narrowing the broad import removes the legacy/tax file edges under the same
reports. Every fenced command in skills/controls/ADOPTION.md must be one
this test executed.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
COUPLING = ROOT / "lib" / "tools" / "coupling.py"  # link-ok: the proof vendors this one file by bytes
ADOPTION = ROOT / "skills" / "controls" / "ADOPTION.md"  # link-ok: the proof runs every command the doc lists

BROAD_MAIN = (
    "from shared import billing, legacy, store, tax\n"
    "import state\n"
    "\n"
    "\n"
    "def total():\n"
    "    return billing.price() + store.TAX + state.CACHE.get('x', 0)\n"
    "\n"
    "\n"
    "if __name__ == '__main__':\n"
    "    print(total())\n"
)
NARROW_MAIN = BROAD_MAIN.replace(
    "from shared import billing, legacy, store, tax\n", "from shared import billing, store\n"
)

FILES: dict[str, str] = {
    "app/__init__.py": "",
    "app/config.py": 'def load():\n    return {"tax_rate": 3}\n',
    "app/main.py": BROAD_MAIN,
    "shared/__init__.py": "",
    "shared/billing.py": (
        "from app import config\n"
        "import state\n"
        "\n"
        "\n"
        "def price():\n"
        "    return config.load()['tax_rate'] + len(state.CACHE)\n"
    ),
    "shared/store.py": "TAX = 3\n",
    "shared/legacy.py": 'def old():\n    return "legacy"\n',
    "shared/tax.py": "def rate():\n    return 3\n",
    "shared/data.json": '{"title": "shop"}\n',
    "state.py": "CACHE = {}\n",
    "web/widget.js": (
        'const data = require("../shared/data.json");\n'
        "function label() { return data.title; }\n"
        "module.exports = label;\n"
    ),
    "tests/test_smoke.py": (
        "import subprocess\n"
        "import sys\n"
        "\n"
        "from app import main\n"
        "\n"
        "\n"
        "def test_main_runs():\n"
        '    result = subprocess.run([sys.executable, "-B", "-m", main.__name__], capture_output=True,\n'
        "                            text=True, timeout=30, check=False)\n"
        "    assert result.returncode == 0, result.stderr\n"
        "    assert result.stdout.strip() == '6'\n"
        "\n"
        'if __name__ == "__main__":\n'
        "    test_main_runs()\n"
    ),
    "native/engine.rs": 'fn main() { let _ = "app/main.py"; }\n',
}


def snapshot(tree: Path) -> dict[str, str]:
    """Relative path to content hash for every file outside .git."""
    found: dict[str, str] = {}
    for path in sorted(tree.rglob("*")):  # scan-ok: byte-identical proof must walk the whole scratch tree
        if path.is_file() and ".git" not in path.relative_to(tree).parts:
            found[path.relative_to(tree).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


def link_weight(report: str, link: str) -> int | None:
    """The read count in parentheses on the `link` line of a normal report's cuts."""
    for line in report.splitlines():
        match = re.match(rf"\s*\d+\s+{re.escape(link)}\s+\((\d+)\)", line)
        if match:
            return int(match.group(1))
    return None


@pytest.mark.slow
def test_foreign_repo_advice_sculpt_and_doc_commands(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    tree = tmp_path / "repo"
    tree.mkdir()
    # Clean env: scratch HOME, no PYTHONPATH, no Dotfiles path, git config silenced.
    exe_dir = str(Path(sys.executable).resolve().parent)
    env: dict[str, str] = {
        "HOME": str(home),
        "PATH": f"{exe_dir}:/usr/bin:/bin",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    assert "PYTHONPATH" not in env
    assert str(ROOT) not in env["PATH"]
    executed: list[str] = []

    def run(argv: list[str], record: bool = True) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(argv, cwd=tree, env=env, text=True, capture_output=True, timeout=60, check=False)
        assert result.returncode == 0, (argv, result.stdout, result.stderr)
        if record:
            normalized = [str(a).replace(str(COUPLING), "<dotfiles>/lib/tools/coupling.py") for a in argv]
            executed.append(" ".join(normalized))
        return result

    for name, text in FILES.items():
        path = tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    (tree / "tools").mkdir()
    # Vendored route: the single file copied alone, as the work template installs it.
    run(["cp", str(COUPLING), "tools/coupling.py"])
    assert (tree / "tools" / "coupling.py").read_bytes() == COUPLING.read_bytes()
    run(["git", "init", "-q", "--template=", "-b", "main"], record=False)
    hooks = tree / ".git" / "hooks"
    assert not hooks.exists() or not [p for p in hooks.iterdir() if not p.name.endswith(".sample")]
    run(["git", "config", "user.email", "adopt@example.com"], record=False)
    run(["git", "config", "user.name", "Adopt Test"], record=False)
    run(["git", "add", "-A"], record=False)
    run(["git", "commit", "-q", "-m", "foreign fixture"], record=False)
    assert not (tree / ".agent-local").exists()
    clean = run(["git", "status", "--porcelain=v1", "--untracked-files=all"], record=False).stdout
    assert clean == "", clean
    original_hooks = snapshot(hooks)
    before = snapshot(tree)
    smoke = ["python3", "-B", "-m", "tests.test_smoke"]
    run(smoke, record=False)

    outside = subprocess.run(
        ["python3", "-B", str(tree / "tools/coupling.py"), "--advisory", "--json"],
        cwd=home, env={**env, "GIT_CEILING_DIRECTORIES": str(tmp_path)}, text=True,
        capture_output=True, timeout=60, check=False,
    )
    assert outside.returncode == 2 and not outside.stdout
    assert "not inside a git checkout" in outside.stderr
    text_run = run(["python3", "-B", "tools/coupling.py", "--advisory"])
    data_run = run(["python3", "-B", "tools/coupling.py", "--advisory", "--json"])
    report = json.loads(data_run.stdout)
    assert text_run.stdout.startswith("coverage: partial (1 unsupported tracked files)")
    assert "evidence: app/main.py:1 reads shared/billing.py" in text_run.stdout
    assert "evidence: shared/billing.py:1 reads app/config.py" in text_run.stdout
    assert "consequence:" in text_run.stdout and "next step:" in text_run.stdout
    assert "no cycle findings" not in text_run.stdout
    assert report["coverage"]["status"] == "partial"
    assert report["coverage"]["unsupported_files"] == ["native/engine.rs"]
    assert len(report["findings"]) == 1
    finding = report["findings"][0]
    assert finding["kind"] == "cycle"
    assert finding["folders"] == ["app", "shared"]
    assert finding["evidence"] == [
        {"source": "app/main.py", "line": 1, "target": "shared/billing.py"},
        {"source": "shared/billing.py", "line": 1, "target": "app/config.py"},
    ]
    assert "lower-level" in finding["next_step"]
    # Advice is read-only and cold: tree byte-identical, still clean, no cache or records written.
    assert snapshot(tree) == before
    assert snapshot(hooks) == original_hooks
    assert run(["git", "status", "--porcelain=v1", "--untracked-files=all"], record=False).stdout == ""
    assert not (tree / ".git" / "coupling-cache").exists()
    assert not (tree / ".agent-local").exists()
    assert not list(home.rglob("*"))  # scan-ok: a clean HOME must stay empty wherever advice writes

    # The other readers resolve on the foreign tree: JS, the subprocess test, ownerless root state.
    assert run(["python3", "-B", "tools/coupling.py", "web", "shared"]).stdout.splitlines() == [
        "web/widget.js -> shared/data.json"
    ]
    assert run(["python3", "-B", "tools/coupling.py", "tests", "app"]).stdout.splitlines() == [
        "tests/test_smoke.py -> app/main.py"
    ]
    assert run(["python3", "-B", "tools/coupling.py", "app", "."]).stdout.splitlines() == [
        "app/main.py -> state.py"
    ]
    assert run(["python3", "-B", "tools/coupling.py", "shared", "."]).stdout.splitlines() == [
        "shared/billing.py -> state.py"
    ]

    # Sculpt: narrow the broad import to the two names main uses; same reports before and after.
    before_listing = run(["python3", "-B", "tools/coupling.py", "app", "shared"]).stdout.splitlines()
    assert before_listing == [
        "app/main.py -> shared/billing.py",
        "app/main.py -> shared/legacy.py",
        "app/main.py -> shared/store.py",
        "app/main.py -> shared/tax.py",
    ]
    before_report = run(["python3", "-B", "tools/coupling.py"]).stdout
    assert link_weight(before_report, "app -> shared") == 4
    (tree / "app" / "main.py").write_text(NARROW_MAIN)
    run(["git", "add", "app/main.py"], record=False)
    run(["git", "commit", "-q", "-m", "narrow shared import"], record=False)
    after_listing = run(["python3", "-B", "tools/coupling.py", "app", "shared"]).stdout.splitlines()
    assert after_listing == [
        "app/main.py -> shared/billing.py",
        "app/main.py -> shared/store.py",
    ]
    after_report = run(["python3", "-B", "tools/coupling.py"]).stdout
    assert link_weight(after_report, "app -> shared") == 2
    # Bounded: the cycle itself persists, because billing still reads app.config.
    after = json.loads(run(["python3", "-B", "tools/coupling.py", "--advisory", "--json"]).stdout)
    assert [item["folders"] for item in after["findings"]] == [["app", "shared"]]
    run(smoke, record=False)
    assert snapshot(tree) == {**before, "app/main.py": hashlib.sha256(NARROW_MAIN.encode()).hexdigest()}
    run(["git", "revert", "--no-edit", "HEAD"], record=False)
    run(smoke, record=False)
    assert snapshot(tree) == before
    assert snapshot(hooks) == original_hooks

    # Doc wiring: every fenced command in ADOPTION.md is one executed above, and all five are present.
    doc = ADOPTION.read_text()
    fenced = re.findall(r"```(?:bash|sh)?\n(.*?)```", doc, re.S)
    doc_commands = [
        line.strip()
        for block in fenced
        for line in block.splitlines()
        if line.strip().startswith(("cp ", "git ", "python3 "))
    ]
    expected = {
        "cp <dotfiles>/lib/tools/coupling.py tools/coupling.py",
        "python3 -B tools/coupling.py --advisory",
        "python3 -B tools/coupling.py --advisory --json",
        "python3 -B tools/coupling.py app shared",
        "python3 -B tools/coupling.py",
    }
    assert set(doc_commands) == expected, doc_commands
    assert set(doc_commands) <= set(executed), (doc_commands, executed)
