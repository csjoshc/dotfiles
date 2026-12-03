"""merge-gate blocks agent merges, approvals and pushes to protected branches."""

import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from itertools import cycle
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


@pytest.mark.parametrize("cmd", [
    "gh pr merge 55 --squash",
    "cd /repo && export GH_CONFIG_DIR=$HOME/x && gh pr merge 56 --squash --match-head-commit abc",
    "GH_CONFIG_DIR=~/.gh gh pr merge --auto --merge",
    "gh -R example/repo pr merge 7",
    "gh pr review 57 --approve",
    "gh pr review 57 -a -b ok",
    "gh api -X PUT repos/o/r/pulls/5/merge",
    "gh api graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'",
    "gh api graphql -f query='mutation { enablePullRequestAutoMerge(input: {}) { x } }'",
    "git push origin main",
    "git push -q origin HEAD:main",
    "git push origin feat/x:refs/heads/dev",
    "git -C /repo push upstream master",
    "git push origin +main",
])
def test_blocks(cmd: str) -> None:
    assert shell(cmd) == 2
    assert shell(cmd, tool="Bash") == 2


@pytest.mark.parametrize("cmd", [
    "gh pr create --draft --base main --head feat/x",
    "gh pr view 55 --json state",
    "gh pr list --state merged",
    "gh pr review 57 --comment -b 'looks off'",
    "git push -u origin feat/m2-rag-eval",
    "git push origin --delete e2e-rag-eval",
    "git merge origin/main",
    "git log --oneline origin/main",
    "echo 'never run gh pr merge yourself'",
    "rg 'gh pr merge' docs/",
    "git push origin maintenance",
    'git commit -m "note: gh pr merge stays manual, see tools/gh"',
])
def test_allows(cmd: str) -> None:
    assert shell(cmd) == 0


# The shell drops quotes before gh sees its arguments, so a quoted route or subcommand is the same call.
@pytest.mark.parametrize("cmd", [
    "gh api 'repos/o/r/pulls/5/merge' -X PUT",
    'gh api "repos/o/r/pulls/5/merge" -X PUT',
    "gh api 'repos/o/r/merges' -f base=main -f head=feat",
    "gh api -X PATCH 'repos/o/r/git/refs/heads/main' -f sha=abc",
    "g'h' pr merge 5",
    "gh 'pr' merge 5",
    'gh pr "merge" 5',
    "gh pr review 5 '--approve'",
])
def test_quotes_do_not_hide_a_gh_merge_or_approval(cmd: str) -> None:
    assert shell(cmd) == 2, cmd


@pytest.mark.parametrize("cmd", [
    'gh pr review 5 --comment -b "please do not --approve this yet"',
    'gh pr create --title "pr merge notes" --body "see repos/o/r/pulls/5/merge"',
    'gh issue comment 5 --body "gh pr merge stays manual"',
    'gh pr comment 5 -b "run gh api repos/o/r/pulls/5/merge yourself"',
    "gh api 'repos/o/r/pulls/5' --jq .mergeable",
])
def test_quoted_prose_in_a_gh_call_still_passes(cmd: str) -> None:
    # red-first: exempt preservation; reading quoted single words must not start reading quoted prose
    assert shell(cmd) == 0, cmd


# A redirect is not a remote or a refspec: `git push > log 2>&1` is a bare push of the current branch.
@pytest.mark.parametrize("cmd", [
    "git push > push.log 2>&1",
    "git push >push.log 2>&1",
    "git push 2> err.log > out.log",
    "git push &> push.log",
    "git push origin > push.log 2>&1",
    "git push -q >> push.log 2>&1 < /dev/null",
    "git push>push.log 2>&1",
    "git push > 'push log.txt'",
    "git push 2>&1 | tee push.log",
])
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


# One case per spelling, each with the next argument in turn, so both axes stay covered: the
# spelling and the argument meet in the same GH pattern, so every pair was the same regex check
# 165 times and the cross product proved nothing the pairs do not.
GH_BLOCKED = list(zip(GH_SPELLINGS, cycle(GH_MERGING_ARGS)))
GH_READ = list(zip(GH_SPELLINGS, cycle(GH_READING_ARGS)))


