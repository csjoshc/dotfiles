"""merge-gate blocks agent merges, approvals and pushes to protected branches."""

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock

import pytest

GATE = Path(__file__).with_name("merge-gate.py")


ENV = {k: v for k, v in os.environ.items() if k not in {"DEVIN_PROJECT_DIR", "CLAUDE_PROJECT_DIR"}}


_GATE_MODULE = None


def call(stdin: str) -> tuple[int, str]:
    """The gate's main() in this process, returning its exit code and stderr: a fresh interpreter per case
    was most of these tests' time. test_ordinary_calls_never_load_the_git_probe starts merge-gate.py itself
    and covers the entry point, stdin and the import cost."""
    global _GATE_MODULE
    if _GATE_MODULE is None:
        _GATE_MODULE = load_gate()
    # These cases check the allow or block decision. The 3 s probe budget is a fail-closed limit with tests of
    # its own (test_gate_timeout_denies, test_merge_gate_root_cause.py), so a slow git here must not flip them.
    _GATE_MODULE.PROBE_BUDGET = 60.0
    _GATE_MODULE.STARTED = time.monotonic()
    here = os.getcwd()
    err = io.StringIO()
    with (mock.patch.dict(os.environ, ENV, clear=True), mock.patch.object(sys, "stdin", io.StringIO(stdin)),
          contextlib.redirect_stderr(err)):
        os.chdir("/")  # neutral cwd so the repo the tests run from never decides the outcome
        try:
            return _GATE_MODULE.main(), err.getvalue()
        finally:
            os.chdir(here)


def run(payload: dict) -> int:
    return call(json.dumps(payload))[0]


def shell(cmd: str, tool: str = "exec") -> int:
    return run({"tool_name": tool, "tool_input": {"command": cmd}})


@pytest.mark.parametrize("cmd", ["gh pr merge 55 --squash"])
def test_blocks(cmd: str) -> None:
    assert shell(cmd) == 2
    assert shell(cmd, tool="Bash") == 2


@pytest.mark.parametrize("cmd", ["gh pr create --draft --base main --head feat/x"])
def test_allows(cmd: str) -> None:
    assert shell(cmd) == 0


# The shell drops quotes before gh sees its arguments, so a quoted route or subcommand is the same call.
@pytest.mark.parametrize("cmd", ["gh api 'repos/o/r/pulls/5/merge' -X PUT"])
def test_quotes_do_not_hide_a_gh_merge_or_approval(cmd: str) -> None:
    assert shell(cmd) == 2, cmd


@pytest.mark.parametrize("cmd", ['gh pr review 5 --comment -b "please do not --approve this yet"'])
def test_quoted_prose_in_a_gh_call_still_passes(cmd: str) -> None:
    # red-first: exempt preservation; reading quoted single words must not start reading quoted prose
    assert shell(cmd) == 0, cmd


# A redirect is not a remote or a refspec: `git push > log 2>&1` is a bare push of the current branch.
@pytest.mark.parametrize("cmd", ["git push > push.log 2>&1"])
def test_a_redirect_does_not_hide_a_bare_push_of_main(unguarded: Path, checkout: Path, cmd: str) -> None:
    assert in_dir(cmd, unguarded, {}) == 2, cmd
    assert in_dir(cmd, checkout / ".worktrees/feat", {}) == 0, cmd  # the same push from a feature branch


def test_a_redirected_push_of_a_feature_branch_passes() -> None:
    # red-first: exempt preservation; dropping redirect words must not drop the refspec
    assert shell("git push origin feat/x > push.log 2>&1") == 0
    assert shell("git push origin main > push.log 2>&1") == 2
    assert shell("git push origin main>push.log") == 2
    assert shell("git log -n 5 > main") == 0
    assert shell("git commit -m 'a > b' && git push origin feat/x") == 0


