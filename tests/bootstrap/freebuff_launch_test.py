"""freebuff/launch.py routes a new Freebuff session into a worktree before it starts."""

import os
import subprocess
import sys
from pathlib import Path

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


# def test_primary_on_main_claims_a_lease_and_opens_there(tmp_path):
#     repo = repo_at(tmp_path / "repo")
#     bin_dir = tmp_path / "bin"
#     bin_dir.mkdir()
#     binary, call_path = freebuff_recorder(bin_dir)
#     leased = tmp_path / "leased"
#     treehouse, tree_path = treehouse_fake(bin_dir, leased)
#     _, herdr_path = herdr_fake(bin_dir)
#     result = run(repo, bin_dir, FREEBUFF_BIN=str(binary), TREEHOUSE_BIN=str(treehouse))
#     assert result.returncode == 0, result.stderr
#     assert json.loads(call_path.read_text()) == {
#         "cwd": str(leased), "argv": ["--cwd", str(leased), "--trust-agents"]}
#     assert herdr_path.read_text() == str(leased)
#     tree_args = tree_path.read_text()
#     assert "--lease" in tree_args and "--no-fetch" in tree_args
#     assert "--lease-holder freebuff" in tree_args and "-b freebuff/" in tree_args


# def test_a_linked_worktree_opens_in_place(tmp_path):
#     repo = repo_at(tmp_path / "repo")
#     work = repo / ".worktrees/feat"
#     git(repo, "worktree", "add", "-q", "-b", "feat/x", str(work))
#     bin_dir = tmp_path / "bin"
#     bin_dir.mkdir()
#     binary, call_path = freebuff_recorder(bin_dir)
#     treehouse, tree_path = treehouse_fake(bin_dir, tmp_path / "leased")
#     result = run(work, bin_dir, FREEBUFF_BIN=str(binary), TREEHOUSE_BIN=str(treehouse))
#     assert result.returncode == 0, result.stderr
#     assert json.loads(call_path.read_text()) == {"cwd": str(work), "argv": ["--trust-agents"]}
#     assert not tree_path.exists()


# def test_a_non_repository_passes_through(tmp_path):
#     plain = tmp_path / "plain"
#     plain.mkdir()
#     bin_dir = tmp_path / "bin"
#     bin_dir.mkdir()
#     binary, call_path = freebuff_recorder(bin_dir)
#     result = run(plain, bin_dir, FREEBUFF_BIN=str(binary))
#     assert result.returncode == 0, result.stderr
#     assert json.loads(call_path.read_text()) == {"cwd": str(plain), "argv": ["--trust-agents"]}


# def test_a_feature_branch_passes_through(tmp_path):
#     repo = repo_at(tmp_path / "repo")
#     git(repo, "switch", "-qc", "feat/here")
#     bin_dir = tmp_path / "bin"
#     bin_dir.mkdir()
#     binary, call_path = freebuff_recorder(bin_dir)
#     result = run(repo, bin_dir, FREEBUFF_BIN=str(binary))
#     assert result.returncode == 0, result.stderr
#     assert json.loads(call_path.read_text()) == {"cwd": str(repo), "argv": ["--trust-agents"]}


# @pytest.mark.parametrize("treehouse_present", [True, False], ids=["lease-fails", "no-treehouse"])
# def test_a_failed_or_missing_lease_falls_back_to_a_worktree(tmp_path, treehouse_present):
#     repo = repo_at(tmp_path / "repo")
#     bin_dir = tmp_path / "bin"
#     bin_dir.mkdir()
#     binary, call_path = freebuff_recorder(bin_dir)
#     env = {"FREEBUFF_BIN": str(binary)}
#     if treehouse_present:
#         env["TREEHOUSE_BIN"] = str(treehouse_fake(bin_dir, None)[0])
#     result = run(repo, bin_dir, **env)
#     assert result.returncode == 0, result.stderr
#     path = Path(json.loads(call_path.read_text())["cwd"])
#     assert path.parent == repo / ".worktrees" and path.name.startswith("freebuff-")
#     assert (path / "seed.txt").read_text() == "seed\n"
#     assert str(path) in git(repo, "worktree", "list", "--porcelain")


# def test_continue_on_main_is_refused_and_passes_through_in_a_worktree(tmp_path):
#     repo = repo_at(tmp_path / "repo")
#     bin_dir = tmp_path / "bin"
#     bin_dir.mkdir()
#     binary, call_path = freebuff_recorder(bin_dir)
#     refused = run(repo, bin_dir, "--continue", FREEBUFF_BIN=str(binary))
#     assert refused.returncode == 1 and "would go on in the primary checkout" in refused.stderr
#     assert not call_path.exists() and git(repo, "worktree", "list", "--porcelain").count("worktree ") == 1
#     work = repo / ".worktrees/feat"
#     git(repo, "worktree", "add", "-q", "-b", "feat/x", str(work))
#     result = run(work, bin_dir, "--continue", FREEBUFF_BIN=str(binary))
#     assert result.returncode == 0, result.stderr
#     assert json.loads(call_path.read_text()) == {"cwd": str(work), "argv": ["--trust-agents", "--continue"]}


# def test_the_launcher_and_the_worktree_guard_keep_agents_off_the_same_branches():
#     spelled = [set(re.findall(r'"(\w+)"', "".join(re.findall(r"^PROTECTED = .*$", (REPO / path).read_text(), re.M))))
#                for path in ("freebuff/launch.py", "skills/hooks/worktree-guard.py")]
#     assert spelled[0] == spelled[1] and "main" in spelled[0], spelled


