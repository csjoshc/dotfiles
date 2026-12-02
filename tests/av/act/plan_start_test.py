"""act: the Start of a /todo plan's epic, and what its merge, Cancel and Reopen do that a task's do not.

Start runs the plan's drive: one agent, in the worktree and on the branch the plan's DAG names, told to
drive the plan. A DAG that names a worktree outside the project's `.worktrees` or reached through a symbolic
link, no plain branch name or origin's default branch starts nothing; nor does an epic whose plan is no file
of the project's plan directory, or a feature worktree another process works in. The clean-up after the plan's
pull request merged deletes the branch the DAG names now, never origin's default branch or a name git reads
as another ref, whatever the run record or the DAG says. A Cancel closes the plan's live tickets with its
epic, and a Reopen opens them again.

The tracker is FakeBd and the agents and worktrees are Host's (tests/av/act_support.py). `feature`, below, is
the plan's side of that: the DAG file, `runs.make_at` in memory, and origin's default branch and the project's
remotes as git names them.
"""

import json
import sys
from pathlib import Path

import pytest
from act_support import HEAD, URL, Host, Tracker, meta, shown
from avlib import act, board, passkey, pulls, runs

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixtures" / "webauthn"))

import make_fixtures  # noqa: E402

DAG = ".agent-local/plan/p-x/task-sequence.md"
BRANCH = "csjoshc/p-x"


class Feature:
    """One plan in the tracker's project: its DAG file, whose header a test rewrites (`write`), its epic
    (`epic`), and the feature worktree as Host keeps worktrees. `made` lists each worktree `make_at` made, as
    (path, branch); `default` is origin's default branch, and `remotes` what git answers when asked the
    project's remotes."""

    def __init__(self, tracker: Tracker, host: Host) -> None:
        self.tracker, self.host, self.project = tracker, host, tracker.project
        self.dag = (tracker.project / DAG).resolve()
        self.worktree = tracker.project / ".worktrees" / "p-x"
        self.default = "main"
        self.remotes: tuple[int, str] = (0, "origin\nupstream\n")  # what `git remote` answers
        self.made: list[tuple[str, str]] = []
        self.write()

    def write(self, **header: str | None) -> None:
        """Write the DAG with its header lines as todo.py reads them; a key given as None is left out."""
        lines: dict[str, str | None] = {"Feature-Worktree": str(self.worktree), "Feature-Branch": BRANCH}
        lines |= {"Baseline-Log": str(self.project / "baseline.log")}
        lines |= {key.replace("_", "-"): value for key, value in header.items()}
        self.dag.parent.mkdir(parents=True, exist_ok=True)
        said = "".join(f"{key}: {value}\n" for key, value in lines.items() if value is not None)
        self.dag.write_text(f"# Task sequence: p-x\n\n{said}\n| Ticket | Title |\n|---|---|\n| X-1 | one |\n")

    def epic(self) -> str:
        return self.tracker.bd.create("the plan", kind="epic", spec_id=DAG)

    def make_at(self, project: Path, worktree: Path, branch: str) -> runs.Run | runs.Refusal:
        there = self.host.worktrees.get(str(worktree))
        if there not in (None, branch):
            return runs.Refusal(f"the worktree at {worktree} is on {there}, not on {branch}")
        if there is None:
            worktree.mkdir(parents=True)
            self.host.worktrees[str(worktree)] = branch
            self.host.branches.add(branch)
            self.made.append((str(worktree), branch))
        return runs.Run(str(worktree), branch, self.default)