@pytest.mark.parametrize("gh,args", GH_BLOCKED, ids=[f"{gh}-{args}" for gh, args in GH_BLOCKED])
def test_gh_in_any_spelling_is_blocked(gh: str, args: str) -> None:
    assert shell(f"{gh} {args}") == 2
    assert shell(f"{gh} {args}", tool="Bash") == 2


@pytest.mark.parametrize("cmd", [
    "cd /repo && /opt/homebrew/bin/gh pr merge 5",
    "GH_CONFIG_DIR=~/.gh /opt/homebrew/bin/gh pr merge --auto --merge",
    "GH_TOKEN=$(gh auth token) /opt/homebrew/bin/gh pr merge 5",
    "sudo /opt/homebrew/bin/gh pr merge 5",
    "env -i /opt/homebrew/bin/gh pr merge 5",
    "command ~/.local/bin/gh pr merge 5",
    "/opt/homebrew/bin/gh --repo o/r pr merge 5",
    "/opt/homebrew/bin/gh pr view 5 && /opt/homebrew/bin/gh pr merge 5",
    "/opt/homebrew/bin/gh pr view 5; /opt/homebrew/bin/gh pr merge 5",
    "echo x | /opt/homebrew/bin/gh pr merge 5",
    "(/opt/homebrew/bin/gh pr merge 5)",
    'bash -c "/opt/homebrew/bin/gh pr merge 5"',
    "sh -c '/opt/homebrew/bin/gh pr merge 5'",
    "sh -c '\"$HOME/.local/bin/gh\" pr merge 5'",
    "echo $(/opt/homebrew/bin/gh pr merge 5)",
    "echo `/opt/homebrew/bin/gh pr merge 5`",
    'echo "$(/opt/homebrew/bin/gh pr merge 5)"',
    'echo "`/opt/homebrew/bin/gh pr merge 5`"',
    "echo 5 | xargs /opt/homebrew/bin/gh pr merge",
    "side-pane.sh stage 'x' && /opt/homebrew/bin/gh pr merge 5",
    "/opt/homebrew/bin/gh api graphql -F query=@- <<'EOF'\n"
    "mutation { mergePullRequest(input: {}) { x } }\nEOF",
])
def test_path_qualified_gh_is_blocked_in_any_command_shape(cmd: str) -> None:
    assert shell(cmd) == 2
    assert shell(cmd, tool="Bash") == 2


@pytest.mark.parametrize("gh,args", GH_READ, ids=[f"{gh}-{args}" for gh, args in GH_READ])
def test_gh_reads_pass_in_any_spelling(gh: str, args: str) -> None:
    assert shell(f"{gh} {args}") == 0
    assert shell(f"{gh} {args}", tool="Bash") == 0


@pytest.mark.parametrize("cmd", [
    "ghc pr merge 5",
    "/usr/bin/ghc pr merge 5",
    "/usr/bin/ghc api graphql -f query='mutation { mergePullRequest(input: {}) { x } }'",
    "gh-foo pr merge 5",
    "/usr/local/bin/gh-foo pr merge 5",
    "/opt/homebrew/bin/gh.sh pr review 5 --approve",
    "~/gh/tool pr merge 5",
    "/opt/gh/bin/tool api -X PUT repos/o/r/pulls/5/merge",
    "echo '/opt/homebrew/bin/gh pr merge 5'",
    'echo "/opt/homebrew/bin/gh pr merge 5"',
    "rg '/opt/homebrew/bin/gh pr merge' docs/",
    "side-pane.sh stage '/opt/homebrew/bin/gh pr merge 5'",
])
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
@pytest.mark.parametrize("tool_input", [{"cwd": ".worktrees/feat"}, {"workdir": ".worktrees/feat"}])
def test_tool_dir_on_a_feature_branch_allows_rebase(checkout: Path, tool_input: dict) -> None:
    # The session sits on main; the command runs in the feat worktree.
    assert in_dir("git rebase main", checkout, tool_input) == 0
    assert in_dir("git rebase main", checkout, {"cwd": str(checkout / ".worktrees/feat")}) == 0


# Work reaches main only through a merged PR on the remote, so every local way of importing
# commits into a checked-out main stays blocked; the owner's decision, 2026-10-27.
@pytest.mark.slow
@pytest.mark.parametrize("cmd", ["git rebase feat", "git merge feat", "git merge --ff-only feat",
                                 "git cherry-pick feat", "git pull origin feat", "git am x.patch",
                                 "git revert HEAD"])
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
@pytest.mark.parametrize("cmd", ["git merge feat", "git merge --ff-only feat", "git pull origin feat", "git pull",
                                 PROSE_ABOUT_A_MERGE])
