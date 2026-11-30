"""git/tidy.py in-process: the decision table, the parsers, the filesystem checks and act().

Nothing here starts a process; tidy_git_test.py runs the same code against real git.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "git"))
import tidy  # noqa: E402

pytestmark = pytest.mark.pure

PRIMARY = "/r/repo"
NOW = 100_000
MAIN = tidy.Branch("main", head="h-main", upstream="origin/main", remote=True, worktree=PRIMARY, ancestor=True)


def pushed(name, **kw):
    """A branch pushed with -u, checked out in /r/wt-<name> unless worktree says otherwise."""
    return tidy.Branch(**{"name": name, "head": f"h-{name}", "upstream": f"origin/{name}", "remote": True,
                          "worktree": f"/r/wt-{name}", **kw})


def facts(*branches, cwds=(PRIMARY,), detached=(), **kw):
    """Facts for a primary on main plus a worktree per branch that names one."""
    worktrees = [tidy.Worktree(PRIMARY, "main")] + [tidy.Worktree(b.worktree, b.name) for b in branches if b.worktree]
    worktrees += [tidy.Worktree(p) for p in detached]
    return tidy.Facts(**{"primary": PRIMARY, "base": "origin/main", "base_exists": True, "now": NOW, "fresh": 600,
                         "cwds": cwds, "worktrees": tuple(worktrees),
                         "branches": {b.name: b for b in (MAIN, *branches)}, **kw})


def lines(f, evidence=None):
    return [s.line if isinstance(s, tidy.Keep) else s for s in tidy.plan(f, evidence or {})]


# The decision table, one row per reason a worktree goes or stays.

@pytest.mark.parametrize("branch, evidence", [
    pytest.param(pushed("a", ancestor=True), {}, id="every commit in base"),
    pytest.param(pushed("a"), {"a": tidy.Evidence(patches_in_base=True)}, id="squash of one commit"),
    pytest.param(pushed("a"), {"a": tidy.Evidence(in_merged_pr=True)}, id="merged PR holds the tip"),
    # Pushed without -u, so no branch.<name>.remote: the work is in base all the same.
    pytest.param(pushed("a", remote=False, upstream=""), {"a": tidy.Evidence(in_merged_pr=True)},
                 id="never pushed from here, merged PR holds the tip"),
    pytest.param(pushed("a", remote=False, upstream=""), {"a": tidy.Evidence(patches_in_base=True)},
                 id="never pushed from here, base has the patch"),
])
def test_a_merged_worktree_goes_with_its_branch(branch, evidence):
    assert lines(facts(branch), evidence) == [tidy.Drop("/r/wt-a", "a", "h-a")]


@pytest.mark.parametrize("branch, f, why", [
    pytest.param(pushed("a"), {}, "a not merged into origin/main", id="pushed, not merged"),
    pytest.param(pushed("a"), {"cwds": ("/r/wt-a/sub",)}, "you are in it (this shell or a parent process)",
                 id="a caller is in it"),
    pytest.param(pushed("a", ancestor=True), {"others": (tidy.Process(7, 1, "claude", "/r/wt-a/sub"),)},
                 "in use by claude (pid 7)", id="another process is in it"),
    pytest.param(pushed("a", ancestor=True, worktree="/h/.treehouse/1/repo"), {},
                 "treehouse worktree, use treehouse prune", id="treehouse slot"),
    pytest.param(pushed("a", ancestor=True), {"dirty": frozenset({"/r/wt-a"})}, "uncommitted work", id="dirty"),
    pytest.param(pushed("a", ancestor=True, committed=NOW - 599), {}, "committed in the last 10 min",
                 id="fresh commit"),
    pytest.param(pushed("a", ancestor=True), {"durable": {"/r/wt-a": ("handoff/", "memory.md")}},
                 f".agent-local has handoff/, memory.md; move them to {PRIMARY}/.agent-local or delete them",
                 id="durable agent state"),
    # mv of a real notes/ onto the primary's link fails; its files belong in the vault the link reaches.
    pytest.param(pushed("a", ancestor=True), {"durable": {"/r/wt-a": ("handoff/", "notes/")}},
                 f".agent-local has handoff/, notes/; move handoff/ to {PRIMARY}/.agent-local"
                 " and merge notes/ into the vault or delete them", id="durable notes copy"),
    pytest.param(pushed("a", ancestor=True), {"durable": {"/r/wt-a": ("notes/",)}},
                 ".agent-local has notes/; merge notes/ into the vault or delete them", id="notes copy alone"),
    # treehouse prune --yes deletes the slot with whatever it holds.
    pytest.param(pushed("a", ancestor=True, worktree="/h/.treehouse/1/repo"),
                 {"durable": {"/h/.treehouse/1/repo": ("handoff/",)}},
                 "treehouse worktree, use treehouse prune; .agent-local has handoff/; move them to"
                 f" {PRIMARY}/.agent-local first", id="treehouse slot with durable state"),
    pytest.param(pushed("a", ancestor=True, remote=False, upstream=""), {}, "never pushed", id="never pushed"),
    pytest.param(pushed("a", remote=False, upstream=""), {}, "never pushed", id="never pushed, commits not in base"),
    pytest.param(pushed("a", ancestor=True, upstream="origin/main"), {}, "never pushed", id="cut from base"),
    pytest.param(pushed("a", ancestor=True), {"base_exists": False}, "a not merged into origin/main",
                 id="no base at all"),
])
def test_a_kept_worktree_says_why(branch, f, why):
    assert lines(facts(branch, **f)) == [f"keep {branch.worktree}: {why}"]


def test_a_branch_with_no_commits_of_its_own_is_not_merged_whatever_its_tip_reads():
    """A session cut from base sits at a commit some merged PR contains; only a push says it is done."""
    fresh = pushed("a", ancestor=True, remote=False, upstream="")
    assert lines(facts(fresh), {"a": tidy.Evidence(in_merged_pr=True, patches_in_base=True)}) == [
        "keep /r/wt-a: never pushed"]


def test_a_worktree_holding_another_is_kept():
    f = facts(pushed("a", ancestor=True), detached=("/r/wt-a/.worktrees/b",))
    assert lines(f) == ["keep /r/wt-a: worktree /r/wt-a/.worktrees/b is inside it",
                        "keep /r/wt-a/.worktrees/b: detached HEAD, check by hand"]


def test_a_worktree_on_a_branch_with_no_commits_is_kept():
    f = facts(detached=())
    f = tidy.Facts(**{**f.__dict__, "worktrees": (*f.worktrees, tidy.Worktree("/r/wt-new", "new"))})
    assert lines(f) == ["keep /r/wt-new: new has no commits yet, check by hand"]


def test_a_detached_worktree_is_kept():
    assert lines(facts(detached=("/r/wt-d",))) == ["keep /r/wt-d: detached HEAD, check by hand"]


def test_a_fresh_commit_whose_remote_branch_is_gone_goes():
    assert lines(facts(pushed("a", ancestor=True, committed=NOW, gone=True))) == [tidy.Drop("/r/wt-a", "a", "h-a")]


def test_a_cwd_beside_the_worktree_is_not_in_it():
    f = facts(pushed("a", ancestor=True), cwds=("/r/wt-ab", "/r"), others=(tidy.Process(7, 1, "claude", "/r/wt-ab"),))
    assert lines(f) == [tidy.Drop("/r/wt-a", "a", "h-a")]


def test_the_first_reason_wins():
    f = facts(pushed("a", ancestor=True, committed=NOW), cwds=("/r/wt-a",), dirty=frozenset({"/r/wt-a"}),
              others=(tidy.Process(7, 1, "claude", "/r/wt-a"),))
    assert lines(f) == ["keep /r/wt-a: you are in it (this shell or a parent process)"]


def test_branches_checked_out_nowhere_go_when_merged_and_say_why_otherwise():
    f = facts(pushed("old", ancestor=True, worktree=""), pushed("open", worktree=""),
              pushed("local", worktree="", remote=False, upstream=""),
              stashes=("stash stash@{0} (2 hours ago): On main: parked",))
    assert lines(f) == [tidy.Drop("", "old", "h-old"), "keep branch open: not merged into origin/main",
                        "keep branch local: never pushed", "keep stash stash@{0} (2 hours ago): On main: parked"]


def test_only_branches_the_merge_check_decides_need_cherry_or_gh():
    f = facts(pushed("held"), pushed("plain"), pushed("done", ancestor=True), pushed("loose", worktree=""),
              pushed("local", remote=False, upstream=""), dirty=frozenset({"/r/wt-held"}))
    assert tidy.merge_candidates(f) == ["plain", "local", "loose"]
    assert tidy.merge_candidates(facts(pushed("plain"), base_exists=False)) == []


def test_ancestors_stop_before_init():
    assert tidy.ancestors(40, {40: 30, 30: 20, 20: 1}.get) == [40, 30, 20]


def test_tidy_and_its_parents_are_the_caller_and_every_other_process_is_another():
    procs = {p.pid: p for p in (
        tidy.Process(1, 0, "launchd", "/"), tidy.Process(20, 1, "claude", "/r/wt-a"),
        tidy.Process(30, 20, "zsh", "/r/wt-a/sub"), tidy.Process(41, 30, "python3", PRIMARY),
        tidy.Process(50, 1, "claude", "/r/wt-b"), tidy.Process(9, 1, "sshd", ""))}
    assert tidy.split_cwds(procs, 41, PRIMARY) == ((PRIMARY, PRIMARY, "/r/wt-a/sub", "/r/wt-a"),
                                                   (procs[1], procs[9], procs[50]))
    assert tidy.split_cwds({}, 41, PRIMARY) == ((PRIMARY,), ())  # no process table: the cwd still counts


# Parsers, on git's real output formats.

def test_parse_worktrees_reads_paths_and_branches():
    porcelain = ("worktree /r/repo\nHEAD 1\nbranch refs/heads/main\n\n"
                 "worktree /r/wt-d\nHEAD 2\ndetached\n\n"
                 "worktree /r/wt-a\nHEAD 3\nbranch refs/heads/feat/a\nlocked\nprunable gitdir file points nowhere\n\n")
    assert tidy.parse_worktrees(porcelain) == (
        tidy.Worktree("/r/repo", "main"), tidy.Worktree("/r/wt-d"), tidy.Worktree("/r/wt-a", "feat/a"))


def test_parse_branches_reads_each_field():
    refs = "a\x00h1\x00origin/a\x00[gone]\x00100\x00/r/wt-a\nb.c\x00h2\x00\x00\x00200\x00\n"
    remotes = tidy.parse_remotes("branch.a.remote\norigin\0branch.b.c.remote\norigin\0")
    assert tidy.parse_branches(refs, remotes, {"b.c"}) == {
        "a": tidy.Branch("a", "h1", "origin/a", True, 100, "/r/wt-a", True, False),
        "b.c": tidy.Branch("b.c", "h2", "", False, 200, "", True, True),
    }


@pytest.mark.parametrize("out, in_base", [("", True), ("- 1\n- 2\n", True), ("- 1\n+ 2\n", False)])
def test_parse_cherry(out, in_base):
    assert tidy.parse_cherry(out) is in_base


def test_parse_lsof_reads_each_process():
    out = "p1\nR0\nclaunchd\nfcwd\nn/\np58402\nR58401\ncclaude\nfcwd\nn/r/wt-a\n"
    assert tidy.parse_lsof(out) == [tidy.Process(1, 0, "launchd", "/"), tidy.Process(58402, 58401, "claude", "/r/wt-a")]


def test_parse_proc_stat_takes_the_command_between_the_outer_parentheses():
    assert tidy.parse_proc_stat("7 (a b) c) S 3 7 7 0\n", "/r/wt-a") == tidy.Process(7, 3, "a b) c", "/r/wt-a")


# The filesystem, act() and main(), with git stubbed.

def test_durable_entries_count_regular_files_only(tmp_path):
    for name in ("handoff/h.md", "memory.md", "notes/n.md", "plan/topic/PLAN.md", "tickets/001-x.md"):
        (tmp_path / "full/.agent-local" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "full/.agent-local" / name).write_text("state")
    links = tmp_path / "links/.agent-local"
    (links / "handoff").mkdir(parents=True)
    (links / "handoff/h.md").symlink_to(tmp_path / "full/.agent-local/handoff/h.md")
    (links / "notes").symlink_to(tmp_path / "full/.agent-local/notes")
    (links / "memory.md").symlink_to(tmp_path / "full/.agent-local/memory.md")
    (links / "plan/empty").mkdir(parents=True)
    (links / "logs").mkdir()
    (links / "logs/run.log").write_text("scratch")
    assert tidy.durable_entries(str(tmp_path / "full")) == tidy.DURABLE
    assert tidy.durable_entries(str(tmp_path / "links")) == ()
    assert tidy.durable_entries(str(tmp_path / "none")) == ()


def test_a_seeded_notes_file_is_not_a_notes_copy(tmp_path):
    # treehouse writes .agent-local/notes as a file naming the vault; only a real directory is a copy.
    (tmp_path / ".agent-local").mkdir()
    (tmp_path / ".agent-local/notes").write_text("/vault/repo\n")
    assert tidy.durable_entries(str(tmp_path)) == ()


def test_a_file_at_another_folder_entry_is_still_held(tmp_path):
    # Only the seeded notes file is exempt; a regular file named handoff, plan or tickets is state.
    (tmp_path / ".agent-local").mkdir()
    for name in ("handoff", "plan", "tickets"):
        (tmp_path / ".agent-local" / name).write_text("state")
    assert tidy.durable_entries(str(tmp_path)) == ("handoff/", "plan/", "tickets/")


def test_an_agent_local_that_is_a_link_holds_nothing(tmp_path):
    (tmp_path / "primary/.agent-local/handoff").mkdir(parents=True)
    (tmp_path / "primary/.agent-local/handoff/h.md").write_text("state")
    (tmp_path / "wt").mkdir()
    (tmp_path / "wt/.agent-local").symlink_to(tmp_path / "primary/.agent-local")
    assert tidy.durable_entries(str(tmp_path / "wt")) == ()


def test_a_toq_alone_is_not_durable(tmp_path):
    (tmp_path / ".agent-local/tickets/tdd").mkdir(parents=True)
    (tmp_path / ".agent-local/tickets/tdd/toq-T-1.yaml").write_text("scratch")
    assert tidy.durable_entries(str(tmp_path)) == ()


def test_a_ticket_beside_a_toq_stays_durable(tmp_path):
    # red-first: exempt preservation; skipping the TOQs must not drop a real ticket beside them
    (tmp_path / ".agent-local/tickets/tdd").mkdir(parents=True)
    (tmp_path / ".agent-local/tickets/tdd/toq-T-1.yaml").write_text("scratch")
    (tmp_path / ".agent-local/tickets/T-1.md").write_text("state")
    assert tidy.durable_entries(str(tmp_path)) == ("tickets/",)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 directory")
def test_an_unreadable_durable_entry_counts_as_held(tmp_path):
    locked = tmp_path / ".agent-local/handoff"
    locked.mkdir(parents=True)
    locked.chmod(0)
    try:
        assert tidy.durable_entries(str(tmp_path)) == ("handoff/",)
    finally:
        locked.chmod(0o755)


def fake_git(calls, head="h-a", rc=0):
    """git that records its arguments: rev-parse prints head, anything else exits rc."""
    def git(*args, **kw):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0 if args[0] == "rev-parse" else rc, stdout=head + "\n")
    return git


def test_act_removes_a_worktree_then_its_branch(monkeypatch, capsys, tmp_path):
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(tidy, "git", fake_git(calls))
    assert tidy.act([tidy.Drop(str(tmp_path), "a", "h-a"), tidy.Drop("", "b", "h-b")], dry=False) is True
    assert calls == [("rev-parse", "-q", "--verify", "refs/heads/a"), ("worktree", "remove", str(tmp_path)),
                     ("branch", "-q", "-D", "a"), ("branch", "-q", "-D", "b")]
    assert capsys.readouterr().out.splitlines() == [
        f"removed worktree {tmp_path}", "removed branch a", "removed branch b"]


@pytest.mark.parametrize("head, handoff", [("h-new", False), ("h-a", True)], ids=["new commit", "new handoff"])
def test_act_keeps_a_worktree_that_changed_after_the_plan(monkeypatch, capsys, tmp_path, head, handoff):
    if handoff:
        (tmp_path / ".agent-local/handoff").mkdir(parents=True)
        (tmp_path / ".agent-local/handoff/h.md").write_text("state")
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(tidy, "git", fake_git(calls, head=head))
    assert tidy.act([tidy.Drop(str(tmp_path), "a", "h-a")], dry=False) is True
    assert [c[0] for c in calls] == ["rev-parse"]
    assert capsys.readouterr().out == f"keep {tmp_path}: changed while tidy ran; run it again\n"


def test_a_worktree_git_will_not_remove_keeps_its_branch_and_fails_the_run(monkeypatch, capsys, tmp_path):
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(tidy, "git", fake_git(calls, rc=1))
    assert tidy.act([tidy.Drop(str(tmp_path), "a", "h-a")], dry=False) is False
    assert [c[0] for c in calls] == ["rev-parse", "worktree"] and capsys.readouterr().out == ""


def test_a_dry_run_calls_no_git(monkeypatch, capsys):
    monkeypatch.setattr(tidy, "git", lambda *a, **k: pytest.fail(f"git {a} in a dry run"))
    tidy.act([tidy.Drop("/r/wt-a", "a", "h-a"), tidy.Drop("", "b", "h-b"), tidy.Keep("keep x")], dry=True)
    assert capsys.readouterr().out.splitlines() == [
        "would remove worktree /r/wt-a", "would remove branch a", "would remove branch b", "keep x"]


def test_dash_n_gathers_dry_and_writes_nothing(monkeypatch, capsys):
    seen: dict[str, bool] = {}
    monkeypatch.setattr(tidy, "gather", lambda dry, fresh: seen.update(dry=dry, fresh=fresh) or facts(
        pushed("a", ancestor=True)))
    monkeypatch.setattr(tidy, "gather_evidence", lambda f: {})
    monkeypatch.setattr(tidy, "git", lambda *a, **k: pytest.fail(f"git {a} in a dry run"))
    monkeypatch.setenv("GIT_TIDY_FRESH_SECS", "60")
    assert tidy.main(["git-tidy", "-n"]) == 0
    assert seen == {"dry": True, "fresh": 60}
    assert capsys.readouterr().out.splitlines() == ["would remove worktree /r/wt-a", "would remove branch a"]


@pytest.mark.parametrize("args", [["--dry-run"], ["-h"], ["-n", "x"]])
def test_any_other_argument_is_a_usage_error_before_any_git(monkeypatch, capsys, args):
    monkeypatch.setattr(tidy, "gather", lambda *a: pytest.fail("gathered"))
    assert tidy.main(["git-tidy", *args]) == 2
    assert capsys.readouterr().err == "usage: git tidy [-n]\n"


def test_a_removal_git_refuses_fails_the_run(monkeypatch):
    monkeypatch.setattr(tidy, "gather", lambda dry, fresh: facts(pushed("a", ancestor=True)))
    monkeypatch.setattr(tidy, "gather_evidence", lambda f: {})
    monkeypatch.setattr(tidy, "git", fake_git([], rc=1))
    assert tidy.main(["git-tidy"]) == 1
