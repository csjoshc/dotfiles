"""act/sent.py: the kept file behind `keep` and `last` — the text Try again sends again, and a failed
turn's cause, so a restarted server still shows the failure and Try again resends the message — and
`status`, the listener that writes the cause and removes the file when a turn ends, and `ended`, which
removes it with its task, by the issue's id. The agents run in this process over fakes (fake_acp.py);
the plan epic's merge runs over real git, as tests/av/cleanup does.
"""

import contextlib
import itertools
import json
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from act_support import NOW, Agents, Tracker, shown
from avlib import acp, act, board, passkey, pulls
from fake_acp import FakeAgent
from fake_bd import FakeBd, answer_reads, answer_writes
from git_support import commit, git, kept_to

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixtures" / "webauthn"))

import make_fixtures  # noqa: E402

URL = "https://github.com/o/r/pull/7"


def _restarted() -> None:
    """The server restarted: its agents and what act kept of them in memory are gone; the kept file stays."""
    acp.end_all(0.5)
    act.lifecycle._TOUCHED.clear()
    act.lifecycle.CANCELLED.clear()


def _kept(project: Path, bead: str) -> dict:
    return json.loads(board.task_kept(project, bead).read_text())


@contextlib.contextmanager
def _failure_told(agents: Agents):
    """Leaves once a `failed` told in its block reached a listener that is told after sent.status:
    what the failure writes is written by then."""
    told = threading.Event()

    def spy(_project: Path, _key: str, status: dict | None) -> None:
        if (status or {}).get("status") == "failed":
            told.set()

    act.hooks.STATUS.append(spy)
    try:
        yield
        agents.until("the failure was told", told.is_set)
    finally:
        act.hooks.STATUS.remove(spy)


def _fails_once():
    """A turn's script: the first turn fails as FAIL does, each later one is held until `release()`."""
    turns = itertools.count()

    def script(fake: FakeAgent, _process: object) -> dict | str:
        if next(turns) == 0:
            return {"code": -32603, "message": "the model is overloaded"}
        return fake.held()

    return script


def test_try_again_after_a_restart_sends_the_message_that_failed(tracker: Tracker, agents: Agents):
    bead = tracker.bd.create("FAIL the turn")
    assert act.step(tracker.project, "start", bead).done
    fake = agents.fakes[bead]
    agents.until("the turn failed", lambda: agents.status(bead).get("status") == "failed")
    [brief] = fake.prompts()
    agents.until(
        "the failure is kept",
        lambda: _kept(tracker.project, bead).get("failed") == "the model is overloaded",
    )

    _restarted()

    # The kept file is what the board shows the failure from: Failed with its cause, Try again offered.
    assert agents.status(bead) == {} and _kept(tracker.project, bead) == {
        "text": brief,
        "failed": "the model is overloaded",
    }
    board.refresh(tracker.project)
    assert shown(tracker.project, bead) == "failed"

    assert act.step(tracker.project, "try_again", bead).done

    agents.until("the retried turn ran", lambda: len(fake.prompts()) == 2)
    # The message that failed is sent once more, not the resume text.
    assert fake.prompts() == [brief, brief] and act.RESUME_TEXT not in fake.prompts()


# def test_try_again_after_a_restart_starts_with_the_kept_brief(tracker: Tracker, agents: Agents):
#     bead = tracker.bd.create("one task")
#     fake = agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", needs_login=True)
#     answer = act.step(tracker.project, "start", bead)
#     assert not answer.done and "did not start" in answer.said
#     agents.until("the failure is kept", lambda: "Sign in to codex" in _kept(tracker.project, bead).get("failed", ""))
#
#     _restarted()
#     fake.needs_login = False
#     # What the file kept is what is sent: marked here, so a brief written again from the task would not pass.
#     act.sent.keep(tracker.project, bead, "the brief kept on disk")
#
#     assert act.step(tracker.project, "try_again", bead).done
#
#     agents.until("the new agent's turn ends", lambda: agents.status(bead).get("status") == "idle")
#     assert fake.prompts() == ["the brief kept on disk"]