def test_merge_and_pull_on_main_are_left_to_an_installed_ref_guard(unguarded: Path, guarded: Path, cmd: str) -> None:
    assert in_dir(cmd, unguarded, {}) == 2  # no guard in this repo: the text rule is the only layer
    assert in_dir(cmd, guarded, {}) == 0


@pytest.mark.parametrize("payload", [
    {"tool_name": "Bash", "tool_input": {"command": "git merge feat"}, "cwd": "{repo}"},
    {"tool_name": "exec", "tool_input": {"command": "git merge feat", "workdir": "{repo}"}},
    {"tool_name": "bash", "tool_input": {"command": "git merge feat", "cwd": "{repo}"}},
    {"tool_name": "write_to_process", "tool_input": {"text_input": "git merge feat", "bytes_input": "<CR>"},
     "cwd": "{repo}"},
], ids=["claude-bash", "codex-devin-exec-workdir", "omp-bash-cwd", "devin-typed"])
def test_every_harness_payload_reaches_the_installed_ref_guard(guarded: Path, payload: dict) -> None:
    assert run(json.loads(json.dumps(payload).replace("{repo}", str(guarded)))) == 0


@pytest.mark.parametrize("cmd", [
    "git rebase feat", "git cherry-pick feat", "git am x.patch", "git revert HEAD",  # no hook before the tree changes
    "git push origin main", "git update-ref refs/heads/main HEAD", "git branch -f main feat",
    "git checkout -B main feat",
    "git -c core.hooksPath=/dev/null merge feat", "git merge --no-verify feat",
])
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
@pytest.mark.xfail(strict=True, reason="needs the gate to read parsed commands, not the command string")
@pytest.mark.parametrize("cmd", [
    "rg -n 'gh pr merge|git push|git merge' notes.md | head -5",
    PROSE_ABOUT_A_MERGE,
], ids=["quoted-search-pattern", "commit-message-prose"])
def test_text_that_only_names_a_guarded_command_passes_without_a_ref_guard(unguarded: Path, cmd: str) -> None:
    # red-first: exempt; pins known false blocks until the gate can tell a command from its data
    assert in_dir(cmd, unguarded, {}) == 0


def test_github_mcp_merge_and_approve_are_blocked() -> None:
    assert run({"tool_name": "mcp__github__merge_pull_request", "tool_input": {}}) == 2
    # Codex 0.163 namespaces MCP tools as mcp__<server>__<tool>; verified live.
    assert run({"tool_name": "mcp__ghstub__merge_pull_request", "tool_input": {"pull_number": 1}}) == 2
    assert run({"tool_name": "mcp__ghstub__get_pull_request", "tool_input": {"pull_number": 1}}) == 0
    assert run({"tool_name": "mcp__github__pull_request_review_write", "tool_input": {"event": "APPROVE"}}) == 2
    assert run({"tool_name": "mcp_call_tool", "tool_input": {
        "server_name": "github", "tool_name": "merge_pull_request"}}) == 2
    assert run({"tool_name": "mcp_call_tool", "tool_input": {
        "server_name": "github", "tool_name": "pull_request_review_write",
        "arguments": {"method": "submit_pending", "event": "APPROVE"}}}) == 2
    assert run({"tool_name": "mcp_call_tool", "tool_input": {
        "server_name": "github", "tool_name": "get_pull_request"}}) == 0
    assert run({"tool_name": "mcp_call_tool", "tool_input": {
        "server_name": "github", "tool_name": "pull_request_review_write",
        "arguments": {"event": "COMMENT"}}}) == 0


def test_merge_block_points_to_staging_and_explains_safe_post_merge_cleanup() -> None:
    code, err = call(json.dumps({"tool_name": "exec", "tool_input": {"command": "gh pr merge 55 --squash"}}))
    assert code == 2
    assert "side-pane.sh stage" in err
    assert "After the user reports success" in err
    assert "merged into the repository's current default branch" in err
    assert "If it landed in an intermediate branch" in err
    assert "clean, unlocked worktrees" in err
    assert "Never delete remote branches" in err


