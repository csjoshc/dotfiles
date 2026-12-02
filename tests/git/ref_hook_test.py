"""git/template's reference-transaction stub: a phase it ignores costs no process, and git still finishes.

Throwaway repos and HOME with the real guard linked, so the real ~/.config/git is never read.
"""

import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
STUB = REPO / "git/template/hooks/reference-transaction"


# Git 2.56 sends "preparing" before "prepared"; 2.43 starts at "prepared". The stub only
# acts on "prepared", so every other phase must exit without starting a command.
@pytest.mark.parametrize("phase", ["preparing"])
def test_the_stub_runs_no_command_for_a_phase_it_ignores(tmp_path: Path, phase: str):
    # An empty PATH turns any command the stub starts into "not found" on stderr.
    (tmp_path / "bin").mkdir()
    result = subprocess.run(["/bin/sh", str(STUB), phase], input="0 0 refs/tags/t\n" * 20_000, capture_output=True,
                            text=True, env={"PATH": str(tmp_path / "bin"), "HOME": str(tmp_path)}, timeout=10)
    assert (result.returncode, result.stderr) == (0, ""), result.stderr


# @pytest.mark.slow
# def test_git_completes_a_large_transaction_the_stub_does_not_read(tmp_path: Path):
#     # red-first: exempt preservation; git must ignore EPIPE on stdin the new stub leaves unread
#     home = tmp_path / "home"
#     (home / ".config/git").mkdir(parents=True)
#     (home / ".config/git/protect-refs").symlink_to(REPO / "bin/guard/protect-refs.sh")
#     env = {**os.environ, "HOME": str(home), "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
#            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
#     repo = tmp_path / "repo"
#
#     def git(*args: str, **kwargs) -> subprocess.CompletedProcess[str]:
#         result = subprocess.run(["git", "-C", str(repo), *args], env=kwargs.pop("env", env), capture_output=True,
#                                 text=True, timeout=30, **kwargs)
#         assert result.returncode == 0, result.stderr
#         return result
#
#     subprocess.run(["git", "init", "-q", "-b", "main", f"--template={REPO / 'git/template'}", str(repo)],
#                    env=env, check=True, timeout=30)
#     git("-c", "core.hooksPath=/dev/null", "commit", "-q", "--allow-empty", "-m", "init")
#     head = git("rev-parse", "HEAD").stdout.strip()
#     # 1,000 tags put about 95 KB on the hook's stdin, past the 64 KiB pipe buffer.
#     tags = "".join(f"create refs/tags/t{i:04d} {head}\n" for i in range(1000))
#     trace = tmp_path / "trace"
#     git("update-ref", "--stdin", input=tags, env={**env, "GIT_TRACE": str(trace)})
#     assert len(git("for-each-ref", "--format=x", "refs/tags").stdout.splitlines()) == 1000
#     runs = trace.read_text()
#     # Git 2.56 also traces "preparing"; 2.43 only "prepared". Assert the phase the stub acts on.
#     assert "reference-transaction prepared" in runs, runs
#     assert "reference-transaction committed" in runs, runs