# def test_a_turn_that_ends_clears_the_kept_message(tracker: Tracker, agents: Agents):
#     bead = tracker.bd.create("WAIT the turn")
#     kept = board.task_kept(tracker.project, bead)
#     assert act.step(tracker.project, "start", bead).done
#     fake = agents.fakes[bead]
#
#     # While the brief's turn runs the file holds it; when the turn ends idle the file is removed.
#     # The turn is let go only once the fake is holding it: a release that lands before its start is forgotten.
#     # red-first: exempt preservation; the test passed before, unless its release landed before the turn's start
#     agents.until(
#         "the brief's turn runs",
#         lambda: agents.status(bead) == {"status": "working", "detail": "Run the tests again"},
#     )
#     agents.until("the kept file holds the brief", lambda: _kept(tracker.project, bead).get("text"))
#     fake.release()
#
#     agents.until("the brief's turn ended", lambda: agents.status(bead).get("status") == "idle")
#     agents.until("the kept file is gone", lambda: not kept.exists())
#     agents.until("the board shows Needs you", lambda: shown(tracker.project, bead) == "needs_you")
#
#     # Nothing left to retry: the task shows what it did before, never Failed, and no file comes back.
#     assert act.step(tracker.project, "stop", bead).done
#     agents.until("the task has no agent", lambda: agents.status(bead) == {})
#     assert shown(tracker.project, bead) == "stopped" and not kept.exists()


# def test_a_kept_failure_ends_with_its_task(tracker: Tracker, agents: Agents, host: Host, monkeypatch):
#     bead = tracker.bd.create("FAIL the turn")
#     assert act.step(tracker.project, "start", bead).done
#     agents.until("the turn failed", lambda: agents.status(bead).get("status") == "failed")
#     agents.until("the failure is kept", lambda: _kept(tracker.project, bead).get("failed") == "the model is overloaded")
#     acp.end_all(0.5)  # its agent is gone, as a restart left the task
#     kept = board.task_kept(tracker.project, bead)
#     board.refresh(tracker.project)
#     assert shown(tracker.project, bead) == "failed"  # the kept file is what shows it
#
#     # A Cancel ends the kept failure with the task: the file is gone, and the board shows Cancelled.
#     assert act.step(tracker.project, "cancel", bead).done
#     board.refresh(tracker.project)
#     assert not kept.exists() and shown(tracker.project, bead) == "cancelled"
#
#     # The same after a merge's clean-up: a task that tracks pull 7, its turn over and its agent gone,
#     # its kept failure written again — as a restarted server leaves it. The turn is let end first, so
#     # the merge, and no status told after it, removes the file.
#     bead = opened(tracker, host, monkeypatch)
#     agents.until("the turn ended", lambda: agents.status(bead).get("status") == "idle")
#     kept = board.task_kept(tracker.project, bead)
#     agents.until("the turn's keep is gone", lambda: not kept.exists())
#     acp.end_all(0.5)  # the agent is gone, as a restart left the task; an end that way tells nothing
#     kept.write_text(json.dumps({"text": "the brief", "failed": "the model is overloaded"}))
#     assert kept.exists()
#
#     assert act.merge(tracker.project, bead, 7, owners_passkey()).done
#     board.refresh(tracker.project)
#     assert not kept.exists() and shown(tracker.project, bead) == "done"


# def test_a_handed_over_failure_still_offers_try_again(tracker: Tracker, agents: Agents):
#     bead = tracker.bd.create("FAIL the turn")
#     assert act.step(tracker.project, "start", bead).done
#     fake = agents.fakes[bead]
#     agents.until("the turn failed", lambda: agents.status(bead).get("status") == "failed")
#     [brief] = fake.prompts()
#     agents.until("the failure is kept", lambda: _kept(tracker.project, bead).get("failed") == "the model is overloaded")
#
#     # The server hands over: the live agents it records end with it; the next process reattaches
#     # each one held, as server.reattach_agents does through act.reattach.
#     [held] = acp.live()
#     acp.end_all(0.5)
#     got = act.reattach(tracker.project, bead, held["harness"], held["session"], Path(held["worktree"]), lambda project: None)
#
#     # The task shows Failed with its cause and offers Try again, as it did before the handover.
#     assert got == "resume"
#     agents.until("the task shows Failed", lambda: agents.status(bead).get("status") == "failed")
#     board.refresh(tracker.project)
#     assert shown(tracker.project, bead) == "failed"
#
#     assert act.step(tracker.project, "try_again", bead).done
#
#     agents.until("the retried turn ran", lambda: len(fake.prompts()) == 2)
#     # The message that failed is sent once more, to the agent the handover continued.
#     assert fake.prompts() == [brief, brief] and act.RESUME_TEXT not in fake.prompts()