MERGE = "gh pr merge 43 --repo o/r && GH_TOKEN=$(gh auth token --user u) gh pr merge 46"


@pytest.mark.parametrize("cmd", [
    f"~/.skills/shared/scripts/side-pane.sh stage '{MERGE}'",
    f"/Users/u/.skills/shared/scripts/side-pane.sh stage '{MERGE}'",
    f"  side-pane.sh stage '{MERGE}'  ",
    "side-pane.sh stage 'gh pr merge 45 --repo o/r && git -C ~/.skills pull --ff-only'",
    "side-pane.sh stage 'cd /repo' 'gh pr merge 45 --repo o/r' 'git -C /repo pull --ff-only'",
])
def test_lone_stage_call_is_allowed(cmd: str) -> None:
    assert shell(cmd) == 0
    assert shell(cmd, tool="Bash") == 0


@pytest.mark.parametrize("cmd", [
    f"side-pane.sh stage '{MERGE}' && gh pr merge 1",
    "side-pane.sh stage 'cd /repo' 'gh pr merge 1' && gh pr merge 1",
    f"gh pr merge 1; side-pane.sh stage '{MERGE}'",
    f"cd /repo && side-pane.sh stage '{MERGE}' | sh",
    'side-pane.sh stage "$(gh pr merge 1)"',
    f"bash -c \"side-pane.sh stage '{MERGE}'\"",
    "$(gh pr merge 1)/side-pane.sh stage 'x'",
    "side-pane.sh run 'gh pr merge 1'",
    'echo "$(gh pr merge 1)"',
    'echo "`gh pr merge 1`"',
])
def test_stage_lookalikes_still_block(cmd: str) -> None:
    assert shell(cmd) == 2


def test_side_pane_refuses_to_stage_a_newline() -> None:
    # A typed newline is an Enter: the staged command would run without the user.
    side_pane = Path(__file__).parents[1] / "shared/scripts/side-pane.sh"
    proc = subprocess.run([str(side_pane), "stage", "gh pr merge 1\n"], capture_output=True,
                          text=True, check=False, env={**ENV, "WEZTERM_PANE": "", "TMUX": ""})
    assert proc.returncode == 2 and "single line" in proc.stderr


# The shell drops quotes and escapes before it runs a word, so the early exit must look past them.
@pytest.mark.parametrize("cmd", ["g'i't push origin main", 'gi\\t push origin main',
                                 '"g"it push origin main', 'g""it push origin main'])
def test_quote_split_git_still_blocks(cmd: str) -> None:
    assert shell(cmd, tool="Bash") == 2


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


@pytest.mark.pure
def test_protected_branches_across_gate_entrypoints(monkeypatch):
    gate = load_gate()
    monkeypatch.setattr(gate, "_git", lambda *_args: "")
    for branch in ("main", "master", "dev", "trunk", "mainly", "feature"):
        for payload in branch_payloads(branch):
            assert bool(gate.reason(payload)) == (branch in {"main", "master", "dev"}), payload


@pytest.mark.pure
def test_every_guard_protects_the_same_branches():
    # Each guard spells the set out so one pull updates them together; this keeps the copies equal.
    root = GATE.parents[2]
    spellings = {
        "bin/guard/protect-branches.sh": r"^\s*(refs/heads/\S+)\) ;;$",
        "bin/guard/protect-refs.sh": r'^protected\(\) \{ case "\$1" in ([\w|]+)\)',
        "git/template/hooks/reference-transaction": r"refs/heads/\(([\w|]+)\)\$",
        "skills/hooks/merge-gate.py": r"^PROTECTED = \{(.+)\}$",
    }
    sets = {}
    for path, pattern in spellings.items():
        found = re.search(pattern, (root / path).read_text(), re.M)
        assert found, f"{path}: protected-branch set not found"
        sets[path] = set(re.findall(r"\w+", found.group(1))) - {"refs", "heads"}
    rest = re.findall(r"\(\?:(main\|[\w|]+)\)", GATE.read_text())
    assert len(rest) == 2, rest
    sets.update({f"merge-gate.py REST route {i}": set(names.split("|")) for i, names in enumerate(rest)})
    assert all(names == {"main", "master", "dev"} for names in sets.values()), sets


