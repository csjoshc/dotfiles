"""act/messages.py: Allow and Deny, Reply, View changes and New task, on runs and acp in memory (Host); a test
that takes `agents` runs acp itself over a fake agent per bead."""

import copy
import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
from act_support import URL, Agents, Host, Tracker, meta, shown
from avlib import core, deliver, registry, tasks, threads
from avlib import tracker as avlib_tracker
from avlib.acp import client, harnesses, permissions, supervisor
from avlib.act import lifecycle, messages, press
from avlib.act.landing import step
from avlib.board import paths
from avlib.board import state as board_state
from fake_acp import FakeAgent
from fake_bd import answer_writes
from git_support import git, kept_to


def test_allow_and_deny_answer_the_open_request(tracker: Tracker, agents: Agents):
    bead = tracker.bd.create("ASK before deleting the build")
    assert step(tracker.project, "start", bead).done
    request = agents.waiting(bead)
    agents.until("the board shows Needs you", lambda: shown(tracker.project, bead) == "needs_you")

    answer = step(tracker.project, "allow", bead, request=str(request["id"]))

    assert answer.done and agents.answers(bead) == [{"outcome": {"outcome": "selected", "optionId": "yes"}}]
    agents.until("the turn goes on to its end", lambda: agents.status(bead) == {"status": "idle"})
    supervisor.send(meta(tracker, bead)["av_session"], "ASK again")
    request = agents.waiting(bead)
    assert step(tracker.project, "deny", bead, request=str(request["id"])).done
    assert agents.answers(bead)[1:] == [{"outcome": {"outcome": "selected", "optionId": "no"}}]


def test_still_working_clears_a_silent_turn(tracker: Tracker, agents: Agents, monkeypatch: pytest.MonkeyPatch):
    # The drawer's Still working button: offered on a silent turn, and its press restarts the count.
    monkeypatch.setattr(client, "SILENT", 0.05)
    bead = tracker.bd.create("HANG on the first line")
    agents.fakes[bead] = FakeAgent(session=f"sess-{bead}")
    assert step(tracker.project, "start", bead).done
    agents.until("the turn is silent", lambda: "silent" in (agents.status(bead) or {}))

    answer = step(tracker.project, "still", bead)

    assert answer.done
    agents.until("the flag clears", lambda: agents.status(bead) == {"status": "working"})


def test_a_permission_asked_once_the_pull_is_open_is_still_answered(tracker: Tracker, host: Host, agents: Agents):
    bead = tracker.bd.create("ASK before deleting the build")
    assert step(tracker.project, "start", bead).done
    request = agents.waiting(bead)
    host.pulls.append({"number": 7, "state": "OPEN", "isDraft": False, "url": URL, "title": "t", "headRefName": f"task/{bead}"})

    answer = step(tracker.project, "allow", bead, request=str(request["id"]))

    assert answer.done and agents.answers(bead) == [{"outcome": {"outcome": "selected", "optionId": "yes"}}]
    assert shown(tracker.project, bead) == "in_review"



