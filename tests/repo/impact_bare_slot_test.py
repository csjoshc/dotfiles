"""A leaked GIT_DIR must not steer impact's git calls or a unit's `git init` (the bare flip).

The probe this pins: `GIT_DIR=<tmp/g> git init <tmp/x>` leaves core.bare=true in tmp/g
and creates no .git in x, so a hook-exported GIT_DIR pointed at the primary gitdir flips
the primary to bare with no explicit bare flag anywhere.
"""

import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib/tools"))  # link-ok: base package owns the repository tooling
import impact  # noqa: E402  # link-ok: base package owns the repository tooling
import push_gate  # noqa: E402  # link-ok: base package owns the repository tooling


@pytest.mark.pure
def test_cleaned_env_drops_git_steering_vars_and_keeps_the_rest():
    kept = {"PATH": "/bin", "HOME": "/home/test", "TEST_IMPACT_ROOT": "/slot",
            "GIT_AUTHOR_NAME": "A U Thor"}
    base = {**{name: "/leaked" for name in impact.GIT_STEERING_VARS}, **kept}
    assert impact.cleaned_env(base) == kept
    # An override cannot smuggle a steering var back in either (config [env] goes through here).
    assert impact.cleaned_env(base, {"GIT_DIR": "/leaked", "EXTRA": "1"}) == {**kept, "EXTRA": "1"}


@pytest.mark.pure
def test_the_caller_env_list_carries_the_same_git_vars():
    entries = [line.split()[0] for line in (ROOT / "lib/caller_env.txt").read_text().splitlines()
               if line.strip() and not line.startswith("#")]
    assert {name for name in entries if name.startswith("GIT_")} == set(impact.GIT_STEERING_VARS)


def test_git_init_under_cleaned_env_leaves_the_leaked_gitdir_alone(tmp_path: Path):
    # Sanity: the before-fix behaviour, reproduced with the probe's own shape.
    leaked = tmp_path / "g"
    leaked.mkdir()
    victim = tmp_path / "x"
    victim.mkdir()
    # boundary reason: a real `git init` under a leaked GIT_DIR is the test's subject
    subprocess.run(["git", "init", "-q", str(victim)], env={**os.environ, "GIT_DIR": str(leaked)},
                   check=True, capture_output=True, timeout=10)
    assert not (victim / ".git").exists()
    # boundary reason: reading the leaked gitdir's config back is the test's subject
    bare = subprocess.run(["git", "--git-dir", str(leaked), "config", "--bool", "core.bare"],
                          capture_output=True, text=True, check=True, env=impact.cleaned_env())
    assert bare.stdout.strip() == "true"

    leaked2 = tmp_path / "g2"
    leaked2.mkdir()
    clean = tmp_path / "y"
    clean.mkdir()
    dirty = {**os.environ, **{name: str(leaked2) for name in impact.GIT_STEERING_VARS}}
    cleaned = impact.cleaned_env(dirty, {"GIT_DIR": str(leaked2)})
    assert not set(cleaned) & impact.GIT_STEERING_VARS
    # boundary reason: a real `git init` under the cleaned env is the test's subject
    subprocess.run(["git", "init", "-q", str(clean)], env=cleaned, check=True, capture_output=True, timeout=10)
    assert (clean / ".git" / "config").is_file()
    assert list(leaked2.iterdir()) == []


def test_traced_git_init_ignores_the_leaked_git_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    slot = tmp_path / "slot"
    slot.mkdir()
    leaked = tmp_path / "g"
    leaked.mkdir()
    monkeypatch.setenv("GIT_DIR", str(leaked))
    # The proof config is copied into the slot: traced() deletes its scratch when the unit ends.
    proof = slot / "proof-config"
    command = f"git init -q {{scratch}}/repo && cp {{scratch}}/repo/.git/config {shlex.quote(str(proof))}"
    code, _read, _seconds, _wrote, _lines, _coverage = impact.traced(slot, [], command, {}, tmp_path / "unit.log")
    assert code == 0
    assert proof.is_file()
    assert list(leaked.iterdir()) == []