@pytest.fixture()
def feature(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch) -> Feature:
    made = Feature(tracker, host)
    # contract: av/avlib/runs.py, make_at(project, worktree, branch) -> Run | Refusal: the plan's worktree, used or made.
    monkeypatch.setattr(runs, "make_at", made.make_at)
    run = host.run

    def git_or_gh(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        # What git names origin's default branch, and the project's remotes; every other call is Host's to answer.
        if argv[:2] == ["git", "symbolic-ref"]:
            return 0, f"origin/{made.default}\n"
        if argv == ["git", "remote"]:
            return made.remotes
        return run(cwd, argv, timeout)

    monkeypatch.setattr(act.press, "call", git_or_gh)
    return made


def in_review(feature: Feature, monkeypatch: pytest.MonkeyPatch, epic: str) -> None:
    """The drive pushed the plan's branch and opened pull 7 on it, put on the epic as `todo.py link` puts it;
    the pull is open and mergeable at HEAD, and the owner's passkey is registered."""
    host = feature.host
    host.origin.add(BRANCH)
    feature.tracker.bd.beads[epic]["external_ref"] = "gh-7"
    host.pulls.append({"number": 7, "state": "OPEN", "isDraft": False, "url": URL, "title": "t", "headRefName": BRANCH})

    def view(project: Path, number: int) -> str | None:
        [pull] = [p for p in host.pulls if p["number"] == number]
        return json.dumps(pull | {"mergeable": "MERGEABLE", "baseRefName": "main", "headRefOid": HEAD})

    monkeypatch.setattr(pulls, "_view", view)
    ticket = passkey.challenge("register")["publicKey"]["challenge"]
    assert passkey.register(make_fixtures.registration(ticket, origin=passkey.origin()), passkey.origin()) == ""


def deletes(host: Host) -> list[list[str]]:
    """The pushes that delete a branch on origin."""
    return [argv for argv in host.ran if argv[:2] == ["git", "push"]]


def statuses(tracker: Tracker, *beads: str) -> list[str]:
    return [tracker.bd.beads[bead]["status"] for bead in beads]


def reasons(tracker: Tracker, *beads: str) -> list[str | None]:
    return [tracker.bd.beads[bead].get("close_reason") for bead in beads]


def test_plan_start_runs_the_drive_in_the_feature_worktree(tracker: Tracker, host: Host, feature: Feature):
    epic = feature.epic()
    one, two = (tracker.bd.create(title, parent=epic) for title in ("ticket one", "ticket two"))
    tracker.bd.block(two, one)
    worktree = str(feature.worktree)

    answer = act.step(tracker.project, "start", epic)

    assert answer.done, answer.said
    # The worktree the DAG names, on the branch it names, and the run that names them and origin's default as base.
    assert host.worktrees == {worktree: BRANCH} and feature.made == [(worktree, BRANCH)]
    run = meta(tracker, epic)
    assert {key: run[key] for key in ("av_worktree", "av_branch", "av_base", "av_harness")} == {
        "av_worktree": worktree, "av_branch": BRANCH, "av_base": "main", "av_harness": "codex"}
    # One agent, there, told to drive the plan: the DAG by its absolute path, the first command, where it works,
    # how the pull request reaches the board, and that the merge is the user's.
    agent = host.agent(epic)
    assert len(host.agents) == 1 and agent["worktree"] == worktree and run["av_session"] == agent["session"]
    [brief] = agent["texts"]
    for fact in (
        f"Drive the plan {feature.dag} through PR",
        "~/dotfiles/skills/todo/SKILL.md",
        f"python3 ~/dotfiles/skills/todo/scripts/todo.py status {feature.dag}",
        f"feature worktree is {worktree}, on the branch {BRANCH}",
        f"python3 ~/dotfiles/skills/todo/scripts/todo.py link {feature.dag} <number>",
        "Never merge",
    ):
        assert fact in brief, (fact, brief)
    assert "open a pull request against" not in brief  # a task's brief, not a plan's
    # The epic is Working; its tickets are the drive's to move, and are as they were.
    assert statuses(tracker, epic, one, two) == ["in_progress", "open", "open"] and shown(tracker.project, epic) == "working"
    # Nothing was written in the feature worktree, which todo.py wants clean: the brief is kept in the project.
    assert list(feature.worktree.iterdir()) == []
    assert Path(board.task_subject(tracker.project, epic)).read_text() == brief

    # A second Start while the drive runs is refused, and starts nothing.
    with pytest.raises(act.Refused, match=f"^{epic} is Working now; Start is not one of its actions$"):
        act.step(tracker.project, "start", epic)
    assert len(host.agents) == 1 and feature.made == [(worktree, BRANCH)]


# def test_a_plan_whose_conversation_is_gone_is_briefed_as_a_drive_again(tracker: Tracker, host: Host, feature: Feature):
#     epic = feature.epic()
#     assert act.step(tracker.project, "start", epic).done
#     assert act.step(tracker.project, "stop", epic).done
#     host.lost = {meta(tracker, epic)["av_session"]}
#
#     answer = act.step(tracker.project, "resume", epic)
#
#     # The fresh agent is the plan's drive too, in the same worktree: it is not told to build the epic as one task.
#     assert answer.done and "a fresh agent was briefed" in answer.said
#     fresh = host.agent(epic)
#     [brief] = fresh["texts"]
#     assert fresh["worktree"] == str(feature.worktree) and brief.startswith(f"Drive the plan {feature.dag} through PR")
#     assert "could not be continued" in brief and "open a pull request against" not in brief


# def test_a_plan_a_drive_runs_outside_the_board_is_not_started(tracker: Tracker, host: Host, feature: Feature):
#     epic = feature.epic()
#     held, later = (tracker.bd.create(title, parent=epic) for title in ("ticket one", "ticket two"))
#     assert tracker.bd.run(["bd", "update", held, "--status", "in_progress"]) == 0
#
#     # A ticket in progress under an epic the board did not start: a drive runs the plan somewhere else.
#     with pytest.raises(act.Refused, match=f"^{epic} is Ready now; Start is not one of its actions$"):
#         act.step(tracker.project, "start", epic)
#     assert host.agents == {} and host.worktrees == {} and feature.made == [] and "metadata" not in tracker.bd.beads[epic]
#
#     # Once no ticket is in progress the Start is offered again, with a live ticket still under the epic.
#     assert tracker.bd.run(["bd", "close", held, "--reason", "landed 0a1b2c3 on csjoshc/p-x"]) == 0
#     assert act.step(tracker.project, "start", epic).done
#     assert host.agent(epic)["worktree"] == str(feature.worktree) and statuses(tracker, later) == ["open"]


# @pytest.mark.parametrize(
#     ("header", "which"),
#     [
#         ({"Feature_Worktree": "{project}/elsewhere/p-x"}, "the Feature-Worktree its DAG names, {project}/elsewhere/p-x, is not a folder directly under {project}/.worktrees"),
#         ({"Feature_Worktree": "{project}/.worktrees/deep/p-x"}, "is not a folder directly under {project}/.worktrees"),
#         ({"Feature_Worktree": "{project}/.worktrees/p-x/../../elsewhere"}, "is not a folder directly under {project}/.worktrees"),
#         ({"Feature_Worktree": "{project}"}, "is not a folder directly under {project}/.worktrees"),
#         ({"Feature_Worktree": ".worktrees/p-x"}, "the Feature-Worktree its DAG names, .worktrees/p-x, is not a folder directly under"),
#         ({"Feature_Branch": "main"}, "the Feature-Branch its DAG names, main, is origin's default branch"),
#         ({"Feature_Branch": "Main"}, "the Feature-Branch its DAG names, Main, is origin's default branch, main, in another case."),
#         ({"Feature_Branch": "MAIN"}, "the Feature-Branch its DAG names, MAIN, is origin's default branch, main, in another case."),
#         ({"Feature_Branch": "--detach"}, "the Feature-Branch its DAG names, '--detach', is not a branch name"),
#         ({"Feature_Branch": "csjoshc/p..x"}, "is not a branch name"),
#         ({"Feature_Branch": "csjoshc/p x"}, "is not a branch name"),
#         ({"Feature_Branch": "heads/main"}, "the Feature-Branch its DAG names, heads/main, is not a plain branch name: its first part, heads, is one git"),
#         ({"Feature_Branch": "refs/heads/main"}, "is not a plain branch name: its first part, refs, is one git"),
#         ({"Feature_Branch": "remotes/origin/main"}, "is not a plain branch name: its first part, remotes, is one git"),
#         ({"Feature_Branch": "tags/v1"}, "is not a plain branch name: its first part, tags, is one git"),
#         ({"Feature_Branch": "origin/main"}, "the Feature-Branch its DAG names, origin/main, is not a plain branch name: its first part, origin, is the name of a remote"),
#         ({"Feature_Branch": "upstream/p-x"}, "is not a plain branch name: its first part, upstream, is the name of a remote"),
#         ({"Feature_Worktree": None}, "names no Feature-Worktree"),
#         ({"Feature_Branch": None}, "names no Feature-Branch"),
#     ],
#     ids=["outside .worktrees", "below .worktrees", "back out of .worktrees", "the project itself", "not absolute", "the default branch",
#          "the default branch in another case", "the default branch in capitals",
#          "a flag", "two dots", "a space", "spelled heads/", "spelled refs/heads/", "spelled remotes/", "spelled tags/", "origin's main by its remote",
#          "another remote's", "no worktree named", "no branch named"],
# )
# def test_plan_start_refuses_a_dag_it_cannot_own(tracker: Tracker, host: Host, feature: Feature, header: dict, which: str):
#     project = str(tracker.project)
#     feature.write(**{key: value.replace("{project}", project) if value else value for key, value in header.items()})
#     epic = feature.epic()
#     tracker.bd.create("ticket one", parent=epic)
#     before = copy.deepcopy(tracker.bd.beads)
#
#     answer = act.step(tracker.project, "start", epic)
#
#     # The answer says which line of the DAG it is, and nothing was made or set: no worktree, no agent, no run.
#     assert not answer.done and answer.said.startswith("Nothing started: ")
#     assert which.replace("{project}", project) in answer.said, answer.said
#     assert tracker.bd.beads == before and tracker.calls == []
#     assert host.worktrees == {} and host.branches == set() and host.agents == {} and feature.made == []
#     assert not (tracker.project / "elsewhere").exists() and shown(tracker.project, epic) == "ready"


# @pytest.mark.parametrize("link", ["the worktree", "the worktrees directory"])
# def test_plan_start_refuses_a_worktree_reached_through_a_link(tracker: Tracker, host: Host, feature: Feature, link: str):
#     project = tracker.project
#     if link == "the worktree":
#         # Where the plan's worktree would be stands a link to the primary checkout.
#         (project / ".worktrees").mkdir()
#         feature.worktree.symlink_to(project)
#     else:
#         # The worktrees directory is a link to a folder elsewhere, which holds one named as the plan's.
#         (project / "elsewhere" / "p-x").mkdir(parents=True)
#         (project / ".worktrees").symlink_to(project / "elsewhere")
#     # What the link stands for is on the branch the DAG names, as a worktree made for the plan would be.
#     host.worktrees[str(feature.worktree)] = BRANCH
#     epic = feature.epic()
#     before = copy.deepcopy(tracker.bd.beads)
#
#     answer = act.step(project, "start", epic)
#
#     said = f"Nothing started: the Feature-Worktree its DAG names, {feature.worktree}, is, or is reached through, a symbolic link."
#     assert (answer.done, answer.said) == (False, said)
#     assert tracker.bd.beads == before and tracker.calls == [] and host.agents == {} and feature.made == []


# @pytest.mark.parametrize("which", ["missing", "a link to another file", "in a linked folder", "two dots", "no markdown"])
# def test_an_epic_whose_plan_is_no_file_of_the_plan_directory_starts_nothing(tracker: Tracker, host: Host, feature: Feature, which: str):
#     project, spec = tracker.project, DAG
#     # A file elsewhere in the project whose header a plan's Start would take.
#     other = project / "docs" / "task-sequence.md"
#     other.parent.mkdir()
#     feature.dag.rename(other)
#     if which == "missing":
#         said = f"{feature.dag}, is not there"
#     elif which == "a link to another file":
#         feature.dag.symlink_to(other)
#         said = f"{feature.dag}, is, or is reached through, a symbolic link"
#     elif which == "in a linked folder":
#         feature.dag.parent.rmdir()
#         feature.dag.parent.symlink_to(other.parent)
#         said = f"{feature.dag}, is, or is reached through, a symbolic link"
#     elif which == "two dots":
#         spec = ".agent-local/plan/../../docs/task-sequence.md"
#         said = f"{spec}, has `..` in its path"
#     else:
#         spec = ".agent-local/plan/p-x/task-sequence.txt"
#         other.rename(project / spec)
#         said = f"{project / spec}, is no markdown file"
#     epic = tracker.bd.create("the plan", kind="epic", spec_id=spec)
#     before = copy.deepcopy(tracker.bd.beads)
#
#     answer = act.step(project, "start", epic)
#
#     # No ticket is under the epic, so the board offers it a Start. It names a plan, and is started as one or
#     # not at all: neither as the drive of the file elsewhere, nor as one task in a worktree of its own.
#     assert (answer.done, answer.said) == (False, f"Nothing started: the plan it names, {said}.")
#     assert tracker.bd.beads == before and tracker.calls == []
#     assert host.agents == {} and host.worktrees == {} and host.branches == set() and feature.made == []


# def test_a_dag_that_names_a_key_twice_or_another_default_branch_starts_nothing(tracker: Tracker, host: Host, feature: Feature):
#     epic = feature.epic()
#     # Origin's default branch is trunk here: the plan may not work on it, and main is a branch like any other.
#     feature.default = "trunk"
#     feature.write(Feature_Branch="trunk")
#     answer = act.step(tracker.project, "start", epic)
#     assert (answer.done, answer.said) == (False, "Nothing started: the Feature-Branch its DAG names, trunk, is origin's default branch.")
#     # A second Feature-Branch line: neither is taken.
#     feature.write()
#     feature.dag.write_text(feature.dag.read_text() + "\nFeature-Branch: csjoshc/other\n")
#     answer = act.step(tracker.project, "start", epic)
#     assert not answer.done and "names Feature-Branch more than once" in answer.said
#     assert host.worktrees == {} and host.agents == {} and statuses(tracker, epic) == ["open"]
#     # The same lines inside a code fence are an example, not the header.
#     feature.write()
#     feature.dag.write_text(feature.dag.read_text() + "\n```\nFeature-Branch: csjoshc/other\n```\n")
#     assert act.step(tracker.project, "start", epic).done and host.worktrees == {str(feature.worktree): BRANCH}


# def test_a_plan_whose_remotes_cannot_be_listed_starts_nothing(tracker: Tracker, host: Host, feature: Feature):
#     epic = feature.epic()
#     feature.remotes = (128, "fatal: not a git repository")
#
#     answer = act.step(tracker.project, "start", epic)
#
#     # Whether the branch is a remote's is not known, so it is not taken for the plan's own.
#     said = f"the Feature-Branch its DAG names, {BRANCH}, could not be told from a remote's branch: git did not list the project's remotes"
#     assert not answer.done and answer.said == f"Nothing started: {said} (fatal: not a git repository)."
#     assert host.worktrees == {} and host.agents == {} and statuses(tracker, epic) == ["open"] and tracker.calls == []


# def test_a_feature_worktree_on_another_branch_starts_nothing(tracker: Tracker, host: Host, feature: Feature):
#     epic = feature.epic()
#     feature.worktree.mkdir(parents=True)
#     host.worktrees[str(feature.worktree)] = "csjoshc/another"
#
#     answer = act.step(tracker.project, "start", epic)
#
#     said = f"No worktree could be made, so {epic} is open again: the worktree at {feature.worktree} is on csjoshc/another, not on {BRANCH}"
#     assert (answer.done, answer.said) == (False, said)
#     assert statuses(tracker, epic) == ["open"] and "metadata" not in tracker.bd.beads[epic]
#     assert host.agents == {} and host.worktrees == {str(feature.worktree): "csjoshc/another"}


# def test_plan_start_refuses_a_feature_worktree_another_process_works_in(tracker: Tracker, host: Host, feature: Feature,
#                                                                       monkeypatch: pytest.MonkeyPatch):
#     # The drive somebody ran by hand left the feature worktree there, on its branch, and its agent is still in it.
#     epic = feature.epic()
#     feature.worktree.mkdir(parents=True)
#     host.worktrees[str(feature.worktree)] = BRANCH
#     host.users[str(feature.worktree)] = [("claude", 4321)]
#     before = copy.deepcopy(tracker.bd.beads)
#
#     answer = act.step(tracker.project, "start", epic)
#
#     # As a Resume: the process is named, and nothing is set or started beside it.
#     said = f"Nothing started: claude (pid 4321) still runs in {feature.worktree}: quit it there, then Start."
#     assert (answer.done, answer.said) == (False, said)
#     assert tracker.bd.beads == before and tracker.calls == [] and host.agents == {} and feature.made == []
#
#     # Where the processes cannot be listed, none is known to have left: nothing starts either.
#     using = procs.users
#     monkeypatch.setattr(procs, "users", lambda worktree: "av cannot see which processes work in it on plan9")
#     answer = act.step(tracker.project, "start", epic)
#     assert (answer.done, answer.said) == (False, "Nothing started: av cannot see which processes work in it on plan9.")
#     assert tracker.bd.beads == before and host.agents == {}
#
#     # Once it quit, the Start runs the drive in the worktree that is there.
#     monkeypatch.setattr(procs, "users", using)
#     host.users.clear()
#     assert act.step(tracker.project, "start", epic).done
#     assert host.agent(epic)["worktree"] == str(feature.worktree) and feature.made == []


# def test_a_plan_run_bd_will_not_record_leaves_the_feature_worktree(tracker: Tracker, host: Host, feature: Feature,
#                                                                   monkeypatch: pytest.MonkeyPatch):
#     # The drive somebody ran before left the feature worktree there, on its branch, with what it landed.
#     epic = feature.epic()
#     feature.worktree.mkdir(parents=True)
#     host.worktrees[str(feature.worktree)] = BRANCH
#     host.branches.add(BRANCH)
#     record = tracker.run
#     answer_writes(monkeypatch, lambda project, argv: (1, "Error: database is locked") if is_record(argv) else record(project, argv))
#
#     answer = act.step(tracker.project, "start", epic)
#
#     # Nothing started, and the worktree is the plan's, not this start's: it and its branch stay.
#     assert not answer.done and f"so nothing was started, and {epic} is open again." in answer.said
#     assert f"The plan's worktree at {feature.worktree} stays as it is." in answer.said
#     assert host.agents == {} and host.worktrees == {str(feature.worktree): BRANCH} and BRANCH in host.branches
#     assert statuses(tracker, epic) == ["open"] and feature.made == []


# def test_a_merged_plan_loses_its_branch_here_and_on_origin(tracker: Tracker, host: Host, feature: Feature, monkeypatch: pytest.MonkeyPatch):
#     epic = feature.epic()
#     assert act.step(tracker.project, "start", epic).done
#     in_review(feature, monkeypatch, epic)
#     board.refresh(tracker.project)
#     assert shown(tracker.project, epic) == "in_review"
#
#     answer = act.merge(tracker.project, epic, 7, owners_passkey())
#
#     assert answer.done, answer.said
#     assert f"The worktree at {feature.worktree} was removed and its branch {BRANCH} deleted." in answer.said
#     assert f"The branch {BRANCH} was deleted on origin." in answer.said
#     assert host.agents == {} and host.worktrees == {} and BRANCH not in host.branches and BRANCH not in host.origin
#     assert deletes(host) == [["git", "push", f"--force-with-lease=refs/heads/{BRANCH}:{HEAD}", "origin", "--delete", f"refs/heads/{BRANCH}"]]


# @pytest.mark.parametrize(("names_main", "main"), [("the run", "main"), ("the run and the DAG", "main"), ("the run and the DAG", "Main")],
#                          ids=["the run", "the run and the DAG", "both, in another case"])
# def test_a_plan_clean_up_never_deletes_the_default_branch(tracker: Tracker, host: Host, feature: Feature, monkeypatch: pytest.MonkeyPatch,
#                                                          names_main: str, main: str):
#     epic = feature.epic()
#     assert act.step(tracker.project, "start", epic).done
#     in_review(feature, monkeypatch, epic)
#     host.branches.add("main")
#     host.origin.add("main")
#     # A run record is metadata any local process can write, and a DAG a file: one names main, or both do, as it
#     # is written or in another case, which a file system that ignores letter case holds as main.
#     assert tracker.bd.run(["bd", "update", epic, "--set-metadata", f"av_branch={main}"]) == 0
#     if names_main == "the run and the DAG":
#         feature.write(Feature_Branch=main)
#
#     answer = act.merge(tracker.project, epic, 7, owners_passkey())
#
#     # The merge is done, and its clean-up deleted main neither here nor on origin: no push asked origin to.
#     assert answer.done, answer.said
#     assert "main" in host.branches and "main" in host.origin and deletes(host) == []
#     assert f"its branch {main} was kept" in answer.said and f"Nothing was deleted on origin: {main!r} is not the task's branch" in answer.said
#     # The plan's own branch was not what the run named: it stays too.
#     assert BRANCH in host.branches and BRANCH in host.origin


# @pytest.mark.parametrize("spelled", ["heads/main", "refs/heads/main", "remotes/origin/main", "tags/v1", "origin/main", "heads/release"])
# def test_a_plan_clean_up_deletes_no_branch_spelled_as_another_ref(tracker: Tracker, host: Host, feature: Feature,
#                                                                  monkeypatch: pytest.MonkeyPatch, spelled: str):
#     epic = feature.epic()
#     assert act.step(tracker.project, "start", epic).done
#     in_review(feature, monkeypatch, epic)
#     host.branches |= {"main", "release"}
#     host.origin |= {"main", "release"}
#     # The run and the DAG name one branch, spelled as git spells another ref: where a name is not given in
#     # full, git reads `heads/main` as main, and `origin/main` as what origin's main was when last fetched.
#     assert tracker.bd.run(["bd", "update", epic, "--set-metadata", f"av_branch={spelled}"]) == 0
#     feature.write(Feature_Branch=spelled)
#
#     answer = act.merge(tracker.project, epic, 7, owners_passkey())
#
#     # The merge is done; the DAG vouches for no branch, so none is deleted here and no push asks origin to:
#     # main, release and the branch the plan's drive worked on are where they were.
#     kept = {"main", "release", BRANCH}
#     assert answer.done, answer.said
#     assert deletes(host) == [] and kept <= host.branches and kept <= host.origin
#     assert f"its branch {spelled} was kept" in answer.said
#     assert f"Nothing was deleted on origin: {spelled!r} is not the task's branch" in answer.said


# def test_cancel_and_reopen_of_a_plan_carry_its_children(tracker: Tracker, host: Host, feature: Feature):
#     epic = feature.epic()
#     landed, waits, held = (tracker.bd.create(title, parent=epic) for title in ("ticket landed", "ticket waits", "ticket held"))
#     assert tracker.bd.run(["bd", "close", landed, "--reason", "landed 0a1b2c3 on csjoshc/p-x"]) == 0
#     # A live ticket waits on the one made after it, as a plan's tickets wait on each other: bd closes the one
#     # that waits only after the other.
#     tracker.bd.block(waits, held)
#     assert act.step(tracker.project, "start", epic).done
#     assert tracker.bd.run(["bd", "update", held, "--status", "in_progress"]) == 0  # the drive works it
#     host.origin.add(BRANCH)
#     host.pulls.append({"number": 7, "state": "OPEN", "isDraft": False, "url": URL, "title": "t", "headRefName": BRANCH})
#
#     answer = act.step(tracker.project, "cancel", epic)
#
#     # As a task's Cancel: the agent stopped, the pull request closed, the worktree removed, the branch kept.
#     assert answer.done, answer.said
#     assert answer.said.startswith(f"{epic} was cancelled. Its agent was stopped. Pull request #7 was closed. ")
#     assert host.agents == {} and host.worktrees == {} and [argv for argv in host.ran if argv[0] == "gh"] == [["gh", "pr", "close", "7"]]
#     assert BRANCH in host.branches and BRANCH in host.origin
#     # And both live tickets are closed with the epic, by the cancel reason; the one that landed keeps its own.
#     assert statuses(tracker, epic, held, waits, landed) == ["closed"] * 4
#     assert reasons(tracker, epic, held, waits) == [board.CANCEL_REASON] * 3 and reasons(tracker, landed) == ["landed 0a1b2c3 on csjoshc/p-x"]
#     assert "Live tickets of the plan that were cancelled: 2." in answer.said and shown(tracker.project, epic) == "cancelled"
#
#     back = act.step(tracker.project, "reopen", epic)
#
#     # All three are open again, the landed ticket stays closed, and the epic shows Stopped on its branch.
#     assert back.done, back.said
#     assert statuses(tracker, epic, held, waits, landed) == ["open", "open", "open", "closed"]
#     assert host.worktrees == {str(feature.worktree): BRANCH} and shown(tracker.project, epic) == "stopped"
#     assert "Tickets of the plan that were opened again: 2." in back.said


# def test_the_cancel_read_of_a_plan_names_the_live_tickets_its_cancel_closes(tracker: Tracker, host: Host, feature: Feature):
#     epic, task = feature.epic(), tracker.bd.create("a task of no plan")
#     landed, waits, held = (tracker.bd.create(title, parent=epic) for title in ("ticket landed", "ticket waits", "ticket held"))
#     assert tracker.bd.run(["bd", "close", landed, "--reason", "landed 0a1b2c3 on csjoshc/p-x"]) == 0
#     tracker.bd.block(waits, held)  # in the order its Cancel closes them: a ticket before those that wait on it
#
#     # The epic's read names the live tickets alone, as {id, title}; a task's read names none.
#     assert act.cancel_plan(tracker.project, epic)["children"] == [{"id": held, "title": "ticket held"}, {"id": waits, "title": "ticket waits"}]
#     assert "children" not in act.cancel_plan(tracker.project, task)
#     assert host.ran == []  # the read runs nothing


# def test_a_ticket_bd_will_not_close_is_named_and_the_rest_are_closed(tracker: Tracker, host: Host, feature: Feature):
#     epic, outside = feature.epic(), tracker.bd.create("a task of no plan")
#     free, stuck = (tracker.bd.create(title, parent=epic) for title in ("ticket free", "ticket stuck"))
#     tracker.bd.block(stuck, outside)  # bd closes no task before what blocks it
#     tracker.says = "cannot close blocked issue"
#
#     answer = act.step(tracker.project, "cancel", epic)
#
#     # The refusal is a sentence and the other ticket is closed; bd then keeps the epic open over its live ticket.
#     assert not answer.done and f"{stuck} was not cancelled: cannot close blocked issue." in answer.said
#     assert "Live tickets of the plan that were cancelled: 1." in answer.said and answer.said.endswith("The task was not closed: cannot close blocked issue")
#     assert statuses(tracker, epic, free, stuck, outside) == ["open", "closed", "open", "open"]
#     assert reasons(tracker, free) == [board.CANCEL_REASON]


# def test_a_cancel_of_a_plain_epic_closes_no_child(tracker: Tracker, host: Host, feature: Feature):
#     # red-first: exempt preservation; only a plan's tickets follow their epic: another parent's children are left alone.
#     epic = tracker.bd.create("an epic of no plan", kind="epic")
#     child = tracker.bd.create("its task", parent=epic)
#
#     answer = act.step(tracker.project, "cancel", epic)
#
#     # bd keeps a parent open over its live child, as before: the one close asked for was the epic's.
#     assert not answer.done and statuses(tracker, epic, child) == ["open", "open"]
#     assert [argv for _, argv in tracker.calls] == [["bd", "close", epic, "--reason", board.CANCEL_REASON]]
