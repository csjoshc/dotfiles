"""freebuff/launch.py routes a new Freebuff session into a worktree before it starts."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
LAUNCH = REPO / "freebuff/launch.py"


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
         "-c", "commit.gpgsign=false", *args],
        capture_output=True, text=True, timeout=30, check=True,
    ).stdout.strip()


def repo_at(path: Path) -> Path:
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    (path / "seed.txt").write_text("seed\n")
    git(path, "add", "seed.txt")
    git(path, "commit", "-qm", "seed")
    return path


def fake(path: Path, body: str) -> Path:
    path.write_text(f"#!{sys.executable}\n{body}\n")
    path.chmod(0o755)
    return path


def freebuff_recorder(bin_dir: Path) -> tuple[Path, Path]:
    record = bin_dir / "freebuff.json"
    binary = fake(
        bin_dir / "freebuff",
        "import json, os, sys\n"
        f"json.dump({{'cwd': os.getcwd(), 'argv': sys.argv[1:]}}, open({str(record)!r}, 'w'))",
    )
    return binary, record


def treehouse_fake(bin_dir: Path, leased: Path | None) -> tuple[Path, Path]:
    record = bin_dir / "treehouse.txt"
    body = f"import sys\nopen({str(record)!r}, 'w').write(' '.join(sys.argv[1:]))\n"
    if leased is None:
        body += "raise SystemExit(1)\n"
    else:
        leased.mkdir(parents=True, exist_ok=True)
        body += f"print({str(leased)!r})\n"
    return fake(bin_dir / "treehouse", body), record


def herdr_fake(bin_dir: Path) -> tuple[Path, Path]:
    record = bin_dir / "herdr.txt"
    binary = fake(bin_dir / "herdr-worktree", f"import sys\nopen({str(record)!r}, 'w').write(sys.argv[1])")
    return binary, record


def run(cwd: Path, bin_dir: Path, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(LAUNCH), *args],
        cwd=cwd,
        env={**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin", **env},
        capture_output=True, text=True, timeout=60,
    )


def test_launcher_is_executable():
    assert os.access(LAUNCH, os.X_OK)


def test_primary_on_main_claims_a_lease_and_opens_there(tmp_path):
    repo = repo_at(tmp_path / "repo")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    binary, call_path = freebuff_recorder(bin_dir)
    leased = tmp_path / "leased"
    treehouse, tree_path = treehouse_fake(bin_dir, leased)
    _, herdr_path = herdr_fake(bin_dir)
    result = run(repo, bin_dir, FREEBUFF_BIN=str(binary), TREEHOUSE_BIN=str(treehouse))
    assert result.returncode == 0, result.stderr
    assert json.loads(call_path.read_text()) == {
        "cwd": str(leased), "argv": ["--cwd", str(leased), "--trust-agents"]}
    assert herdr_path.read_text() == str(leased)
    tree_args = tree_path.read_text()
    assert "--lease" in tree_args and "--no-fetch" in tree_args
    assert "--lease-holder freebuff" in tree_args and "-b freebuff/" in tree_args


def test_a_linked_worktree_opens_in_place(tmp_path):
    repo = repo_at(tmp_path / "repo")
    work = repo / ".worktrees/feat"
    git(repo, "worktree", "add", "-q", "-b", "feat/x", str(work))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    binary, call_path = freebuff_recorder(bin_dir)
    treehouse, tree_path = treehouse_fake(bin_dir, tmp_path / "leased")
    result = run(work, bin_dir, FREEBUFF_BIN=str(binary), TREEHOUSE_BIN=str(treehouse))
    assert result.returncode == 0, result.stderr
    assert json.loads(call_path.read_text()) == {"cwd": str(work), "argv": ["--trust-agents"]}
    assert not tree_path.exists()


def test_a_non_repository_passes_through(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    binary, call_path = freebuff_recorder(bin_dir)
    result = run(plain, bin_dir, FREEBUFF_BIN=str(binary))
    assert result.returncode == 0, result.stderr
    assert json.loads(call_path.read_text()) == {"cwd": str(plain), "argv": ["--trust-agents"]}


def test_a_feature_branch_passes_through(tmp_path):
    repo = repo_at(tmp_path / "repo")
    git(repo, "switch", "-qc", "feat/here")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    binary, call_path = freebuff_recorder(bin_dir)
    result = run(repo, bin_dir, FREEBUFF_BIN=str(binary))
    assert result.returncode == 0, result.stderr
    assert json.loads(call_path.read_text()) == {"cwd": str(repo), "argv": ["--trust-agents"]}


def test_a_failed_lease_falls_back_to_a_worktree(tmp_path):
    repo = repo_at(tmp_path / "repo")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    binary, call_path = freebuff_recorder(bin_dir)
    treehouse, _ = treehouse_fake(bin_dir, None)
    result = run(repo, bin_dir, FREEBUFF_BIN=str(binary), TREEHOUSE_BIN=str(treehouse))
    assert result.returncode == 0, result.stderr
    path = Path(json.loads(call_path.read_text())["cwd"])
    assert path.parent == repo / ".worktrees" and path.name.startswith("freebuff-")
    assert (path / "seed.txt").read_text() == "seed\n"
    assert str(path) in git(repo, "worktree", "list", "--porcelain")


def test_continue_passes_through_even_on_main(tmp_path):
    repo = repo_at(tmp_path / "repo")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    binary, call_path = freebuff_recorder(bin_dir)
    result = run(repo, bin_dir, "--continue", FREEBUFF_BIN=str(binary))
    assert result.returncode == 0, result.stderr
    assert json.loads(call_path.read_text()) == {
        "cwd": str(repo), "argv": ["--trust-agents", "--continue"]}


@pytest.mark.parametrize("args", [("login",), ("doctor",), ("--cwd", "/elsewhere")])
def test_commands_that_are_not_a_new_session_pass_through(tmp_path, args):
    repo = repo_at(tmp_path / "repo")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    binary, call_path = freebuff_recorder(bin_dir)
    result = run(repo, bin_dir, *args, FREEBUFF_BIN=str(binary))
    assert result.returncode == 0, result.stderr
    assert json.loads(call_path.read_text()) == {
        "cwd": str(repo), "argv": ["--trust-agents", *args]}