ORDINARY = ["ls -la", "rg -n 'TODO' src/", "cat README.md | head -5", "npm test -- --watch=false"]


@pytest.mark.pure
@pytest.mark.parametrize("cmd", ORDINARY)
def test_ordinary_commands_exit_before_any_rule(cmd: str, monkeypatch: pytest.MonkeyPatch) -> None:
    gate = load_gate()

    def unreachable(*_args: object) -> None:
        raise AssertionError("a rule ran for a command no rule can match")

    for name in ("without_data_heredocs", "git_commands", "_git"):
        monkeypatch.setattr(gate, name, unreachable)
    assert gate.reason({"tool_name": "Bash", "tool_input": {"command": cmd}}) is None


@pytest.mark.parametrize("payload", [
    {"tool_name": "Bash", "tool_input": {"command": ORDINARY[0]}},
    {"tool_name": "Read", "tool_input": {"file_path": "README.md"}},
    {"tool_name": "mcp__github__get_pull_request", "tool_input": {"pull_number": 1}},
])
def test_ordinary_calls_never_load_the_git_probe(payload: dict) -> None:
    # subprocess is the gate's costliest import, and only a git probe needs it.
    proc = subprocess.run([sys.executable, "-X", "importtime", str(GATE)], input=json.dumps(payload),
                          capture_output=True, text=True, check=False, cwd="/", env=ENV)
    assert proc.returncode == 0
    assert not re.search(r"\|\s+subprocess$", proc.stderr, re.MULTILINE)


def test_unparseable_input_does_not_block() -> None:
    assert call("not json")[0] == 0


@pytest.mark.parametrize("cmd", ["git switch -c topic", "git switch feat", "git checkout feat",
                                 "git checkout -b topic", "git checkout --detach",
                                 "git -C {repo} switch feat", "git switch -C topic"])
def test_primary_checkout_cannot_leave_main(checkout: Path, cmd: str) -> None:
    assert in_dir(cmd.format(repo=checkout), checkout, {}) == 2


@pytest.mark.parametrize("cmd", ["git switch main", "git checkout main", "git checkout -- f",
                                 "git checkout main -- f", "git checkout somefile.txt",
                                 "git worktree add -b topic .worktrees/topic",
                                 "git status", "git branch topic"])
def test_primary_checkout_allows_staying_on_main(checkout: Path, cmd: str) -> None:
    assert in_dir(cmd, checkout, {}) == 0


@pytest.mark.parametrize("cmd", ["git switch -c topic", "git checkout main", "git switch main",
                                 "git checkout -b topic2"])
def test_linked_worktree_switches_freely(checkout: Path, cmd: str) -> None:
    assert in_dir(cmd, checkout / ".worktrees/feat", {}) == 0
    assert in_dir(cmd, checkout, {"cwd": ".worktrees/feat"}) == 0


@pytest.mark.parametrize("cmd", ["git add -f .agent-local/plan.md", "git add --force .plan",
                                 "git add -fA .handoff/x.md", "git add -f sub/.agent-local/m.md"])
def test_force_adding_planning_files_is_blocked(cmd: str) -> None:
    assert shell(cmd, tool="Bash") == 2


# Hooks run gitleaks, ruff, mypy and the agent-trailer guard; agents fix findings, not skip them.
@pytest.mark.parametrize("cmd", [
    "git commit --no-verify -m x", "git commit -n -m x", "git commit -nm x", "git commit -anm x",
    "git commit --no-veri -m x", "git commit --amend --no-edit -n",
    "git push --no-verify origin feat/x", "git merge --no-verify feat", "git rebase --no-verify main",
    "SKIP=ruff,mypy git commit -m x", "env SKIP=gitleaks git commit -m x",
    "git -C /repo commit -n -m x", "bash -c 'git commit --no-verify -m x'",
])
def test_skipping_git_hooks_is_blocked(cmd: str) -> None:
    proc = subprocess.run([sys.executable, str(GATE)], capture_output=True, text=True, check=False,
                          input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}),
                          cwd="/", env=ENV)
    assert proc.returncode == 2, cmd
    assert "hook" in proc.stderr