# Calling the real gh by path skips the git/gh-guard.sh wrapper, so the gate is the only guard.
GH_SPELLINGS = [
    "gh",
    "/opt/homebrew/bin/gh",
    "~/.local/bin/gh",
    "$HOME/.local/bin/gh",
    "./bin/gh",
    "$(brew --prefix)/bin/gh",
    '"gh"',
    "'gh'",
    '"/opt/homebrew/bin/gh"',
    "'/opt/homebrew/bin/gh'",
    '"$HOME/.local/bin/gh"',
    "\\gh",
    '"/opt/my tools/gh"',
    "gh.exe",
    '"/mnt/c/Program Files/GitHub CLI/gh.exe"',
]
GH_MERGING_ARGS = [
    "pr merge 5 --squash",
    "-R o/r pr merge 7",
    "pr review 5 --approve",
    "pr review 5 -a -b ok",
    "api -X PUT repos/o/r/pulls/5/merge",
    "api repos/o/r/merges -f base=main -f head=feat",
    "api -X PATCH repos/o/r/git/refs/heads/main -f sha=abc",
    "api -X PUT repos/o/r/contents/f.txt -f branch=main -f message=m",
    "api graphql -f query='mutation { mergePullRequest(input: {}) { x } }'",
    "api graphql -f query='mutation { enablePullRequestAutoMerge(input: {}) { x } }'",
    "api graphql -f query='mutation { addPullRequestReview(input: {event: APPROVE}) { x } }'",
]
GH_READING_ARGS = [
    "pr view 5 --json state",
    "pr list --state merged",
    "pr create --draft --base main --head feat/x",
    "pr review 5 --comment -b 'looks off'",
    "api repos/o/r/pulls/5/comments",
    "api -X PATCH repos/o/r/git/refs/heads/feat -f sha=abc",
    "api -X PUT repos/o/r/contents/f.txt -f branch=feat -f message=m",
    "api graphql -f query='query { viewer { login } }'",
]


@pytest.mark.parametrize("args", [GH_MERGING_ARGS[0]])
@pytest.mark.parametrize("gh", [GH_SPELLINGS[0]])
def test_gh_in_any_spelling_is_blocked(gh: str, args: str) -> None:
    assert shell(f"{gh} {args}") == 2
    assert shell(f"{gh} {args}", tool="Bash") == 2


@pytest.mark.parametrize("cmd", ["cd /repo && /opt/homebrew/bin/gh pr merge 5"])
def test_path_qualified_gh_is_blocked_in_any_command_shape(cmd: str) -> None:
    assert shell(cmd) == 2
    assert shell(cmd, tool="Bash") == 2


@pytest.mark.parametrize("args", [GH_READING_ARGS[0]])
@pytest.mark.parametrize("gh", [GH_SPELLINGS[0]])
def test_gh_reads_pass_in_any_spelling(gh: str, args: str) -> None:
    assert shell(f"{gh} {args}") == 0
    assert shell(f"{gh} {args}", tool="Bash") == 0


@pytest.mark.parametrize("cmd", ["ghc pr merge 5"])
def test_gh_lookalikes_and_quoted_text_pass(cmd: str) -> None:
    assert shell(cmd) == 0
    assert shell(cmd, tool="Bash") == 0


def test_skills_repo_is_not_exempt() -> None:
    skills = str(Path.home() / ".skills")
    assert shell("cd ~/.skills && git push origin main") == 2
    assert shell(f"git -C {skills} push origin HEAD:main") == 2
    assert run({"tool_name": "exec", "tool_input": {"command": "git push origin main",
                                                     "workdir": skills}}) == 2


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    """A primary checkout on main with a linked worktree on feat under .worktrees/feat."""
    repo = tmp_path / "repo"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(repo)]
    # No template: the machine's guard hooks would refuse the commit on main.
    subprocess.run(["git", "init", "-q", "--template=", "-b", "main", str(repo)], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "base"], check=True)
    subprocess.run([*git, "worktree", "add", "-q", "-b", "feat", ".worktrees/feat"], check=True)
    return repo