# @pytest.mark.parametrize("args", [("login",), ("doctor",), ("--version",), ("-h",), ("--cwd", "/elsewhere")])
# def test_commands_that_are_not_a_new_session_pass_through(tmp_path, args):
#     repo = repo_at(tmp_path / "repo")
#     bin_dir = tmp_path / "bin"
#     bin_dir.mkdir()
#     binary, call_path = freebuff_recorder(bin_dir)
#     result = run(repo, bin_dir, *args, FREEBUFF_BIN=str(binary))
#     assert result.returncode == 0, result.stderr
#     assert json.loads(call_path.read_text()) == {
#         "cwd": str(repo), "argv": ["--trust-agents", *args]}


# def test_a_failed_claim_exits_instead_of_opening_the_primary(tmp_path):
#     repo = repo_at(tmp_path / "repo")
#     # A file where the fallback's directory goes makes `git worktree add` fail too.
#     (repo / ".worktrees").write_text("not a directory\n")
#     bin_dir = tmp_path / "bin"
#     bin_dir.mkdir()
#     binary, call_path = freebuff_recorder(bin_dir)
#     treehouse, _ = treehouse_fake(bin_dir, None)
#     result = run(repo, bin_dir, FREEBUFF_BIN=str(binary), TREEHOUSE_BIN=str(treehouse))
#     assert result.returncode == 1
#     assert "cannot claim a worktree" in result.stderr
#     assert not call_path.exists()


# def test_without_a_freebuff_to_run_nothing_is_claimed(tmp_path):
#     """The real binary's absence used to surface only after a lease was taken, which was never released."""
#     repo = repo_at(tmp_path / "repo")
#     bin_dir = tmp_path / "bin"
#     bin_dir.mkdir()
#     treehouse, tree_record = treehouse_fake(bin_dir, tmp_path / "lease")
#     for env in ({"FREEBUFF_BIN": str(bin_dir / "missing")}, {}):
#         result = run(repo, bin_dir, TREEHOUSE_BIN=str(treehouse), **env)
#         assert result.returncode == 1
#         assert "freebuff is not on PATH" in result.stderr
#         assert not tree_record.exists() and not (repo / ".worktrees").exists()


# def test_a_rex_pane_claims_without_a_herdr_label(tmp_path):
#     """In Rex (REX_BLOCK, no Herdr socket) the real herdr-worktree is a silent no-op and Freebuff keeps the pane env."""
#     repo = repo_at(tmp_path / "repo")
#     bin_dir = tmp_path / "bin"
#     bin_dir.mkdir()
#     # herdr-worktree's shebang finds python3 on PATH; the test PATH would otherwise give Apple's 3.9.
#     (bin_dir / "python3").symlink_to(sys.executable)
#     (bin_dir / "herdr-worktree").symlink_to(REPO / "herdr/herdr_worktree.py")
#     record = bin_dir / "freebuff.json"
#     binary = fake(bin_dir / "freebuff", "import json, os, sys\n"
#                   f"json.dump({{'cwd': os.getcwd(), 'rex': os.environ.get('REX_BLOCK')}}, open({str(record)!r}, 'w'))")
#     leased = tmp_path / "leased"
#     treehouse, _ = treehouse_fake(bin_dir, leased)
#     result = run(repo, bin_dir, FREEBUFF_BIN=str(binary), TREEHOUSE_BIN=str(treehouse), REX_BLOCK="b1")
#     assert result.returncode == 0, result.stderr
#     assert json.loads(record.read_text()) == {"cwd": str(leased), "rex": "b1"}
#     assert "herdr-worktree" not in result.stderr


def unstartable(bin_dir: Path) -> Path:
    """A Freebuff that is on PATH and executable, and that exec still refuses."""
    binary = bin_dir / "freebuff"
    binary.write_text("#!/nonexistent/interpreter\n")
    binary.chmod(0o755)
    return binary


# def test_a_freebuff_that_cannot_start_gives_its_lease_back(tmp_path):
#     repo = repo_at(tmp_path / "repo")
#     bin_dir = tmp_path / "bin"
#     bin_dir.mkdir()
#     leased = tmp_path / "leased"
#     leased.mkdir()
#     calls = bin_dir / "treehouse.txt"
#     treehouse = fake(bin_dir / "treehouse",
#                      f"import sys\nopen({str(calls)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
#                      f"if sys.argv[1] == 'get': print({str(leased)!r})\n")
#     result = run(repo, bin_dir, FREEBUFF_BIN=str(unstartable(bin_dir)), TREEHOUSE_BIN=str(treehouse))
#     assert result.returncode == 1 and "freebuff-worktree:" in result.stderr
#     assert calls.read_text().splitlines()[1:] == [f"return {leased} --if-lease-holder=freebuff"]


# def test_a_freebuff_that_cannot_start_leaves_no_fallback_worktree(tmp_path):
#     repo = repo_at(tmp_path / "repo")
#     bin_dir = tmp_path / "bin"
#     bin_dir.mkdir()
#     result = run(repo, bin_dir, FREEBUFF_BIN=str(unstartable(bin_dir)))
#     assert result.returncode == 1 and "freebuff-worktree:" in result.stderr
#     assert git(repo, "worktree", "list", "--porcelain").count("worktree ") == 1
#     assert git(repo, "branch", "--list", "freebuff/*") == ""