@pytest.mark.parametrize("cmd", [
    "git commit -m 'skip with --no-verify'", "git commit -uno -m x", "git commit -m x -- -n",
    "git push -n origin feat/x", "git merge -n feat", "git merge --no-verify-signatures feat",
    "git log -n 5", "SKIP= git commit -m x", "rg -- --no-verify docs/",
])
def test_hook_lookalikes_pass(cmd: str) -> None:
    # red-first: exempt; false-positive guards for the new check, so they pass before it too.
    assert shell(cmd, tool="Bash") == 0, cmd


# Setting core.hooksPath points git at another hooks directory and so skips every local guard; reading it does not.
@pytest.mark.parametrize("cmd", [
    "git config core.hooksPath", "git config get core.hooksPath",
    "git config --show-origin core.hooksPath", "git config --show-scope core.hooksPath",
    "git config --local core.hooksPath", "git config -f .git/config core.hooksPath",
    "git config --type=path core.hooksPath", "git config --type path core.hooksPath",
    "git -C /repo config --show-origin core.hooksPath",
    "ls .git/hooks | rg -v sample; git config core.hooksPath",
])
def test_reading_hooks_path_is_allowed(cmd: str) -> None:
    assert shell(cmd) == 0, cmd


@pytest.mark.parametrize("cmd", [
    "git config --get core.hooksPath", "git config --get-all core.hooksPath",
    "git config --default none --get core.hooksPath", "git config --list", "git config get user.name",
])
def test_hooks_path_reads_that_always_passed_still_pass(cmd: str) -> None:
    # red-first: exempt preservation; these read flags were allowed before the bare read was
    assert shell(cmd) == 0, cmd


@pytest.mark.parametrize("cmd", [
    "git config core.hooksPath /dev/null", "git config --global core.hooksPath ~/hooks",
    "git config --local core.hooksPath .husky", "git config -f .git/config core.hooksPath /dev/null",
    "git config --add core.hooksPath /dev/null", "git config --replace-all core.hooksPath /dev/null",
    "git config --unset core.hooksPath", "git config --unset-all core.hooksPath",
    "git config set core.hooksPath /dev/null", "git config unset core.hooksPath",
    "git config --show-origin core.hooksPath /dev/null",
    "git -c core.hooksPath=/dev/null commit -m x",
    "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null git commit -m x",
])
def test_setting_hooks_path_is_blocked(cmd: str) -> None:
    # red-first: exempt preservation; allowing reads must not let a write through
    assert shell(cmd) == 2, cmd


def test_a_write_option_beside_a_read_option_is_a_write() -> None:
    assert shell("git config --get --add core.hooksPath /dev/null") == 2


# Devin's exec takes an env map beside the command, so the same opt-outs can arrive there.
@pytest.mark.parametrize("env", [
    {"SKIP": "ruff,mypy"},
    {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": "/dev/null"},
    {"GIT_CONFIG_PARAMETERS": "'core.hooksPath'='/dev/null'"},
])
def test_hook_opt_outs_in_exec_env_are_blocked(env: dict) -> None:
    assert run({"tool_name": "exec", "tool_input": {"command": "git commit -m x", "env": env}}) == 2


@pytest.mark.parametrize("command,env", [
    ("git commit -m x", {"SKIP": ""}),
    ("git commit -m x", {"NODE_ENV": "test"}),
    ("git commit -m x", {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.excludesFile",
                         "GIT_CONFIG_VALUE_0": "/tmp/x"}),
    ("npm test", {"SKIP": "ruff"}),
])
def test_harmless_exec_env_passes(command: str, env: dict) -> None:
    # red-first: exempt; false-positive guards for the env check, so they pass before it too.
    assert run({"tool_name": "exec", "tool_input": {"command": command, "env": env}}) == 0


@pytest.mark.pure
def test_a_gate_bug_blocks_instead_of_allowing(monkeypatch: pytest.MonkeyPatch,
                                               capsys: pytest.CaptureFixture[str]) -> None:
    gate = load_gate()

    def broken(_payload: dict) -> None:
        raise TypeError("boom")

    monkeypatch.setattr(gate, "reason", broken)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool_name": "Bash",
                                                               "tool_input": {"command": "git status"}})))
    assert gate.main() == 2
    assert "BLOCKED [merge-gate]" in capsys.readouterr().err


@pytest.mark.parametrize("cmd", ["git add .agent-local/x.md", "git add -f src/app.py",
                                 "git add -A", "git add -f docs/agent-local-notes.md",
                                 "git add -f planning.md", "git status --ignored"])