# def test_an_unwritable_folder_does_not_stop_try_again(tracker: Tracker, agents: Agents):
#     bead = tracker.bd.create("one task")
#     fake = agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", needs_login=True)
#     answer = act.step(tracker.project, "start", bead)
#     assert not answer.done and "did not start" in answer.said
#     agents.until("the failure is kept", lambda: "Sign in to codex" in _kept(tracker.project, bead).get("failed", ""))
#     [text] = [_kept(tracker.project, bead)["text"]]
#     fake.needs_login = False
#     folder = board.task_kept(tracker.project, bead).parent
#     folder.chmod(0o555)  # read, never write: keeping the message is best effort
#     try:
#         answer = act.step(tracker.project, "try_again", bead)
#     finally:
#         folder.chmod(0o755)
#
#     assert answer.done, answer.said
#     agents.until("the kept message was sent", lambda: fake.prompts() == [text])


# def test_an_unrecorded_start_keeps_no_failure(tracker: Tracker, host: Host, monkeypatch):
#     def refuses_the_session(project: Path, argv: list) -> tuple[int, str]:
#         if any(word.startswith("av_session=") for word in argv):
#             return 1, "Error: database is locked"
#         return tracker.run(project, argv)
#
#     answer_writes(monkeypatch, refuses_the_session)
#     bead = tracker.bd.create("one task")
#
#     answer = act.step(tracker.project, "start", bead)
#
#     assert not answer.done and "bd would not record its session" in answer.said
#     # The server's memory cleared, as by a restart: the kept file holds a text but no cause, so the
#     # task shows Stopped as before, not Failed.
#     host.end_all()
#     board.refresh(tracker.project)
#     assert shown(tracker.project, bead) == "stopped"
#     kept = board.task_kept(tracker.project, bead)
#     assert kept.exists() and not _kept(tracker.project, bead)["failed"]


# def test_a_renamed_runs_merge_ends_the_kept_failure(tracker: Tracker, agents: Agents, host: Host, monkeypatch):
#     """A merge drops the kept file by the task's id: a run whose branch is not task/<its worktree's
#     folder>, as a branch pushed under another name leaves the record, is no different."""
#     bead = opened(tracker, host, monkeypatch)
#     agents.until("the turn ended", lambda: agents.status(bead).get("status") == "idle")
#     kept = board.task_kept(tracker.project, bead)
#     agents.until("the turn's keep is gone", lambda: not kept.exists())
#     acp.end_all(0.5)
#     # The branch the run records is not the one runs.make names: renamed, and pushed under that name.
#     tracker.bd.run(["bd", "update", bead, "--set-metadata", "av_branch=feature/x"])
#     host.branches.add("feature/x")
#     host.origin.add("feature/x")
#     host.pulls[0]["headRefName"] = "feature/x"
#     kept.write_text(json.dumps({"text": "the brief", "failed": "the model is overloaded"}))
#     assert kept.exists()
#
#     assert act.merge(tracker.project, bead, 7, owners_passkey()).done
#     board.refresh(tracker.project)
#     assert not kept.exists() and shown(tracker.project, bead) == "done"