def in_dir(cmd: str, session: Path, tool_input: dict) -> int:
    return run({"tool_name": "Bash", "tool_input": {"command": cmd, **tool_input},
                "cwd": str(session)})


@pytest.mark.slow
@pytest.mark.parametrize("tool_input", [{"cwd": ".worktrees/feat"}])
def test_tool_dir_on_a_feature_branch_allows_rebase(checkout: Path, tool_input: dict) -> None:
    # The session sits on main; the command runs in the feat worktree.
    assert in_dir("git rebase main", checkout, tool_input) == 0
    assert in_dir("git rebase main", checkout, {"cwd": str(checkout / ".worktrees/feat")}) == 0


# Work reaches main only through a merged PR on the remote, so every local way of importing
# commits into a checked-out main stays blocked; the owner's decision, 2026-10-27.
@pytest.mark.slow
@pytest.mark.parametrize("cmd", ["git rebase feat"])
def test_tool_dir_on_main_still_blocks_local_merges(checkout: Path, cmd: str) -> None:
    assert in_dir(cmd, checkout, {}) == 2
    assert in_dir(cmd, checkout / ".worktrees/feat", {"cwd": "../.."}) == 2
    assert in_dir(cmd, checkout / ".worktrees/feat", {}) == 0  # the same command on feat


def install_ref_guard(repo: Path) -> Path:
    """The template's reference-transaction stub in the repo's hooks, as `git init` leaves it on this machine."""
    hook = repo / ".git/hooks/reference-transaction"
    hook.parent.mkdir(exist_ok=True)
    shutil.copy2(GATE.parents[2] / "git/template/hooks/reference-transaction", hook)
    return hook


def main_repo(path: Path) -> Path:
    """A repo on main with one commit and no hooks: no template, so the machine's guards stay out."""
    subprocess.run(["git", "init", "-q", "--template=", "-b", "main", str(path)], check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(path), "commit", "-q",
                    "--allow-empty", "-m", "base"], check=True)
    return path