def test_normal_adds_pass(cmd: str) -> None:
    assert shell(cmd, tool="Bash") == 0


# Substitutions run their git calls, so they are checked like any other segment, not refused.
@pytest.mark.parametrize("cmd", [
    "echo $(git push origin main)",
    "echo `git push origin main`",
    "cat <(git push origin main)",
    "echo $(echo $(git push origin main))",
    'echo "$(git push origin main)"',
    'echo "`git push origin main`"',
    "(cd /repo && git push origin main)",
])
def test_git_inside_substitutions_is_checked(cmd: str) -> None:
    assert shell(cmd, tool="Bash") == 2


def test_merge_inside_quoted_substitution_on_main_blocks(checkout: Path) -> None:
    assert in_dir('echo "$(git merge feat)"', checkout, {}) == 2


@pytest.mark.parametrize("cmd", [
    'cd "$(git rev-parse --show-toplevel)"',
    "GH_TOKEN=$(gh auth token) gh pr view 1",
    "git log $(git merge-base HEAD main)..HEAD",
])
def test_harmless_substitutions_pass(cmd: str) -> None:
    assert shell(cmd, tool="Bash") == 0


@pytest.mark.parametrize("cmd", [
    "cat > cases.tsv <<'EOF'\nforce\tgit push -f\nmain\tgit push origin main\nEOF",
    'cat > cases.tsv <<"EOF"\ngit push -f\nEOF',
    "cat > cases.tsv <<-'EOF'\n\tgit push -f\n\tEOF",
    "cat > a <<'A' && cat > b <<'B'\ngit push -f\nA\ngit push origin main\nB\necho done",
])
def test_quoted_heredoc_body_is_data(cmd: str) -> None:
    assert shell(cmd, tool="Bash") == 0


@pytest.mark.parametrize("cmd", [
    "cat > f <<'EOF' && git push origin main\nx\nEOF",  # the opener's own line still runs
    "cat > f <<'EOF'\nx\nEOF\ngit push origin main",  # so does everything after the body
    "cat > f <<EOF\ngit push origin main\nEOF",  # unquoted bodies expand $(...): still scanned
    "bash <<'EOF'\ngit push origin main\nEOF",  # a body fed to a shell runs
    "sudo /bin/sh -s <<'EOF'\ngit push origin main\nEOF",
    "cat <<'EOF' | sh\ngit push origin main\nEOF",
    "echo \"<<'X'\"\ngit push origin main\nX",  # a quoted opener is no heredoc
    "cat <<<'x'\ngit push origin main\nx",  # nor is a here-string
    "gh api graphql -F query=@- <<'EOF'\nmutation { mergePullRequest(input: {}) { x } }\nEOF",
    # Any reader but a plain cat or tee may run the body.
    "sudo -s <<'EOF'\ngit push origin main\nEOF",
    "$SHELL <<'EOF'\ngit push origin main\nEOF",
    "pwsh -Command - <<'EOF'\ngit push origin main\nEOF",
    "\"bash\" <<'EOF'\ngit push origin main\nEOF",
    "sh -s \\\ncat <<'EOF'\ngit push origin main\nEOF",
    # So may a pipe or substitution anywhere in the command.
    "cat <<'EOF' | /bin/sh\ngit push origin main\nEOF",
    "cat <<'EOF' | sudo dash\ngit push origin main\nEOF",
    "cat <<'EOF' |\ngit push origin main\nEOF\nsh",
    "while true; do\ncat <<'EOF'\ngit push origin main\nEOF\nbreak; done | dash",
    "bash <(cat <<'EOF'\ngit push origin main\nEOF\n)",
    "tee >(sh) <<'EOF'\ngit push origin main\nEOF",
    # An opener bash never sees: after # or \, or inside quotes bash pairs differently.
    "# then cat <<'EOF'\ngit push origin main",
    "cat # <<'X'\ngit push origin main",
    "echo \\<<'X'\ngit push origin main",
    "echo $'\\' x\ncat <<'Y'\n'; git push origin main\nY",
    "cat \"${x:-\"<<'Y'\"}\"\ngit push origin main\nY",
])
def test_heredoc_lookalikes_still_block(cmd: str) -> None:
    assert shell(cmd, tool="Bash") == 2