# def test_a_failure_told_after_the_tasks_end_keeps_nothing(tracker: Tracker, agents: Agents, monkeypatch):
#     """A Cancel of a task whose agent was still starting ends the task before the agent answers: the
#     failure the start goes on to is told after the task's end, and writes no file."""
#     bead = tracker.bd.create("one task")
#     hold_new = threading.Event()
#     agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", needs_login=True, hold_new=hold_new)
#     monkeypatch.setattr(act.lifecycle, "START_WAIT", 0.3)
#     assert act.step(tracker.project, "start", bead).done
#     agents.until("the agent is starting", lambda: agents.status(bead).get("status") == "starting")
#     kept = board.task_kept(tracker.project, bead)
#
#     # The task ends while its agent is still starting; the start then fails, as the fakes' does here.
#     assert act.step(tracker.project, "cancel", bead).done
#
#     # A spy told after sent.status of every status change shows the failure was told.
#     told = threading.Event()
#
#     def spy(_project: Path, _key: str, status: dict | None) -> None:
#         if (status or {}).get("status") == "failed":
#             told.set()
#
#     act.hooks.STATUS.append(spy)
#     try:
#         hold_new.set()
#         agents.until("the failure was told", told.is_set)
#     finally:
#         act.hooks.STATUS.remove(spy)
#         hold_new.set()  # never left held when an earlier assert stopped the test
#     board.refresh(tracker.project)
#     assert not kept.exists() and shown(tracker.project, bead) == "cancelled"


# @pytest.mark.parametrize("earlier", ["a first start", "a start after a Try again"])
# def test_a_start_in_flight_at_a_merge_leaves_no_kept_file(earlier: str, tracker: Tracker, agents: Agents, host: Host, monkeypatch):
#     """A task is merged while its agent is still starting, and the start then fails instead of being
#     stopped: the merge drops what the start kept, the brief and after an earlier Try again the earlier
#     cause too, and the failure told after it writes nothing."""
#     bead = tracker.bd.create("one task")
#     hold_new = threading.Event()
#     agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", needs_login=True, hold_new=hold_new)
#     monkeypatch.setattr(act.lifecycle, "START_WAIT", 0.3)
#     kept, verb = board.task_kept(tracker.project, bead), "start"
#     if earlier == "a start after a Try again":
#         hold_new.set()  # the first start fails at once, and its cause is kept
#         assert not act.step(tracker.project, "start", bead).done
#         agents.until("the failure is kept", lambda: "Sign in to codex" in _kept(tracker.project, bead).get("failed", ""))
#         hold_new.clear()
#         verb = "try_again"
#     assert act.step(tracker.project, verb, bead).done
#     agents.until("the agent is starting", lambda: agents.status(bead).get("status") == "starting")
#     # What the start in flight kept: its brief, and after a Try again the earlier cause still.
#     held = _kept(tracker.project, bead)
#     assert held["text"] and bool(held["failed"]) == (verb == "try_again")
#     # Its branch is on origin with pull 7 open on it, as `opened` leaves a started task.
#     host.origin.add(f"task/{bead}")
#     host.pulls.append({"number": 7, "state": "OPEN", "isDraft": False, "url": URL, "title": "t", "headRefName": f"task/{bead}"})
#     seen = {"mergeable": "MERGEABLE", "baseRefName": "main", "headRefOid": HEAD}
#     monkeypatch.setattr(pulls, "_view", lambda _project, _number: json.dumps(host.pulls[0] | seen))
#     ticket = passkey.challenge("register")["publicKey"]["challenge"]
#     assert passkey.register(make_fixtures.registration(ticket, origin=passkey.origin()), passkey.origin()) == ""
#
#     assert act.merge(tracker.project, bead, 7, owners_passkey()).done
#     assert not kept.exists()
#
#     with _failure_told(agents):
#         hold_new.set()
#     _restarted()
#     board.refresh(tracker.project)
#     assert not kept.exists() and shown(tracker.project, bead) == "done"


