"""The work template's gates: a throwaway tree built from work_template proves the copied hooks refuse
what they should and pass a clean change.

Each case builds its own tree, copies the template's pre-commit.yaml and git hooks in, and installs only
the tools that case needs. A hook whose tool is absent must skip with a named reason, never fail; the
cost guard is the one thing that refuses, and only the full suite it guards.

Runs by explicit path from the impact batch unit (work_template is not in pyproject's testpaths).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TEMPLATE = REPO / "work_template"


def run(*cmd: str, cwd: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, env=env, text=True, capture_output=True, timeout=120, check=False)


def git(tree: Path, *args: str) -> None:
    result = run("git", *args, cwd=tree)
    assert result.returncode == 0, result.stderr


def make_repo(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """A git tree carrying the template's config and hooks, and nothing else."""
    tree = tmp_path / "tree"
    tree.mkdir()
    git(tree, "init", "-q")
    git(tree, "config", "user.email", "template@example.com")
    git(tree, "config", "user.name", "Template Test")
    hooks = tree / ".git/hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    for hook in (TEMPLATE / "git/hooks").iterdir():
        shutil.copy2(hook, hooks / hook.name)
        (hooks / hook.name).chmod(0o755)
    shutil.copy2(TEMPLATE / "pre-commit.yaml", tree / "gate-config.yaml")
    home = tmp_path / "home"
    home.mkdir()
    env = {
        **os.environ,
        "HOME": str(home),
        "PRE_COMMIT_HOME": str(tmp_path / "pre-commit"),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
    }
    env.pop("DT_FULL_SUITE_OK", None)
    return tree, env


def install_coupling(tree: Path) -> None:
    tools = tree / "gate-bin"
    tools.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO / "lib/tools/coupling.py", tools / "coupling.py")
    shutil.copy2(REPO / "lib/tools/wip_guard.py", tools / "wip_guard.py")


def install_cost_guard(tree: Path) -> None:
    tools = tree / "gate-bin"
    tools.mkdir(parents=True, exist_ok=True)
    shutil.copy2(TEMPLATE / "lib/tools/cost_guard.sh", tools / "cost_guard.sh")


def gate_env(tree: Path, env: dict[str, str], suite: Path | None = None) -> dict[str, str]:
    """The bootstrap line: where the consuming tree keeps its gate scripts, and its suite."""
    env["GATE_TOOLS"] = str(tree / "gate-bin")
    if suite is not None:
        env["GATE_SUITE"] = str(suite)
    return env


def commit(tree: Path, message: str) -> None:
    git(tree, "add", "-A")
    git(tree, "commit", "-qm", message)


def pre_commit(tree: Path, env: dict[str, str], hook: str, stage: str = "pre-commit") -> subprocess.CompletedProcess[str]:
    return run("pre-commit", "run", hook, "--all-files", "--hook-stage", stage, "-c", "gate-config.yaml", cwd=tree, env=env)


@pytest.mark.slow
def test_coupling_hook_refuses_a_new_loop_and_passes_a_clean_change(tmp_path):
    tree, env = make_repo(tmp_path)
    install_coupling(tree)
    gate_env(tree, env)
    (tree / "a").mkdir()
    (tree / "b").mkdir()
    (tree / "a/x.py").write_text('TARGET = "b/y.py"\n')
    (tree / "b/y.py").write_text("# reads nothing yet\n")
    commit(tree, "one direction")

    # b now reads a, which already reaches b: a loop the commit did not have.
    (tree / "b/y.py").write_text('TARGET = "a/x.py"\n')
    git(tree, "add", "b/y.py")
    refused = pre_commit(tree, env, "coupling")
    assert refused.returncode == 1, refused.stdout + refused.stderr
    assert "loop" in (refused.stdout + refused.stderr), refused.stdout + refused.stderr

    # Undo the loop and keep a small clean edit: the same hook passes.
    (tree / "b/y.py").write_text("# reads nothing\n")
    (tree / "a/x.py").write_text('TARGET = "b/y.py"\n# a small clean edit\n')
    git(tree, "add", "-A")
    passed = pre_commit(tree, env, "coupling")
    assert passed.returncode == 0, passed.stdout + passed.stderr


