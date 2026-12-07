"""A leaked GIT_DIR must not steer impact's git calls or a unit's `git init` (bare flip, T-71).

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
    code, _read, _seconds, _wrote = impact.traced(slot, [], command, {}, tmp_path / "unit.log")
    assert code == 0
    assert proof.is_file()
    assert list(leaked.iterdir()) == []
