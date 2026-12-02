"""The shared managed merge: one candidate, checked under a host lock, submitted only while it holds."""

import os
import shlex
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "shared" / "scripts"))
import impact  # noqa: E402
import managed_merge as managed  # noqa: E402

CONFIG = """\
[[unit]]
files = ["tests/*_test.py"]
run = "true"
"""


def git_in(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=t@example.invalid",
                           *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    """main with a unit, then a feature branch that changes one file it reads."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    root = tmp_path / "repo"
    root.mkdir()
    git_in(root, "init", "-q", "-b", "main")
    (root / "tests").mkdir()
    (root / "src").mkdir()
    (root / "tests" / "app_test.py").write_text("def test_ok():\n    assert True\n")
    (root / "src" / "app.py").write_text("VALUE = 1\n")
    (root / "test-impact.toml").write_text(CONFIG)
    git_in(root, "add", "-A")
    git_in(root, "commit", "-q", "-m", "base")
    base = git_in(root, "rev-parse", "HEAD")
    git_in(root, "checkout", "-q", "-b", "feature")
    (root / "src" / "app.py").write_text("VALUE = 2\n")
    git_in(root, "commit", "-q", "-am", "feature")
    head = git_in(root, "rev-parse", "HEAD")
    return {"root": root, "base": base, "head": head, "branch": "main"}


def pass_record(root: Path, read: str) -> None:
    """A passing run of the one unit, as if it had read `read` and nothing else."""
    config = tomllib.loads((root / "test-impact.toml").read_text())
    store = impact.Store(root, config)
    now = impact.state(impact.blobs(root))
    store.add("tests/app_test.py", "true", {read: now[read]}, 0.1, now)


def wired(repo: dict, monkeypatch: pytest.MonkeyPatch, refs, submitted: list) -> None:
    """Point the engine at local refs and a fake gh merge call; `refs` is a live [base, head] list."""
    monkeypatch.setattr(managed, "slug", lambda project, repo=None: "owner/name")
    monkeypatch.setattr(managed, "base_of", lambda project, pr, base=None: "main")
    monkeypatch.setattr(managed, "fetch", lambda project, base, pr: tuple(refs))

    def fake_submit(project, pr, base, head):
        submitted.append((pr, base, head))
        return managed.Result(True, f"Merged pull request #{pr}")

    monkeypatch.setattr(managed, "submit", fake_submit)
    monkeypatch.setattr(managed, "pull_state", lambda project, pr: "OPEN")


def advance_base(repo: dict, path: str = "README.md") -> str:
    (repo["root"] / path).write_text("base moved\n")
    git_in(repo["root"], "add", "-A")
    git_in(repo["root"], "commit", "-q", "-m", "advance")
    return git_in(repo["root"], "rev-parse", "HEAD")


def test_gh_runs_in_the_checkout_and_never_passes_the_git_only_flag(repo, monkeypatch, tmp_path):
    """gh has no `-C`: every read and the merge itself run in the checkout instead."""
    seen = tmp_path / "gh.log"
    fake = tmp_path / "bin" / "gh"
    fake.parent.mkdir()
    fake.write_text(
        "#!/bin/sh\n"
        'case " $* " in *" -C "*) echo "unknown shorthand flag: C in -C" >&2; exit 1;; esac\n'
        f'echo "$PWD|$*" >> {shlex.quote(str(seen))}\n'
        'case "$1 $2" in\n'
        '  "repo view") echo owner/name;;\n'
        '  "pr view") case " $* " in *" baseRefName "*) echo main;; *) echo OPEN;; esac;;\n'
        '  "pr merge") echo "Merged pull request #7";;\n'
        "esac\n"
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")

    assert managed.slug(repo["root"]) == "owner/name"
    assert managed.base_of(repo["root"], "7") == "main"
    assert managed.pull_state(repo["root"], "7") == "OPEN"
    outcome = managed.submit(repo["root"], "7", "main", repo["head"])
    assert outcome.merged, outcome.said

    calls = [line.split("|", 1) for line in seen.read_text().splitlines()]
    assert [Path(where).resolve() for where, _ in calls] == [repo["root"].resolve()] * 4
    assert calls[-1][1] == f"pr merge 7 --merge --match-head-commit {repo['head']}"