def test_a_stale_or_foreign_request_id_answers_nothing(tracker: Tracker, agents: Agents):
    one, other = tracker.bd.create("ASK one"), tracker.bd.create("ASK other")
    assert step(tracker.project, "start", one).done and step(tracker.project, "start", other).done
    first, theirs = agents.waiting(one), agents.waiting(other)
    assert str(first["id"]) != str(theirs["id"])

    # Another task's request, and a press that names none.
    with pytest.raises(press.Refused, match=f"^{press.NOT_OPEN}"):
        step(tracker.project, "allow", one, request=str(theirs["id"]))
    for named in (None, "", 1001, ["1001"]):
        with pytest.raises(press.Refused, match="names the permission request the card showed"):
            step(tracker.project, "allow", one, request=named)
    # Answered: the same press again finds it gone.
    assert step(tracker.project, "allow", one, request=str(first["id"])).done
    agents.until("the turn ends", lambda: agents.status(one) == {"status": "idle"})
    with pytest.raises(press.Refused, match=f"^{press.NOT_OPEN}; {one} is Needs you now$"):
        step(tracker.project, "allow", one, request=str(first["id"]))
    # A newer request: the card that was read named the old one.
    supervisor.send(meta(tracker, one)["av_session"], "ASK again")
    newer = agents.waiting(one)
    with pytest.raises(press.Refused, match=f"^{press.NOT_OPEN}"):
        step(tracker.project, "deny", one, request=str(first["id"]))
    # Withdrawn by a Stop: the card's id answers nothing more.
    assert step(tracker.project, "stop", one).done
    with pytest.raises(press.Refused, match=f"^{press.NOT_OPEN}; {one} is Stopped now$"):
        step(tracker.project, "allow", one, request=str(newer["id"]))

    assert agents.answers(one) == [{"outcome": {"outcome": "selected", "optionId": "yes"}}, {"outcome": {"outcome": "cancelled"}}]
    assert agents.answers(other) == [] and agents.status(other)["request"] == theirs



# Reply and View changes. A Reply is page text: it reaches the task's agent only as a chat request filed on the
# task's subject, the path a comment takes, and a Stopped task's agent is resumed for it.


def filed(project: Path, bead: str) -> list:
    """The requests filed on a task's thread, oldest first."""
    return list(threads.Thread(paths.task_subject(project, bead)).requests.values())


def test_a_reply_reaches_its_tasks_session_and_no_other(tracker: Tracker, host: Host):
    one, other = tracker.bd.create("one task"), tracker.bd.create("other task")
    assert step(tracker.project, "start", one).done and step(tracker.project, "start", other).done
    briefs = {bead: list(host.agent(bead)["texts"]) for bead in (one, other)}

    answer = messages.reply(tracker.project, one, "Use the second parser, not the first.")

    assert answer["done"] and answer["agentConnected"]
    [request] = filed(tracker.project, one)
    assert (request.kind, request.text, request.delivered) == ("chat", "Use the second parser, not the first.", True)
    assert filed(tracker.project, other) == []
    assert threads.Thread(deliver.canonical(str(paths.page_path(tracker.project)))).requests == {}
    # The task's agent took it as its next prompt; the other agent was told nothing.
    sent = host.agent(one)["texts"]
    assert sent[:-1] == briefs[one] and "comment: Use the second parser, not the first." in sent[-1]
    assert host.agent(other)["texts"] == briefs[other]