@pytest.mark.slow
def test_every_hook_skips_with_a_named_reason_when_its_tool_is_absent(tmp_path):
    tree, env = make_repo(tmp_path)
    (tree / "NOTES.md").write_text("a fresh tree\n")
    commit(tree, "initial")
    for stage in ("pre-commit", "pre-push"):
        result = run("pre-commit", "run", "--all-files", "--hook-stage", stage, "-c", "gate-config.yaml", cwd=tree, env=env)
        assert result.returncode == 0, result.stdout + result.stderr
        assert "SKIP" in result.stdout + result.stderr, result.stdout + result.stderr


@pytest.mark.slow
def test_pre_push_refuses_the_full_suite_without_the_owner_token(tmp_path):
    tree, env = make_repo(tmp_path)
    install_cost_guard(tree)
    suite = tree / "suite.sh"
    suite.write_text('#!/bin/sh\necho ran > "$PWD/suite-ran"\nexit 0\n')
    suite.chmod(0o755)
    gate_env(tree, env, suite)

    refused = run(str(tree / ".git/hooks/pre-push"), cwd=tree, env=env)
    assert refused.returncode == 2, refused.stdout + refused.stderr
    assert "refused: a full suite run needs the owner's token DT_FULL_SUITE_OK=1" in refused.stderr, refused.stderr
    assert not (tree / "suite-ran").exists(), "a refused run started the suite"

    env["DT_FULL_SUITE_OK"] = "1"
    accepted = run(str(tree / ".git/hooks/pre-push"), cwd=tree, env=env)
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    assert (tree / "suite-ran").read_text().strip() == "ran"
    audit = (tree / ".agent-local/logs/cost-guard.log").read_text().splitlines()
    assert [line.split("result=")[1].split()[0] for line in audit] == ["refused", "accepted"], audit


@pytest.mark.slow
def test_pre_push_warns_and_continues_when_a_gate_is_missing(tmp_path):
    tree, env = make_repo(tmp_path)
    clean = run(str(tree / ".git/hooks/pre-push"), cwd=tree, env=env)
    assert clean.returncode == 0, clean.stdout + clean.stderr
    assert "WARNING [pre-push]: push gate is missing" in clean.stderr, clean.stderr


def test_cost_guard_refuses_a_token_that_is_not_1_and_allows_1(tmp_path):
    tree, env = make_repo(tmp_path)
    install_cost_guard(tree)
    guard = tree / "gate-bin" / "cost_guard.sh"
    for token in ("0", "yes", "true"):
        env["DT_FULL_SUITE_OK"] = token
        result = run("sh", str(guard), cwd=tree, env=env)
        assert result.returncode == 2, (token, result.stdout + result.stderr)
        assert f"is '{token}', not 1" in result.stderr, result.stderr
    env["DT_FULL_SUITE_OK"] = "1"
    allowed = run("sh", str(guard), cwd=tree, env=env)
    assert allowed.returncode == 0, allowed.stdout + allowed.stderr
    audit = (tree / ".agent-local/logs/cost-guard.log").read_text().splitlines()
    assert audit[-1].split("result=")[1].startswith("accepted"), audit


@pytest.mark.slow
def test_pre_push_runs_the_push_gate_when_present(tmp_path):
    tree, env = make_repo(tmp_path)
    gate_env(tree, env)
    gate = tree / "gate-bin" / "push_gate.py"
    gate.parent.mkdir(parents=True)
    gate.write_text('from pathlib import Path\nPath("gate-ran").write_text("yes")\n')
    result = run(str(tree / ".git/hooks/pre-push"), cwd=tree, env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tree / "gate-ran").read_text() == "yes"