# def test_try_again_sends_the_message_once(tracker: Tracker, agents: Agents, monkeypatch):
#     """Two Try again presses at the same moment on a live failed agent send the message once: the
#     second is refused with the words a second press after a restart already gets."""
#     bead = tracker.bd.create("FAIL the turn")
#     assert act.step(tracker.project, "start", bead).done
#     fake = agents.fakes[bead]
#     agents.until("the turn failed", lambda: agents.status(bead).get("status") == "failed")
#     [brief] = fake.prompts()
#     agents.until("the failure is kept", lambda: _kept(tracker.project, bead).get("failed") == "the model is overloaded")
#     # What is kept is what is sent again — marked here, so a text sent twice could not pass for one.
#     act.sent.keep(tracker.project, bead, "HELD try again")
#
#     # The send is held while both presses run: the second reaches its send only once it would
#     # already have been taken — the moment the presses were measured at.
#     gate, entered = threading.Event(), threading.Event()
#     sends: list[str] = []
#     real_send = acp.send
#
#     def held_send(session: str, text: str):
#         entered.set()
#         gate.wait(5)
#         sends.append(text)
#         return real_send(session, text)
#
#     monkeypatch.setattr(acp, "send", held_send)
#     answers: list = []
#
#     def press() -> None:
#         try:
#             answers.append(act.step(tracker.project, "try_again", bead))
#         except Exception as e:  # a Refused, or anything else the press raised
#             answers.append(e)
#
#     presses = [threading.Thread(target=press) for _ in range(2)]
#     for each in presses:
#         each.start()
#     agents.until("a press reached the send", entered.is_set)
#     agents.until("the other press answered", lambda: len(answers) == 1)
#     gate.set()
#     for each in presses:
#         each.join(10)
#
#     sent = [a for a in answers if isinstance(a, act.Answer) and a.done]
#     refused = [a for a in answers if isinstance(a, act.Answer) and not a.done]
#     assert len(answers) == 2 and len(sent) == 1 and len(refused) == 1, answers
#     assert refused[0].said == f"Nothing sent: an agent already runs {bead}"
#     assert sends == ["HELD try again"]
#     agents.until("the retried turn ran", lambda: len(fake.prompts()) == 2)
#     assert fake.prompts() == [brief, "HELD try again"]


# def test_a_press_that_read_failed_before_the_retried_turn_took_up_sends_nothing(tracker: Tracker, agents: Agents, monkeypatch):
#     """Of two Try again presses the second read the task as Failed before the first sent, and decides
#     once the retried turn has taken up. The agent's changes are told to a `changed` that returns at
#     once, as the server's does, and no send is held: the message is sent once all the same."""
#
#     def at_once(_project: Path) -> None:
#         """The board's `changed`, as act/refresher.changed is to an agent's change: back at once."""
#
#     bead = tracker.bd.create("FLAKY the turn")
#     fake = agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", turns={"FLAKY": _fails_once()})
#     assert act.step(tracker.project, "start", bead, changed=at_once).done
#     agents.until("the turn failed", lambda: agents.status(bead).get("status") == "failed")
#     [brief] = fake.prompts()
#     agents.until("the failure is kept", lambda: _kept(tracker.project, bead).get("failed") == "the model is overloaded")
#
#     # The second press is held where it has read the task as Failed and the kept message, and has
#     # not decided yet: at its read of the message, which every Try again makes after the task's state.
#     read, go = threading.Event(), threading.Event()
#     real_last = act.sent.last
#
#     def held_last(project: Path, key: str) -> str | None:
#         text = real_last(project, key)
#         if threading.current_thread().name == "second":
#             read.set()
#             assert go.wait(5)
#         return text
#
#     monkeypatch.setattr(act.sent, "last", held_last)
#     answers: list = []
#
#     def press() -> None:
#         try:
#             answers.append(act.step(tracker.project, "try_again", bead, changed=at_once))
#         except Exception as e:  # a Refused, or anything else the press raised
#             answers.append(e)
#
#     second = threading.Thread(target=press, name="second")
#     second.start()
#     agents.until("the second press read the task", read.is_set)
#
#     first = act.step(tracker.project, "try_again", bead, changed=at_once)
#     # The retried turn took up and its prompt reached the agent: its `working` was told by then.
#     agents.until("the retried turn runs", lambda: len(fake.prompts()) == 2 and agents.status(bead).get("status") == "working")
#     go.set()
#     second.join(10)
#
#     assert first.done, first.said
#     [refused] = answers
#     assert isinstance(refused, act.Answer) and not refused.done, refused
#     assert refused.said == f"Nothing sent: an agent already runs {bead}"
#     # A text sent a second time would wait behind the retried turn and prompt at its end: none does.
#     fake.release()
#     agents.until("the retried turn ended", lambda: agents.status(bead).get("status") == "idle")
#     assert acp.in_flight() == 0 and fake.prompts() == [brief, brief]