# Built once: the gate only reads these repos.
@pytest.fixture(scope="module")
def unguarded(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return main_repo(tmp_path_factory.mktemp("unguarded") / "repo")


def guard_home(home: Path) -> Path:
    """A HOME that holds the shared ref guard where the template's stub looks for it."""
    link = home / ".config/git/protect-refs"
    link.parent.mkdir(parents=True)
    link.symlink_to(GATE.parents[2] / "bin/guard/protect-refs.sh")
    return home


@pytest.fixture(scope="module")
def guarded_repo(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    repo = main_repo(tmp_path_factory.mktemp("guarded") / "repo")
    install_ref_guard(repo)
    return repo, guard_home(tmp_path_factory.mktemp("guard-home"))


@pytest.fixture
def guarded(guarded_repo: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repo on main with the ref guard's stub, judged from a HOME that holds the guard the stub runs."""
    repo, home = guarded_repo
    monkeypatch.setitem(ENV, "HOME", str(home))
    return repo


# The 2026-11-14 false block: a commit message that only mentions the command.
PROSE_ABOUT_A_MERGE = "git commit -F - <<'EOF'\nfix the guard\n\nOn the main branch and git merge feat, the tree changed.\nEOF"


# Where the ref guard is installed, git itself refuses an unreviewed merge or pull before it touches
# the tree, for any caller. The gate then stops guessing those two from the command text.
@pytest.mark.parametrize("cmd", ["git merge feat"])
def test_merge_and_pull_on_main_are_left_to_an_installed_ref_guard(unguarded: Path, guarded: Path, cmd: str) -> None:
    assert in_dir(cmd, unguarded, {}) == 2  # no guard in this repo: the text rule is the only layer
    assert in_dir(cmd, guarded, {}) == 0


@pytest.mark.parametrize("payload", [{"tool_name": "Bash", "tool_input": {"command": "git merge feat"}, "cwd": "{repo}"}], ids=["claude-bash"])
def test_every_harness_payload_reaches_the_installed_ref_guard(guarded: Path, payload: dict) -> None:
    assert run(json.loads(json.dumps(payload).replace("{repo}", str(guarded)))) == 0


@pytest.mark.parametrize("cmd", ["git rebase feat"])
def test_an_installed_ref_guard_frees_nothing_but_merge_and_pull(guarded: Path, cmd: str) -> None:
    # red-first: exempt preservation; the gate keeps every rule git cannot enforce before the tree changes
    assert in_dir(cmd, guarded, {}) == 2


def test_only_a_hook_git_will_run_counts_as_the_ref_guard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with_guard, without_guard = str(guard_home(tmp_path / "home")), str(tmp_path / "bare-home")
    monkeypatch.setitem(ENV, "HOME", with_guard)
    checkout = main_repo(tmp_path / "repo")
    hook = checkout / ".git/hooks/reference-transaction"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\nexit 0\n")
    hook.chmod(0o755)
    assert in_dir("git merge feat", checkout, {}) == 2  # some other hook
    install_ref_guard(checkout).chmod(0o644)
    assert in_dir("git merge feat", checkout, {}) == 2  # the stub, but git will not run it
    hook.chmod(0o755)
    assert in_dir("git merge feat", checkout, {}) == 0
    monkeypatch.setitem(ENV, "HOME", without_guard)
    assert in_dir("git merge feat", checkout, {}) == 2  # the stub would find no guard to run
    monkeypatch.setitem(ENV, "HOME", with_guard)
    subprocess.run(["git", "-C", str(checkout), "config", "core.hooksPath", str(checkout / "elsewhere")], check=True)
    assert in_dir("git merge feat", checkout, {}) == 2  # git reads its hooks from somewhere else


@pytest.mark.pure
def test_a_guard_probe_that_fails_keeps_the_text_rule(monkeypatch) -> None:
    # red-first: exempt preservation; an unanswered probe must never read as "the guard is there"
    gate = load_gate()

    def probe(_repo: str, *args: str) -> str:
        if "--git-path" in args:
            raise gate.ProbeFailed("git did not answer")
        return "main"

    monkeypatch.setattr(gate, "_git", probe)
    assert gate.reason({"tool_name": "Bash", "tool_input": {"command": "git merge feat"}})


# False blocks the gate still makes because it reads the command as text: a `|` inside quotes splits
# it, and a heredoc body that `git commit -F -` reads is scanned as commands. Seen on 2026-11-14.






MERGE = "gh pr merge 43 --repo o/r && GH_TOKEN=$(gh auth token --user u) gh pr merge 46"








# The shell drops quotes and escapes before it runs a word, so the early exit must look past them.


def load_gate():
    spec = importlib.util.spec_from_file_location("merge_gate", GATE)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def branch_payloads(branch: str):
    for command in (f"git push origin {branch}", f"git update-ref refs/heads/{branch} abc",
                    f"git switch {branch}; git merge feature",
                    f"gh api -X PATCH repos/o/r/git/refs/heads/{branch} -f sha=abc",
                    f"gh api -X PUT repos/o/r/contents/file -f branch={branch}"):
        yield {"tool_name": "Bash", "tool_input": {"command": command}}
    for name in ("push_files", "create_or_update_file", "delete_file"):
        yield {"tool_name": f"mcp__github__{name}", "tool_input": {"branch": branch}}






ORDINARY = ["ls -la", "rg -n 'TODO' src/", "cat README.md | head -5", "npm test -- --watch=false"]
















# Hooks run gitleaks, ruff, mypy and the agent-trailer guard; agents fix findings, not skip them.




# Setting core.hooksPath points git at another hooks directory and so skips every local guard; reading it does not.








# Devin's exec takes an env map beside the command, so the same opt-outs can arrive there.








# Substitutions run their git calls, so they are checked like any other segment, not refused.