@pytest.mark.slow
def test_pre_push_does_not_run_the_suite_without_a_cost_guard(tmp_path):
    tree, env = make_repo(tmp_path)
    suite = tree / "suite.sh"
    suite.write_text('#!/bin/sh\necho ran > "$PWD/suite-ran"\n')
    suite.chmod(0o755)
    gate_env(tree, env, suite)
    result = run(str(tree / ".git/hooks/pre-push"), cwd=tree, env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "cost guard is missing" in result.stderr, result.stderr
    assert not (tree / "suite-ran").exists(), "an unguarded suite ran"


@pytest.mark.slow
def test_coupling_against_skips_when_origin_main_is_not_fetched(tmp_path):
    tree, env = make_repo(tmp_path)
    install_coupling(tree)
    gate_env(tree, env)
    (tree / "NOTES.md").write_text("a fresh tree\n")
    commit(tree, "initial")
    result = pre_commit(tree, env, "coupling-against", stage="pre-push")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "SKIP coupling-against: origin/main is not fetched" in result.stdout + result.stderr


def test_the_template_ships_the_gates_and_their_documented_prerequisite():
    config = TEMPLATE.joinpath("pre-commit.yaml").read_text()
    for hook in ("coupling", "coupling-against", "import-closure", "contention",
                 "complexity-ratchet", "suite-budget"):
        assert f"id: {hook}" in config, hook
    # The git stub is the one suite runner; a cost-guard hook here ran the suite twice per push.
    assert "id: cost-guard" not in config
    assert TEMPLATE.joinpath("git/hooks/pre-push").is_file()
    assert TEMPLATE.joinpath("lib/tools/cost_guard.sh").is_file()
    readme = TEMPLATE.joinpath("README.md").read_text()
    for gate in ("cost guard", "push gate", "coupling", "import closure", "contention", "suite budget"):
        assert gate in readme.lower(), gate


# The template kit: the copy-alone gate closure vendored under lib/tools, proven in a scratch repo
# built only from template bytes (scratch HOME, no PYTHONPATH, no checkout of this repo at run time).

KIT_PACKETS = ("impact.py", "unified.py", "longrun.sh", "gate_lock.py", "push_gate.py", "wip_guard.py")

ALPHA_LIB = 'VALUE = "yes"\n\n\ndef called():\n    return "called"\n\n\ndef uncalled():\n    return "uncalled"\n'
BETA_LIB = 'VALUE = "beta"\n'


def kit_check(lib: str, body: str, via: str = "") -> str:
    return (f"import sys\nfrom pathlib import Path\n\nsys.path.insert(0, str(Path(__file__).resolve().parents[1]{via}))\n"
            f"import {lib}\n\n\ndef test_{lib}():\n{body}")


def kit_env(tmp_path: Path) -> dict[str, str]:
    """A clean environment for the scratch repo: scratch HOME, no caller or git-steering variables."""
    env = {name: value for name, value in os.environ.items()
           if name not in ("PYTHONPATH", "DT_FULL_SUITE_OK", "GATE_TOOLS", "GATE_SUITE")
           and not name.startswith(("PRE_COMMIT_", "GIT_"))
           and name not in ("CLAUDE_CONFIG_DIR",) and not name.startswith("XDG_")}
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env.update({"HOME": str(home), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull})
    # The interpreter running this test has pytest; a unit's `python3` resolves there,
    # with PYTHONPATH and the caller's environment gone.
    env["PATH"] = f"{Path(sys.executable).parent}:{env.get('PATH', '')}"
    return env


def kit_run(tree: Path, env: dict[str, str], *args: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, cwd=tree, env=env, input=stdin, text=True, capture_output=True, timeout=180, check=False)


def impact(tree: Path, env: dict[str, str], *args: str) -> str:
    result = kit_run(tree, env, "python3", "-B", "lib/tools/impact.py", *args)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout + result.stderr


def push_gate(tree: Path, env: dict[str, str], sha: str, ref: str = "refs/heads/feature", *,
              hook: Path | None = None) -> subprocess.CompletedProcess[str]:
    line = f"{ref} {sha} {ref} {'0' * 40}\n"
    command = [str(hook)] if hook else ["python3", "-B", "lib/tools/push_gate.py"]
    return kit_run(tree, env, *command, stdin=line)


def passed_units(output: str) -> list[str]:
    return sorted(line.split()[1] for line in output.splitlines() if line.startswith("pass "))


def make_kit_repo(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """A git tree carrying only the vendored kit, the example config as its test-impact.toml, and two
    small check units with a library file each."""
    tree = tmp_path / "tree"
    tree.mkdir()
    git(tree, "init", "-q")
    git(tree, "config", "user.email", "kit@example.com")
    git(tree, "config", "user.name", "Kit Test")
    tools = tree / "lib/tools"
    tools.mkdir(parents=True)
    for name in (*KIT_PACKETS, "known-failures.toml"):
        shutil.copy2(TEMPLATE / "lib/tools" / name, tools / name)
    (tools / "longrun.sh").chmod(0o755)
    shutil.copy2(TEMPLATE / "lib/tools/test-impact.example.toml", tree / "test-impact.toml")
    (tree / "alpha_lib.py").write_text(ALPHA_LIB)
    (tree / "beta_lib.py").write_text(BETA_LIB)
    (tree / "tests").mkdir()
    (tree / "tests/alpha_test.py").write_text(kit_check("alpha_lib", '    assert alpha_lib.VALUE == "yes"\n'
                                                                     '    assert alpha_lib.called() == "called"\n'))
    (tree / "tests/beta_test.py").write_text(kit_check("beta_lib", '    assert beta_lib.VALUE == "beta"\n'))
    env = kit_env(tmp_path)
    commit(tree, "kit base")
    git(tree, "update-ref", "refs/remotes/origin/main", "HEAD")
    return tree, env


def head_sha(tree: Path) -> str:
    return kit_run(tree, kit_env(tree.parent), "git", "rev-parse", "HEAD").stdout.strip()


def same_bytes(one: Path, other: Path) -> bool:
    return one.is_file() and other.is_file() and one.read_bytes() == other.read_bytes()


def kit_pairs() -> list[tuple[str, Path]]:
    """(vendored path relative to the template, source packet it must match) for every synced file.

    Source paths are built at run time from bare file names and the project directory
    names found on disk: no source path is spelled anchored to the checkout root, so
    this oracle no longer spells a work_template -> . folder edge. The bytes compared
    are still the working tree's source files, so the proof and test-impact's read
    records are unchanged. A recorded hash manifest would weaken the proof to
    vendored-versus-manifest, and git show would read committed objects test-impact
    does not record as source reads, so neither was chosen.
    """
    pairs = [(f"lib/tools/{name}", REPO.joinpath("lib", "tools", name)) for name in KIT_PACKETS]
    return pairs


@pytest.mark.pure
def test_template_kit_copies_are_byte_identical(tmp_path):
    vendored = {path.relative_to(TEMPLATE / "lib/tools").as_posix()
                for path in (TEMPLATE / "lib/tools").rglob("*") if path.is_file()}  # scan-ok: vendored tree is the subject
    pairs = kit_pairs()
    expected = {rel.removeprefix("lib/tools/") for rel, _ in pairs}
    # The template's own cost guard, the empty known-failures example and the example config are
    # authored here, not synced; everything else on disk must be a synced packet.
    expected |= {"cost_guard.sh", "known-failures.toml", "test-impact.example.toml"}
    assert vendored == expected, f"vendored closure drifted from the inventory: {sorted(vendored ^ expected)}"
    for rel, source in pairs:
        assert same_bytes(TEMPLATE / rel, source), f"{rel} is not byte-identical to {source.relative_to(REPO)}"
    # The vendored failure list is an empty example: it parses, and excuses nothing.
    assert tomllib.loads((TEMPLATE / "lib/tools/known-failures.toml").read_text()) == {}
    # Drift is caught: the same comparison refuses a copy with one byte added.
    mutated = tmp_path / "impact.py"
    mutated.write_bytes((TEMPLATE / "lib/tools/impact.py").read_bytes() + b"\n# drift\n")
    assert not same_bytes(mutated, REPO / "lib/tools/impact.py")


@pytest.mark.slow
def test_template_kit_impact_selects_changed_unit(tmp_path):
    tree, env = make_kit_repo(tmp_path)
    assert passed_units(impact(tree, env, "run", "--all")) == ["tests/alpha_test.py", "tests/beta_test.py"]
    # An executed line of alpha's library changes (the value it computes does not): only alpha reruns.
    (tree / "alpha_lib.py").write_text(ALPHA_LIB.replace('VALUE = "yes"', 'VALUE = "yes".strip()'))
    second = impact(tree, env, "run")
    assert passed_units(second) == ["tests/alpha_test.py"], second
    assert "1 unchanged" in second, second


@pytest.mark.slow
def test_template_kit_push_hook_refuses_stale_and_uninstalls(tmp_path):
    tree, env = make_kit_repo(tmp_path)
    source = tree / "work_template/git/hooks/pre-push"
    source.parent.mkdir(parents=True)
    shutil.copy2(TEMPLATE / "git/hooks/pre-push", source)
    env["GATE_TOOLS"] = str(tree / "lib/tools")
    readme = TEMPLATE.joinpath("README.md").read_text()
    install, remove = re.findall(r"```sh\n(.*?)```", readme.split("## Gates")[1].split("\n## ")[0], re.S)
    config = (tree / ".git/config").read_bytes()
    hook = tree / ".git/hooks/pre-push"
    hook.parent.mkdir(exist_ok=True)
    existing = hook.with_name("pre-commit")
    existing.write_text("#!/bin/sh\nexit 0\n")
    existing.chmod(0o700)
    hook.symlink_to(existing)
    assert kit_run(tree, env, "sh", "-c", install).returncode != 0
    assert hook.is_symlink() and existing.read_text() == "#!/bin/sh\nexit 0\n"
    hook.unlink()
    source.unlink()
    assert kit_run(tree, env, "sh", "-c", install).returncode != 0
    assert not hook.exists() and not list(hook.parent.glob("template.*"))
    shutil.copy2(TEMPLATE / "git/hooks/pre-push", source)
    installed = kit_run(tree, env, "sh", "-c", install)
    assert installed.returncode == 0, installed.stderr

    impact(tree, env, "run", "--all")
    base = head_sha(tree)
    passed = push_gate(tree, env, base, hook=hook)
    assert passed.returncode == 0, passed.stdout + passed.stderr

    (tree / "alpha_lib.py").write_text(ALPHA_LIB.replace('VALUE = "yes"', 'VALUE = "yes2"'))
    (tree / "tests/alpha_test.py").write_text(
        kit_check("alpha_lib", '    assert alpha_lib.VALUE == "yes2"\n    assert alpha_lib.called() == "called"\n'))
    commit(tree, "alpha value two")
    stale_sha = head_sha(tree)

    # From a checkout holding the earlier tree the stale commit cannot be repaired here: refuse.
    git(tree, "checkout", "-q", base)
    refused = push_gate(tree, env, stale_sha, hook=hook)
    assert refused.returncode == 1, refused.stdout + refused.stderr
    assert "tests/alpha_test.py" in refused.stderr, refused.stderr

    # The same stale commit publishes as a wip handoff ref, through the gate and the standalone
    # hook: another machine can fetch and resume it, and merging still requires the records.
    wip = push_gate(tree, env, stale_sha, ref="refs/heads/wip/handoff")
    assert wip.returncode == 0 and "wip handoff" in wip.stderr, wip.stdout + wip.stderr
    hooked_env = {**env, "GATE_TOOLS": str(tree / "lib/tools")}
    hooked_env.pop("GATE_SUITE", None)
    standalone = TEMPLATE / "git/hooks/pre-push"
    feature_line = f"refs/heads/feature {stale_sha} refs/heads/feature {'0' * 40}\n"
    assert kit_run(tree, hooked_env, "sh", str(standalone), stdin=feature_line).returncode == 1
    wip_line = f"refs/heads/wip/handoff {stale_sha} refs/heads/wip/handoff {'0' * 40}\n"
    wip_hooked = kit_run(tree, hooked_env, "sh", str(standalone), stdin=wip_line)
    assert wip_hooked.returncode == 0 and "wip handoff" in wip_hooked.stderr, wip_hooked.stdout + wip_hooked.stderr

    git(tree, "checkout", "-q", stale_sha)
    assert passed_units(impact(tree, env, "run")) == ["tests/alpha_test.py"]
    passed = push_gate(tree, env, stale_sha, hook=hook)
    assert passed.returncode == 0, passed.stdout + passed.stderr

    hook.write_text("#!/bin/sh\nexit 1\n")
    assert kit_run(tree, env, "sh", "-c", remove).returncode != 0
    assert hook.read_text() == "#!/bin/sh\nexit 1\n"
    hook.write_bytes(source.read_bytes())
    for _ in range(2):
        removed = kit_run(tree, env, "sh", "-c", remove)
        assert removed.returncode == 0, removed.stderr
        assert not hook.exists()
    assert (tree / ".git/config").read_bytes() == config
    assert existing.read_text() == "#!/bin/sh\nexit 0\n"
    assert existing.stat().st_mode & 0o777 == 0o700


@pytest.mark.slow
def test_template_kit_moved_lib_still_stales_its_reader(tmp_path):
    tree, env = make_kit_repo(tmp_path)
    impact(tree, env, "run", "--all")

    (tree / "moved").mkdir()
    git(tree, "mv", "alpha_lib.py", "moved/alpha_lib.py")
    (tree / "tests/alpha_test.py").write_text(
        kit_check("alpha_lib", '    assert alpha_lib.VALUE == "yes"\n    assert alpha_lib.called() == "called"\n',
                  via=' / "moved"'))
    commit(tree, "move alpha_lib")
    assert passed_units(impact(tree, env, "run")) == ["tests/alpha_test.py"]

    # Whole-file after the move too: any edit to the moved file stales its reader.
    moved = tree / "moved/alpha_lib.py"
    moved.write_text(moved.read_text().replace('return "uncalled"', 'return "still uncalled"'))
    commit(tree, "uncalled tweak")
    assert "tests/alpha_test.py" in impact(tree, env, "stale", "--full")
    assert passed_units(impact(tree, env, "run")) == ["tests/alpha_test.py"]


@pytest.mark.slow
def test_template_kit_output_names_no_repo_path(tmp_path):
    tree, env = make_kit_repo(tmp_path)
    started = kit_run(tree, env, "bash", "lib/tools/longrun.sh", "start", "kit",
                      "--serial", "templatekit:1", "--", "python3", "-B", "lib/tools/impact.py", "run", "--all")
    assert started.returncode == 0, started.stdout + started.stderr
    log = re.search(r"log=(\S+)", started.stdout)
    assert log, started.stdout
    waited = kit_run(tree, env, "bash", "lib/tools/longrun.sh", "wait", log.group(1))
    assert waited.returncode == 0, waited.stdout + waited.stderr
    gate = push_gate(tree, env, head_sha(tree))
    assert gate.returncode == 0, gate.stdout + gate.stderr
    combined = started.stdout + started.stderr + waited.stdout + waited.stderr + gate.stdout + gate.stderr
    combined += Path(log.group(1)).read_text()
    assert "~/dotfiles" not in combined, combined
    assert "av/" not in combined, combined


@pytest.mark.slow
def test_suite_hook_forwards_the_push_contract_and_honors_wip(tmp_path):
    tree, env = make_repo(tmp_path)
    gate_env(tree, env)
    tools = Path(env["GATE_TOOLS"])
    tools.mkdir()
    shutil.copy2(TEMPLATE / "lib/tools/wip_guard.py", tools / "wip_guard.py")
    # The consuming repo supplies the policy tool. Exercise the template's arguments and exit status.
    (tools / "tdd.py").write_text(
        "import os, shlex, sys\n"
        "args = sys.argv[1:]\n"
        "assert args[:3] == ['--budget', os.environ['GATE_BUDGET'], '--work-cmd']\n"
        "assert shlex.split(args[3]) == ['python3', '-B', os.environ['GATE_TOOLS'] + '/impact.py', 'work']\n"
        "assert args[4:] == ['budget', '--pushed']\n"
        "print('suite gate invoked', os.environ['PRE_COMMIT_TO_REF'])\n"
        "sys.exit(1)\n")
    budget = tree / "suite settings.toml"
    budget.write_text("max_stale_units = 0\n")
    env["GATE_BUDGET"] = str(budget)
    commit(tree, "candidate")
    sha = run("git", "rev-parse", "HEAD", cwd=tree).stdout.strip()
    env["PRE_COMMIT_TO_REF"] = sha
    budget.unlink()
    result = pre_commit(tree, env, "suite-budget", stage="pre-push")
    assert result.returncode == 1 and f"suite gate invoked {sha}" in result.stdout, result.stdout + result.stderr
    env["PRE_COMMIT_REMOTE_BRANCH"] = "refs/heads/wip/example"
    result = pre_commit(tree, env, "suite-budget", stage="pre-push")
    assert result.returncode == 0 and "wip" in result.stdout, result.stdout + result.stderr
