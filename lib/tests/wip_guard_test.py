"""wip_guard.py: a wip/ handoff ref skips the wrapped pre-push hook; every other ref runs it."""  # link-ok: base package owns the repository tooling

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib" / "tools"))
import push_gate  # noqa: E402  # link-ok: base package owns the repository tooling
import wip_guard  # noqa: E402  # link-ok: base package owns the repository tooling


class Completed:
    def __init__(self, returncode):
        self.returncode = returncode


@pytest.mark.pure
def test_a_wip_ref_skips_the_wrapped_command(monkeypatch, capsys):
    def never(argv):
        raise AssertionError(f"wip push ran the gated command: {argv}")

    monkeypatch.setattr(wip_guard.subprocess, "run", never)
    env = {"PRE_COMMIT_REMOTE_BRANCH": "refs/heads/wip/handoff"}
    assert wip_guard.main(["--", "python", "-B", "tool.py"], env) == 0
    assert "wip handoff" in capsys.readouterr().err


@pytest.mark.pure
def test_another_ref_runs_the_command_and_propagates_its_exit(monkeypatch):
    ran = []

    def fake(argv):
        ran.append(argv)
        return Completed(7)

    monkeypatch.setattr(wip_guard.subprocess, "run", fake)
    env = {"PRE_COMMIT_REMOTE_BRANCH": "refs/heads/feature"}
    assert wip_guard.main(["--", "python", "-B", "tool.py", "--check"], env) == 7
    assert ran == [[sys.executable, "-B", "tool.py", "--check"]]


@pytest.mark.pure
def test_no_ref_runs_the_command(monkeypatch):
    ran = []

    def fake(argv):
        ran.append(argv)
        return Completed(0)

    monkeypatch.setattr(wip_guard.subprocess, "run", fake)
    assert wip_guard.main(["--", "python3", "-B", "tool.py"], {}) == 0
    assert ran == [[sys.executable, "-B", "tool.py"]]


@pytest.mark.pure
def test_a_missing_separator_refuses_without_running(monkeypatch, capsys):
    def never(argv):
        raise AssertionError(f"ran {argv} without the -- separator")

    monkeypatch.setattr(wip_guard.subprocess, "run", never)
    assert wip_guard.main(["python", "-B", "tool.py"], {}) == 2
    assert wip_guard.main(["--"], {}) == 2
    assert "wip-guard" in capsys.readouterr().err


@pytest.mark.slow
def test_the_guard_script_runs_as_a_process(tmp_path):
    """The script form pre-commit entries invoke: wip exits 0 without running the command."""
    script = tmp_path / "fail.py"
    script.write_text("raise SystemExit(9)\n")
    env = {"PRE_COMMIT_REMOTE_BRANCH": "refs/heads/feature", "PATH": "/usr/bin:/bin"}
    done = subprocess.run([sys.executable, "-B", str(ROOT / "lib/tools/wip_guard.py"), "--",
                           sys.executable, str(script)], env=env, capture_output=True, text=True)
    assert done.returncode == 9
    env["PRE_COMMIT_REMOTE_BRANCH"] = "refs/heads/wip/handoff"
    done = subprocess.run([sys.executable, "-B", str(ROOT / "lib/tools/wip_guard.py"), "--",
                           sys.executable, str(script)], env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def git_in(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                           *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.mark.slow
def test_the_push_gate_exempts_a_wip_ref_and_gates_the_rest(tmp_path, monkeypatch, capsys):
    """A wip/ ref publishes work for another machine to resume, before its evidence is green.

    The exemption lives in main(), so check() (shared with the managed merge) still judges the
    same content in full, and a mixed push still gates its non-wip refs.
    """
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", "--template=", str(root)], check=True)
    (root / "tests").mkdir()
    (root / "tests/test-impact.toml").write_text(  # link-ok: tmp-repo fixture mirroring the subject config location
        '[extra_gates]\nsource = "av/web/src/"\nsmoke = ["true"]\n'
        '[[unit]]\nname = "content"\nrun = "grep -q content file.txt"\n')
    (root / "file.txt").write_text("content\n")
    git_in(root, "add", "-A")
    git_in(root, "commit", "-q", "-m", "base")
    git_in(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    sha = git_in(root, "rev-parse", "HEAD")
    fetched = lambda root: True  # noqa: E731
    no_refresh = lambda root, tree: (False, "")  # noqa: E731
    wip = f"refs/heads/wip/handoff {sha} refs/heads/wip/handoff {'0' * 40}\n"
    assert push_gate.main({}, wip, root, fetched, refresh_tree=no_refresh) == 0
    assert "wip handoff" in capsys.readouterr().err
    env = {"PRE_COMMIT_REMOTE_BRANCH": "refs/heads/wip/handoff", "PRE_COMMIT_TO_REF": sha,
           "PRE_COMMIT_LOCAL_BRANCH": "refs/heads/wip/handoff"}
    assert push_gate.main(env, "", root, fetched, refresh_tree=no_refresh) == 0
    assert "wip handoff" in capsys.readouterr().err
    mixed = wip + f"refs/heads/feature {sha} refs/heads/feature {'0' * 40}\n"
    assert push_gate.main({}, mixed, root, fetched, refresh_tree=no_refresh) == 1
    assert "no passing run on this commit's content" in capsys.readouterr().err