def test_a_reply_outside_the_states_that_offer_it_files_nothing(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    ready, held, done, asks = (tracker.bd.create(title) for title in ("ready", "held", "done", "asks"))
    assert tracker.bd.run(f"bd update {held} --claim") == 0
    assert tracker.bd.run(f'bd close {done} --reason "done"') == 0
    assert step(tracker.project, "start", asks).done
    # Its agent asks a permission: Allow and Deny answer it, and a Reply would talk past the open request.
    options = [{"optionId": "y", "kind": "allow_once"}, {"optionId": "n", "kind": "reject_once"}]
    card = permissions.card(7, {"title": "Run it", "kind": "execute", "rawInput": {"command": "rm -rf build"}}, options)
    live = supervisor.statuses
    monkeypatch.setattr(supervisor, "statuses", lambda project: live(project) | {asks: {"status": "waiting", "request": card}})
    sent = list(host.agent(asks)["texts"])

    for bead, state in ((ready, "Ready"), (held, "Held"), (done, "Done"), (asks, "Needs you")):
        with pytest.raises(press.Refused, match=f"^{bead} is {state} now; Reply is not one of its actions$"):
            messages.reply(tracker.project, bead, "Go on.")
        assert filed(tracker.project, bead) == [], bead
    assert host.agent(asks)["texts"] == sent



def test_a_reply_to_a_stopped_task_resumes_its_session_with_the_reply(tracker: Tracker, agents: Agents):
    bead = tracker.bd.create("one task")
    assert step(tracker.project, "start", bead).done
    session = meta(tracker, bead)["av_session"]
    agents.until("the brief's turn ends", lambda: agents.status(bead).get("status") == "idle")
    assert step(tracker.project, "stop", bead).done and shown(tracker.project, bead) == "stopped"
    fake = agents.fakes[bead]

    answer = messages.reply(tracker.project, bead, "Please WAIT for the parser tests before you push.")

    assert answer["done"] and answer["agentConnected"], answer
    agents.until("the reply is prompted", lambda: len(fake.prompts()) == 2)
    resumed = [params["sessionId"] for method, params in fake.seen if method in ("session/resume", "session/load")]
    assert resumed == [session] and meta(tracker, bead)["av_session"] == session
    # The reply is the resumed agent's next message: no other prompt came between.
    assert "comment: Please WAIT for the parser tests before you push." in fake.prompts()[-1]
    [request] = filed(tracker.project, bead)
    assert request.delivered
    agents.until("the board shows Working", lambda: shown(tracker.project, bead) == "working")
    fake.release()



# act.press.call as it is, before a fixture replaces it: View changes reads a real repository's diff.
_REAL_RUN = press.call


def files_of(tree: Path) -> dict[str, bytes]:
    """The files of a worktree and what each holds, git's own directory left out: git status refreshes its index."""
    return {str(f.relative_to(tree)): f.read_bytes() for f in sorted(tree.rglob("*")) if f.is_file() and ".git" not in f.relative_to(tree).parts}


def test_view_changes_shows_the_live_diff_bound_to_the_tasks_agent(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    bead = tracker.bd.create("one task")
    assert step(tracker.project, "start", bead).done
    worktree = Path(meta(tracker, bead)["av_worktree"])
    kept_to(worktree, monkeypatch)  # a fresh HOME leaves git no author to commit with
    # The task's worktree as runs makes one, on its branch cut from origin's main: one change committed, one not.
    git(worktree, "init", "--quiet", "-b", f"task/{bead}")
    (worktree / "parser.py").write_text("def parse():\n    return 'old parser'\n")
    (worktree / "cli.py").write_text("def main():\n    return 'old cli'\n")
    git(worktree, "add", ".")
    git(worktree, "commit", "--quiet", "-m", "base")
    git(worktree, "update-ref", "refs/remotes/origin/main", "HEAD")
    (worktree / "parser.py").write_text("def parse():\n    return 'committed parser'\n")
    git(worktree, "commit", "--quiet", "-am", "the agent's commit")
    (worktree / "cli.py").write_text("def main():\n    return 'uncommitted cli'\n")
    before, status = files_of(worktree), git(worktree, "status", "--porcelain", "--ignored")
    monkeypatch.setattr(press, "call", _REAL_RUN)

    answer = messages.view_changes(tracker.project, bead)

    assert answer["done"], answer
    page = Path(paths.task_subject(tracker.project, bead)).with_name(f"{bead}-diff.html")
    html = page.read_text()
    assert "committed parser" in html and "uncommitted cli" in html and "old parser" in html
    # The page answered is that file's, and its thread is bound to the session the task's subject is.
    [page_id] = [pid for pid, row in registry.load_pages().items() if row == deliver.canonical(str(page))]
    assert f"/p/{core.sign(page_id)}/" in answer["url"]
    assert registry.bound(deliver.canonical(str(page))) == meta(tracker, bead)["av_session"]
    assert registry.bound(deliver.canonical(str(page))) == registry.bound(paths.task_subject(tracker.project, bead))
    # Nothing was written in the worktree: a file there under .agent-local/ would keep it at a teardown.
    assert files_of(worktree) == before and git(worktree, "status", "--porcelain", "--ignored") == status



# New task: the one press whose page text reaches a call, as the values of bd create's options.


def made(tracker: Tracker, before: set[str]) -> dict:
    """The one bead the tracker holds now that it did not hold in `before`."""
    [bead] = set(tracker.bd.beads) - before
    return tracker.bd.beads[bead]


def test_new_task_lands_in_ready_with_its_title_and_details(tracker: Tracker, host: Host):
    tracker.bd.create("already there")
    before = set(tracker.bd.beads)

    answer = messages.create(tracker.project, "Parse the config", "Read it from\n~/.config/x.toml, then check it.")

    bead = made(tracker, before)
    assert (bead["title"], bead["description"], bead["status"], bead["issue_type"]) == (
        "Parse the config", "Read it from\n~/.config/x.toml, then check it.", "open", "task")
    assert answer["done"] and answer["bead"] == bead["id"] and bead["id"] in answer["said"]
    # The press refreshed the board, where the new task shows Ready.
    assert shown(tracker.project, bead["id"]) == "ready"



def test_new_task_keeps_a_chosen_harness_for_its_start(tracker: Tracker, host: Host):
    chosen = messages.create(tracker.project, "with omp", "", "g-omp")["bead"]
    plain = messages.create(tracker.project, "with the default", "", "")["bead"]
    codex = messages.create(tracker.project, "codex by name", "", "codex")["bead"]

    assert meta(tracker, chosen) == {"av_harness": "g-omp"}
    # The default, picked as Default or by its name, is no choice to keep.
    assert meta(tracker, plain) == {} and meta(tracker, codex) == {}
    # Start's picker preselects what New task kept.
    assert lifecycle.start_plan(tracker.project, chosen)["chosen"] == "g-omp"
    assert lifecycle.start_plan(tracker.project, plain)["chosen"] == "codex"



@pytest.mark.parametrize("title", ["-rf", "--help", "--status=closed"])
def test_a_title_that_looks_like_a_flag_is_only_a_title(tracker: Tracker, host: Host, title: str):
    other = tracker.bd.create("already there")
    before, kept = set(tracker.bd.beads), copy.deepcopy(tracker.bd.beads[other])

    answer = messages.create(tracker.project, title, "plain details")

    bead = made(tracker, before)
    assert answer["done"] and (bead["title"], bead["description"], bead["status"]) == (title, "plain details", "open")
    assert "metadata" not in bead and tracker.bd.beads[other] == kept



def test_a_title_or_details_outside_the_rules_create_nothing(tracker: Tracker, host: Host):
    before = copy.deepcopy(tracker.bd.beads)
    refused = [
        ("", "d", None, "a new task needs a title"),
        ("   ", "d", None, "a new task needs a title"),
        (None, "d", None, "a new task needs a title"),
        ("x" * 201, "d", None, "a task's title holds at most 200 characters"),
        ("one\ntwo", "d", None, "a task's title is one line: no line break or other control character"),
        ("tab\there", "d", None, "a task's title is one line: no line break or other control character"),
        ("ok", "x" * 10_001, None, "a task's details hold at most 10000 characters"),
        ("ok", ["d"], None, "a task's details are text"),
        ("ok", "d", "nope", "'nope' is no harness av starts; one of codex, devin, g-omp"),
        ("ok", "d", ["codex"], "is no harness av starts"),
    ]
    for title, details, harness, rule in refused:
        with pytest.raises(press.Refused, match=re.escape(rule)):
            messages.create(tracker.project, title, details, harness)
    assert tracker.calls == [] and tracker.bd.beads == before
    # A title and details at their caps exactly are taken.
    answer = messages.create(tracker.project, "x" * 200, "y" * 10_000)
    assert answer["done"] and tracker.bd.beads[answer["bead"]]["title"] == "x" * 200



REAL_BD, REAL_RUN = avlib_tracker.run, press.call  # bd's own runner and the process it starts, before a fixture replaces them


def test_new_task_reaches_bd_as_argv_never_through_a_shell(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    started: list[tuple[Any, dict]] = []

    def run(argv: Any, **options: Any) -> subprocess.CompletedProcess:
        started.append((argv, options))
        return subprocess.CompletedProcess(argv, 0, b"t-9\n", b"")

    answer_writes(monkeypatch, REAL_BD)
    monkeypatch.setattr(press, "call", REAL_RUN)
    monkeypatch.setattr(subprocess, "run", run)
    title, details = "a; rm -rf ~ && $(echo hi) `id`", "two words\n'quoted' \"and\" $HOME | cat"

    answer = messages.create(tracker.project, title, details, "g-omp")

    [(argv, options)] = started
    assert isinstance(argv, list) and not options.get("shell") and argv[:2] == ["bd", "create"]
    assert argv[argv.index("--title") + 1] == title and argv[argv.index("--description") + 1] == details
    assert json.loads(argv[argv.index("--metadata") + 1]) == {"av_harness": "g-omp"}
    assert options["cwd"] == tracker.project and answer["done"] and answer["bead"] == "t-9"



def test_a_create_bd_cannot_answer_is_an_answer(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    before = copy.deepcopy(tracker.bd.beads)

    def refuses(project: Path, argv: list[str]) -> tuple[int, str]:
        return 1, "Error: database is locked\n"

    def missing(project: Path, argv: list[str]) -> tuple[int, str]:
        raise FileNotFoundError(2, "No such file or directory", "bd")

    def slow(project: Path, argv: list[str]) -> tuple[int, str]:
        raise subprocess.TimeoutExpired(argv, press.TIMEOUT)

    def silent(project: Path, argv: list[str]) -> tuple[int, str]:
        return 0, "Created issue\n"

    said: dict[str, str] = {}
    for runner in (refuses, missing, slow, silent):
        answer_writes(monkeypatch, runner)
        answer = messages.create(tracker.project, "a task", "details")
        assert not answer["done"] and answer["bead"] == "", runner.__name__
        said[runner.__name__] = answer["said"]
    assert said["refuses"] == "Nothing created: Error: database is locked"
    assert said["missing"].startswith("Nothing created: bd could not be started")
    assert said["slow"] == f"Nothing created: bd did not answer within {press.TIMEOUT} seconds"
    assert said["silent"].startswith("bd printed no bead id ('Created issue')")
    assert tracker.bd.beads == before



def test_removed_harness_bead_migrates_by_edit(tracker: Tracker, host: Host):
    """A bead still naming a harness av no longer starts moves to a live one by the harness edit the panel
    and `av task edit` share: one bd metadata write, never a Cancel and Reopen."""
    bead = tracker.bd.create("carried by a harness av no longer starts")
    assert "omp" not in harnesses.HARNESSES  # an older av's name for the row g-omp now is
    tracker.bd.beads[bead]["metadata"] = {"av_harness": "omp"}

    edited = tasks.edit(tracker.project, bead, harness="g-omp")

    assert edited["ok"] and edited["verb"] == "edit" and edited["bead"] == bead
    assert meta(tracker, bead) == {"av_harness": "g-omp"}
    assert board_state.harness(tracker.bd.beads[bead]) == "g-omp"
    assert lifecycle.start_plan(tracker.project, bead)["chosen"] == "g-omp"
    # The bead was open before the edit and after it: no close, no reopen.
    assert tracker.bd.beads[bead]["status"] == "open" and "close_reason" not in tracker.bd.beads[bead]

    # A fresh service over the same tracker reads absent av_* keys as the defaults the bead now has, and
    # the claim path reads them the same way.
    assert tasks.edit(tracker.project, bead, harness="")["ok"]
    assert meta(tracker, bead) == {} and board_state.harness(tracker.bd.beads[bead]) == board_state.DEFAULT_HARNESS
    assert tasks.claim(tracker.project, bead)["ok"] and tracker.bd.beads[bead]["status"] == "in_progress"


# Every test of this module starts no process but the one that reads a real repository (its diff).
for _name, _test in list(globals().items()):
    if _name.startswith("test_") and _name != "test_view_changes_shows_the_live_diff_bound_to_the_tasks_agent":
        pytest.mark.pure(_test)