@pytest.mark.pure
def test_push_gate_git_calls_drop_the_leaked_git_dir_vars(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    seen: list[dict] = []

    def fake_run(argv, **kwargs):
        seen.append(kwargs.get("env") or {})
        return subprocess.CompletedProcess(argv, 0, stdout="ok\n")

    for name in impact.GIT_STEERING_VARS:
        monkeypatch.setenv(name, "/leaked")
    monkeypatch.setattr(push_gate.subprocess, "run", fake_run)
    assert push_gate.git(tmp_path, "rev-parse", "HEAD") == "ok"
    assert push_gate.fetch_main(tmp_path)
    assert seen and all(not set(env) & impact.GIT_STEERING_VARS for env in seen)
    assert all(env["PATH"] == os.environ["PATH"] for env in seen)


def _install_fake_run(monkeypatch, module, replies):
    """Record the env of every subprocess.run in `module`, with all steering vars leaked."""
    seen: list[tuple[list[str], dict]] = []

    def fake_run(argv, **kwargs):
        seen.append((list(argv), kwargs.get("env") or {}))
        code, stdout = replies(argv)
        return subprocess.CompletedProcess(argv, code, stdout=stdout)

    for name in impact.GIT_STEERING_VARS:
        monkeypatch.setenv(name, "/leaked")
    monkeypatch.setattr(module.subprocess, "run", fake_run)
    return seen


def _assert_scrubbed(seen):
    assert seen and all(not set(env) & impact.GIT_STEERING_VARS for _argv, env in seen)
    assert all(env["PATH"] == os.environ["PATH"] for _argv, env in seen)


@pytest.mark.pure
def test_refresh_longrun_calls_drop_the_leaked_git_dir_vars(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    tree = "1" * 40
    seen = _install_fake_run(monkeypatch, push_gate,
                             lambda argv: (0, f"state={tree}\n") if "state" in argv else (0, ""))
    monkeypatch.setattr(push_gate.impact, "start", lambda root: tmp_path / "job.log")
    assert push_gate.refresh(tmp_path, tree) == (True, "")
    assert {argv[1] for argv, _env in seen} == {"state", "wait"}
    _assert_scrubbed(seen)


@pytest.mark.pure
def test_allowlist_at_show_drops_the_leaked_git_dir_vars(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    seen = _install_fake_run(monkeypatch, push_gate, lambda argv: (0, "listed\n"))
    assert push_gate.allowlist_at(tmp_path, "a" * 40) == "listed\n"
    _assert_scrubbed(seen)


@pytest.mark.pure
def test_hub_budget_at_calls_drop_the_leaked_git_dir_vars(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    budget = 'hub = [\n{ path = "x.py", kind = "classified", readers = 1, reason = "r" }]\n'
    seen = _install_fake_run(monkeypatch, push_gate,
                             lambda argv: (0, "hub-budget.toml\0") if "ls-tree" in argv else (0, budget))
    merged = push_gate.hub_budget_at(tmp_path, "a" * 40)
    assert [entry["path"] for entry in push_gate.hub_entries(merged)] == ["x.py"]
    assert {"ls-tree" if "ls-tree" in argv else "show" for argv, _env in seen} == {"ls-tree", "show"}
    _assert_scrubbed(seen)


@pytest.mark.pure
def test_touches_gate_git_calls_drop_the_leaked_git_dir_vars(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # touches_gate is a closure inside main(): drive it through main with check/pushed stubbed,
    # capturing at the module subprocess seam its merge-base and diff calls actually use.
    sha = "a" * 40

    def replies(argv):
        if "merge-base" in argv:
            return (0, "base\n")
        if "diff" in argv:
            return (1, "")
        return (0, "b" * 40 + "\n")

    seen = _install_fake_run(monkeypatch, push_gate, replies)
    monkeypatch.setattr(push_gate, "pushed", lambda *args, **kwargs: [("refs/heads/feature", sha)])
    monkeypatch.setattr(push_gate.impact, "extra_gate", lambda root, rev=None: ("src/", ["smoke"]))
    touched: list[bool] = []

    def fake_check(*args, **kwargs):
        touched.append(kwargs["touches_gate"](sha))
        return ""

    monkeypatch.setattr(push_gate, "check", fake_check)
    assert push_gate.main({}, "", tmp_path, fetch=lambda root: True) == 0
    assert touched == [True]
    board = [(argv, env) for argv, env in seen if "merge-base" in argv or "diff" in argv]
    assert len(board) == 2
    _assert_scrubbed(board)


@pytest.mark.pure
def test_longrun_unset_list_matches_the_git_steering_vars():
    text = (ROOT / "lib/tools/longrun.sh").read_text()
    unset = {token for line in text.splitlines() if line.startswith("unset ")
             for token in line.split()[1:]}
    assert {name for name in unset if name.startswith("GIT_")} == set(impact.GIT_STEERING_VARS)