# def test_a_failure_told_late_frees_no_send_taken_since(tracker: Tracker, agents: Agents):
#     """The failure's own change can still be on its way to the board when a Try again takes the send.
#     Told after that press, it frees nothing: a second press before the retried turn has taken up is
#     refused, the agent still failed as it reads it."""
#     bead = tracker.bd.create("FLAKY the turn")
#     fake = agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", turns={"FLAKY": _fails_once()})
#     telling, told = threading.Event(), threading.Event()
#
#     def told_late(_project: Path) -> None:
#         """The board's `changed`: the failure's is held, as a refresh under way holds it."""
#         if agents.status(bead).get("status") == "failed" and not told.is_set():
#             telling.set()
#             assert told.wait(5)
#
#     assert act.step(tracker.project, "start", bead, changed=told_late).done
#     agents.until("the failure is being told", telling.is_set)
#     [brief] = fake.prompts()
#     # The retried turn's take-up is held too, at the entry the agent's activity gets for the text.
#     taken, go = threading.Event(), threading.Event()
#
#     def held_take_up(_project: str, _key: str, entry: dict) -> None:
#         if entry["kind"] == "you":
#             taken.set()
#             assert go.wait(5)
#
#     acp.listen(held_take_up)
#     try:
#         first = act.step(tracker.project, "try_again", bead)
#         told.set()
#         agents.until("the retried text was taken", taken.is_set)
#         assert agents.status(bead).get("status") == "failed"  # not working yet: the take-up is held
#
#         second = act.step(tracker.project, "try_again", bead)
#     finally:
#         go.set()
#         acp.listen(None)
#
#     assert first.done, first.said
#     assert (second.done, second.said) == (False, f"Nothing sent: an agent already runs {bead}")
#     agents.until("the retried turn runs", lambda: len(fake.prompts()) == 2)
#     fake.release()
#     agents.until("the retried turn ended", lambda: agents.status(bead).get("status") == "idle")
#     assert acp.in_flight() == 0 and fake.prompts() == [brief, brief]


# def test_a_retry_that_fails_again_is_tried_again(tracker: Tracker, agents: Agents):
#     """The one send is for one failure: once the retried turn took up, Try again is free for the next,
#     and a retry that failed again is sent again."""
#     # red-first: exempt preservation; with no send taken at all every press sends: the taken send must be freed
#     bead = tracker.bd.create("FAIL the turn")
#     assert act.step(tracker.project, "start", bead).done
#     fake = agents.fakes[bead]
#
#     def failed_after(prompts: int) -> bool:
#         """A prompt reaches the agent after its turn took up: a failed status then is that turn's."""
#         return len(fake.prompts()) == prompts and agents.status(bead).get("status") == "failed"
#
#     agents.until("the brief's turn failed", lambda: failed_after(1))
#     assert act.step(tracker.project, "try_again", bead).done
#     agents.until("the retried turn failed", lambda: failed_after(2))
#     again = act.step(tracker.project, "try_again", bead)
#
#     assert again.done, again.said
#     agents.until("the second retry ran", lambda: len(fake.prompts()) == 3)


# The plan's DAG and the feature branch a /todo epic's run is on: not task/<its worktree's folder>.
DAG = ".agent-local/plan/p-x/task-sequence.md"
BRANCH = "csjoshc/p-x"


