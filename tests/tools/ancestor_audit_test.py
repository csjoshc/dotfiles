"""The merged-ancestor audit (lib/tools/ancestor_audit.py): a PR marked merged whose merge
commit never reached the default branch is the stacked-branch illusion the ledgers must not
restate, so the audit lists it. Real git, a fake gh on PATH answering `pr list`."""
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

# The audit is driven by subprocess in fixture repos below (its CLI is the contract
# under test), so its script is located stepwise here rather than spelled as one
# anchored path: tests already read the lib/tools directory, and no single file
# under lib joins tests' interface through this test.
TOOLS = Path(__file__).resolve().parents[2] / "lib" / "tools"
SCRIPT = TOOLS / "ancestor_audit.py"


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), "-c", "commit.gpgsign=false", "-c", "user.name=Test",
         "-c", "user.email=test@example.invalid", *args],
        check=True, capture_output=True, text=True).stdout.strip()


def commit(root: Path, name: str, text: str) -> str:
    (root / name).write_text(text)
    git(root, "add", "-A")
    git(root, "commit", "-qm", name)
    return git(root, "rev-parse", "HEAD")


def stack_repo(tmp_path: Path) -> tuple[Path, str, str]:
    """A fixture stack: PR 1 merged into main, PR 2 merged into the `stack` branch.
    Returns (root, merge commit on main, merge commit off main)."""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "--template=", "-b", "main")
    commit(root, "base.txt", "base\n")

    # The stacked side branch: merged into `stack`, never into main.
    git(root, "checkout", "-qb", "side")
    side = commit(root, "side.txt", "side\n")
    git(root, "checkout", "-qb", "stack", "main")
    commit(root, "stack.txt", "stack\n")
    git(root, "merge", "--no-ff", "-m", "merge side into stack", side)
    off_main = git(root, "rev-parse", "HEAD")

    # PR 1: a feature branch merged into main, then main moves on.
    git(root, "checkout", "-qb", "feature", "main")
    feature = commit(root, "feature.txt", "feature\n")
    git(root, "checkout", "-q", "main")
    git(root, "merge", "--no-ff", "-m", "merge feature into main", feature)
    on_main = git(root, "rev-parse", "HEAD")
    commit(root, "after.txt", "after\n")
    git(root, "update-ref", "refs/remotes/origin/main", "main")
    return root, on_main, off_main


def fake_gh(tmp_path: Path, monkeypatch, pulls: list[dict]) -> Path:
    """A gh that answers `pr list` with `pulls` and records every call."""
    log = tmp_path / "gh.log"
    payload = tmp_path / "pulls.json"
    payload.write_text(json.dumps(pulls))
    binaries = tmp_path / "bin"
    binaries.mkdir(exist_ok=True)
    fake = binaries / "gh"
    fake.write_text(
        "#!/bin/sh\n"
        f'echo "$*" >> {shlex.quote(str(log))}\n'
        'case "$1 $2" in\n'
        f'  "pr list") cat {shlex.quote(str(payload))} ;;\n'
        '  *) echo "unexpected gh: $*" >&2; exit 1 ;;\n'
        "esac\n"
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{binaries}{os.pathsep}{os.environ['PATH']}")
    return log


def audit(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-B", str(SCRIPT)], cwd=root,
                          capture_output=True, text=True, timeout=60)


def pull(number: int, oid: str | None, base: str = "main") -> dict:
    return {"number": number, "title": f"pull {number}", "baseRefName": base,
            "mergeCommit": {"oid": oid} if oid else None}


def test_audit_flags_merged_pr_not_on_default_branch(tmp_path, monkeypatch):
    root, on_main, off_main = stack_repo(tmp_path)
    calls = fake_gh(tmp_path, monkeypatch, [pull(1, on_main), pull(2, off_main, base="stack")])

    result = audit(root)

    assert result.returncode == 1, result.stdout + result.stderr
    assert "PR #2" in result.stdout and "stack" in result.stdout, result.stdout
    assert "PR #1" not in result.stdout, result.stdout
    assert "pr list" in calls.read_text() and "--state merged" in calls.read_text(), calls.read_text()


def test_audit_clean_when_merge_commits_are_ancestors(tmp_path, monkeypatch):
    root, on_main, _ = stack_repo(tmp_path)
    # The default branch tip itself is its own ancestor-or-equal, so it stays clean too.
    fake_gh(tmp_path, monkeypatch, [pull(1, on_main), pull(3, git(root, "rev-parse", "origin/main"))])

    result = audit(root)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "clean" in result.stdout, result.stdout
    assert "PR #" not in result.stdout, result.stdout