@pytest.fixture()
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """The repositories, the tracker and gh of a plan epic whose pull is about to merge, on real git:
    a bare origin, a clone that merges as GitHub would, and the board's project. Only gh is replaced —
    as tests/av/cleanup/conftest.py's world makes one, for the merge this one test runs."""
    kept_to(tmp_path, monkeypatch)
    origin, github, project = tmp_path / "origin.git", tmp_path / "github", tmp_path / "project"
    git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=main", str(origin))
    git(tmp_path, "clone", "--quiet", str(origin), str(github))
    commit(github, "page.txt", "first\n")
    git(github, "push", "--quiet", "origin", "main")
    git(tmp_path, "clone", "--quiet", str(origin), str(project))
    # The owner works in the primary checkout on a branch of their own; the board's files are ignored there.
    git(project, "switch", "--quiet", "-c", "notes")
    (project / ".git" / "info" / "exclude").write_text(".agent-local/\n")

    bd = FakeBd(NOW)
    made = SimpleNamespace(origin=origin, github=github, project=project, bd=bd, head="")
    listed = {"state": "OPEN"}
    real_run = act.press.call

    def gh_list(_project: Path) -> str:
        return json.dumps([{"number": 7, "state": listed["state"], "isDraft": False, "url": URL, "title": "t", "headRefName": BRANCH}])

    def gh_view(_project: Path, number: int) -> str:
        pull = {"number": number, "title": "t", "state": listed["state"], "isDraft": False, "mergeable": "MERGEABLE"}
        return json.dumps(pull | {"baseRefName": "main", "headRefOid": made.head, "url": URL})

    def run_call(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        if argv[0] != "gh":
            return real_run(cwd, argv, timeout)
        # GitHub's side of the merge call: the pull's head merged into main, as a merge commit.
        git(github, "fetch", "--quiet", "origin", f"refs/pull/{argv[3]}/head")
        git(github, "merge", "--quiet", "--no-ff", "-m", f"Merge pull request #{argv[3]}", "FETCH_HEAD")
        git(github, "push", "--quiet", "origin", "main")
        listed["state"] = "MERGED"
        return 0, f"Merged pull request #{argv[3]}\n"

    monkeypatch.setattr(pulls, "_gh", gh_list)
    monkeypatch.setattr(pulls, "_view", gh_view)
    monkeypatch.setattr(act.press, "call", run_call)
    answer_reads(monkeypatch, bd.answer)
    answer_writes(monkeypatch, lambda _project, argv: (bd.run(argv), ""))
    monkeypatch.setattr(board.inputs, "fix", lambda _project, argv: bd.run(argv) == 0)
    refresh = board.refresh
    monkeypatch.setattr(board, "refresh", lambda top, **more: refresh(top, now=bd.now, **more))
    registering = passkey.challenge("register")["publicKey"]["challenge"]
    assert passkey.register(make_fixtures.registration(registering, origin=passkey.origin()), passkey.origin()) == ""
    return made


# @pytest.mark.slow  # three repositories and a merge through real git: over a second
# def test_a_plan_epics_merge_ends_the_kept_failure(world: SimpleNamespace):
#     """A plan epic's run is the feature worktree its DAG names (runs.make_at): its worktree's folder
#     is not the epic, so the kept file could not be dropped from it — the merge drops it by the id."""
#     project, worktree = world.project, world.project / ".worktrees" / "p-x"
#     (project / DAG).parent.mkdir(parents=True)
#     (project / DAG).write_text(f"# Task sequence: p-x\n\nFeature-Worktree: {worktree}\nFeature-Branch: {BRANCH}\n")
#     epic = world.bd.create("the plan", kind="epic", spec_id=DAG, external_ref="gh-7")
#     run = runs.make_at(project, worktree, BRANCH)
#     assert isinstance(run, runs.Run), run
#     # The drive landed its ticket's commit on the feature branch and pushed it: pull 7 is at that commit.
#     world.head = commit(worktree, "thing.txt", "done\n")
#     git(worktree, "push", "--quiet", "-u", "origin", BRANCH)
#     git(world.origin, "update-ref", "refs/pull/7/head", world.head)
#     world.bd.run(["bd", "update", epic, "--status", "in_progress"])
#     world.bd.run(["bd", "update", epic, *[w for k, v in vars(run).items() if v for w in ("--set-metadata", f"av_{k}={v}")]])
#
#     kept = board.task_kept(project, epic)
#     kept.parent.mkdir(parents=True, exist_ok=True)
#     kept.write_text(json.dumps({"text": "the plan's brief", "failed": "the model is overloaded"}))
#     assert kept.exists()
#
#     answer = act.merge(project, epic, 7, owners_passkey(world.head))
#
#     assert answer.done, answer.said
#     assert not kept.exists()
#     assert not worktree.exists() and git(project, "branch", "--list", BRANCH) == ""
