"""act/autocontinue.py: a turn that ends by itself with no pull request and no question is continued,
three times at most. `agents` runs the real acp over a fake agent per bead and `host` keeps runs, gh
and the tracker in memory; the shared host caps the continue at 0, so every test here raises it back
to its own bound (the `continues` fixture). Pure: no process starts.
"""

import shutil
import threading
import time
from pathlib import Path

import make_fixtures
import pytest
from act_support import HEAD, URL, Agents, Host, Tracker, meta, opened, publish_pull, shown, shown_view
from avlib import acp, act, passkey, pulls, runs
from avlib.acp import client
from avlib.board import paths
from fake_acp import FakeAgent
from fake_bd import answer_reads

pytestmark = pytest.mark.pure


@pytest.fixture()
def continues(host: Host, monkeypatch: pytest.MonkeyPatch) -> int:
    """The continue on at the real cap of three: the shared host left it at 0 for every test that
    does not ask."""
    monkeypatch.setattr(act.autocontinue, "AUTO_CONTINUES", 3)
    monkeypatch.setattr(runs, "CONTINUES_CAP", 3, raising=False)  # the board's chip reads the same cap
    return 3


def _said(text: str, hold: bool = False):
    """A turn's script: the agent says `text` as its last message and ends its own turn, holding the
    turn for `fake.release()` first when `hold`."""

    def turn(fake, process):
        if text:
            fake.update(process, {"sessionUpdate": "agent_message_chunk",
                                  "content": {"type": "text", "text": text}})
        return fake.held() if hold else "end_turn"

    return turn


def _prompts(agents: Agents, bead: str) -> list[str]:
    return agents.fakes[bead].prompts()


def test_a_turn_that_ends_with_nothing_asked_is_continued(tracker: Tracker, host: Host, agents: Agents,
                                                        continues: int, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(act.autocontinue, "AUTO_CONTINUES", 1)
    bead = tracker.bd.create("REPORT progress")
    agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", turns={"REPORT": _said("Half of it is done.")})
    assert act.step(tracker.project, "start", bead).done

    agents.until("the continue is prompted", lambda: len(_prompts(agents, bead)) == 2)

    # Prompted once, as a Reply is prompted, and the turn it runs ends as quietly: the cap stops it.
    assert act.autocontinue.AUTO_CONTINUE_TEXT in _prompts(agents, bead)[1]
    agents.until("the continue's own turn ends", lambda: agents.status(bead) == {"status": "idle"})
    assert len(_prompts(agents, bead)) == 2


def test_the_fourth_quiet_end_needs_you(tracker: Tracker, host: Host, agents: Agents, continues: int):
    bead = tracker.bd.create("REPORT progress")
    agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", turns={"REPORT": _said("Half of it is done.")})
    assert act.step(tracker.project, "start", bead).done
    fake = agents.fakes[bead]

    agents.until("three continues are prompted", lambda: len(fake.prompts()) == 1 + continues)
    agents.until("the third continue's turn ends", lambda: agents.status(bead) == {"status": "idle"})
    agents.until("the board shows Needs you", lambda: shown(tracker.project, bead) == "needs_you")

    # The fourth quiet end sent nothing: the brief and the three continues are all it was prompted.
    # Half a second is long enough for a continue the cap failed to stop to arrive.
    # red-first: exempt pins the cap the code already had; the wait is what the missing cap check lacked
    end = time.monotonic() + 0.5
    while time.monotonic() < end and len(fake.prompts()) == 4:
        time.sleep(0.01)
    assert len(fake.prompts()) == 4
    assert all(act.autocontinue.AUTO_CONTINUE_TEXT in prompt for prompt in fake.prompts()[1:])



def test_exhaustion_chip_carries_last_message(tracker: Tracker, host: Host, agents: Agents, continues: int):
    bead = tracker.bd.create("REPORT progress")
    agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", turns={"REPORT": _said("Half of it is done.")})
    assert act.step(tracker.project, "start", bead).done

    # The fourth quiet end sends nothing; the feed says why, carrying the last message and the count.
    agents.until("the cap is labelled", lambda: any(
        entry["kind"] == "turn" and "exhausted" in entry["text"]
        for entry in acp.activity(tracker.project, bead)))
    [chip] = [entry["text"] for entry in acp.activity(tracker.project, bead)
              if entry["kind"] == "turn" and "exhausted" in entry["text"]]

    assert runs.continues(tracker.bd.beads[bead]) == continues
    assert "Half of it is done." in chip
    assert str(continues) in chip

    # And the drawer head's chip, not the feed alone, carries both.
    agents.until("the head chip says it", lambda: "continues exhausted" in shown_view(tracker.project, bead)["label"])
    assert shown_view(tracker.project, bead)["label"] == (
        f"Needs you, continues exhausted ({continues}): Half of it is done.")


def _merge(tracker: Tracker, bead: str) -> act.Answer:
    """Merge pull request 7, which `opened` put on `bead`, confirmed by the owner's passkey."""
    ticket = passkey.challenge("merge", ("o/r", 7, HEAD))["challenge"]
    passkey.deliver(ticket, make_fixtures.assertion(ticket, origin=passkey.origin(), count=1))
    return act.merge(tracker.project, bead, 7, ticket)


def test_an_update_does_not_restart_the_continue_over_a_question(tracker: Tracker, host: Host, agents: Agents,
                                                                 continues: int, monkeypatch: pytest.MonkeyPatch):
    merged = opened(tracker, host, monkeypatch)
    bead = tracker.bd.create("QUERY its turn")
    agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", turns={
        "QUERY": _said("Which way should I take?"),
        "merged": _said("The update is in."),
    })
    assert act.step(tracker.project, "start", bead).done
    fake = agents.fakes[bead]

    agents.until("the first turn ends asking", lambda: agents.status(bead) == {"status": "idle", "asks": True})
    agents.until("the board shows Needs you", lambda: shown(tracker.project, bead) == "needs_you")

    assert _merge(tracker, merged).done

    # The merge's update is prompted, and its turn ends with a statement.
    agents.until("the update's turn ends", lambda: agents.status(bead) == {"status": "idle"})
    agents.until("the board shows Needs you", lambda: shown(tracker.project, bead) == "needs_you")

    # The turn before it ended with a question, so the update's turn is continued never: half a second is
    # long enough for a continue to arrive.
    end = time.monotonic() + 0.5
    while time.monotonic() < end and len(fake.prompts()) == 2:
        time.sleep(0.01)
    assert len(fake.prompts()) == 2
    assert "Main moved" in fake.prompts()[1]
    assert all(act.autocontinue.AUTO_CONTINUE_TEXT not in prompt for prompt in fake.prompts())



def test_a_question_is_not_continued_and_starts_the_count_again(tracker: Tracker, host: Host,
                                                                agents: Agents, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(act.autocontinue, "AUTO_CONTINUES", 2)
    bead = tracker.bd.create("REPORT progress")
    agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", turns={
        "REPORT": _said("Half of it is done."),
        "QUERY": _said("Which way should I take?"),
        "PLAIN": _said("More of it is done."),
    })
    assert act.step(tracker.project, "start", bead).done
    fake = agents.fakes[bead]
    session = meta(tracker, bead)["av_session"]

    agents.until("two continues ran", lambda: len(fake.prompts()) == 3)
    agents.until("the second continue's turn ends", lambda: agents.status(bead) == {"status": "idle"})

    # A turn that ends with a question sends nothing and starts the count again.
    assert acp.send(session, "QUERY now") is None
    agents.until("the question's turn ends", lambda: agents.status(bead) == {"status": "idle", "asks": True})
    monkeypatch.setattr(act.autocontinue, "AUTO_CONTINUES", 3)
    assert acp.send(session, "PLAIN next") is None

    agents.until("three more continues ran", lambda: len(fake.prompts()) == 8)
    agents.until("the last continue's turn ends", lambda: agents.status(bead) == {"status": "idle"})

    assert fake.prompts()[3:5] == ["QUERY now", "PLAIN next"]
    assert all(act.autocontinue.AUTO_CONTINUE_TEXT in prompt for prompt in (*fake.prompts()[1:3], *fake.prompts()[5:8]))



def test_a_turn_that_opened_its_pull_request_is_not_continued(tracker: Tracker, host: Host,
                                                            agents: Agents, continues: int,
                                                            monkeypatch: pytest.MonkeyPatch):
    # The keep the server gives the cache stays on: a continue judged on the kept answer, not gh's,
    # is a wrong one, and the wait below is long enough to see it prompted.
    monkeypatch.setattr(pulls, "KEEP", 55.0)
    asked = threading.Event()
    real_now = pulls.now

    def now(project: Path) -> dict | None:
        asked.set()
        return real_now(project)

    monkeypatch.setattr(pulls, "now", now)
    bead = tracker.bd.create("WORK it")
    agents.fakes[bead] = FakeAgent(session=f"sess-{bead}",
                                 turns={"WORK": _said("The pull request is up.", hold=True)})
    assert act.step(tracker.project, "start", bead).done
    fake = agents.fakes[bead]
    agents.until("the turn spoke, so the script is holding it",
                 lambda: any(e.get("kind") == "agent" for e in acp.activity(tracker.project, bead)))

    # The board's kept answer was read before the turn opened its pull request, and holds none.
    cache = paths.page_path(tracker.project).with_name(pulls.CACHE)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text("[]")
    host.pulls.append({"number": 7, "state": "OPEN", "isDraft": False, "url": URL, "title": "t",
                       "headRefName": f"task/{bead}"})
    fake.release()

    agents.until("the turn ends", lambda: agents.status(bead) == {"status": "idle"})
    agents.until("the turn's end asked the pull requests, past the kept answer", asked.is_set)
    end = time.monotonic() + 0.5
    while time.monotonic() < end and len(fake.prompts()) == 1:
        time.sleep(0.01)
    assert len(fake.prompts()) == 1



def test_a_question_during_the_pull_check_sends_nothing(tracker: Tracker, host: Host, agents: Agents,
                                                        continues: int, monkeypatch: pytest.MonkeyPatch):
    # gh's answer takes a moment: the user replies meanwhile, and the reply's turn ends asking.
    asking, answer = threading.Event(), threading.Event()
    real_now = pulls.now

    def now(project: Path) -> dict | None:
        asking.set()
        assert answer.wait(5), "the test let gh go on"
        return real_now(project)

    monkeypatch.setattr(pulls, "now", now)
    bead = tracker.bd.create("REPORT progress")
    agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", turns={
        "REPORT": _said("Half of it is done."),
        "QUERY": _said("Which way should I take?"),
    })
    assert act.step(tracker.project, "start", bead).done
    fake = agents.fakes[bead]

    agents.until("the quiet end's check is asking gh", asking.is_set)
    replied = act.reply(tracker.project, bead, "QUERY which way?")
    assert replied["done"] and replied["agentConnected"]
    agents.until("the reply's turn ends asking", lambda: agents.status(bead) == {"status": "idle", "asks": True})

    # The end the worker judged is no longer the task's last end: nothing is sent after the question.
    answer.set()
    end = time.monotonic() + 0.5
    while time.monotonic() < end and len(fake.prompts()) == 2:
        time.sleep(0.01)
    assert len(fake.prompts()) == 2
    assert all(act.autocontinue.AUTO_CONTINUE_TEXT not in prompt for prompt in fake.prompts())



def test_a_newer_quiet_end_during_the_pull_check_sends_nothing(tracker: Tracker, host: Host, agents: Agents,
                                                               continues: int, monkeypatch: pytest.MonkeyPatch):
    # gh's answer takes a moment: the user replies meanwhile, and the reply's turn ends quietly, so
    # the task's last end is no longer the judged one. Its own check earns the newer end nothing:
    # the answer that arrives names the pull request already.
    # red-first: exempt pins the last-end compare the code already had; without it this case fails
    asking, answer = threading.Event(), threading.Event()
    real_now = pulls.now
    first = True

    def now(project: Path) -> dict | None:
        nonlocal first
        asking.set()
        if first:
            first = False
            assert answer.wait(5), "the test let gh go on"
            return {}
        return real_now(project)

    monkeypatch.setattr(pulls, "now", now)
    bead = tracker.bd.create("REPORT progress")
    agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", turns={"REPORT": _said("Half of it is done.")})
    assert act.step(tracker.project, "start", bead).done
    fake = agents.fakes[bead]

    agents.until("the quiet end's check is asking gh", asking.is_set)
    host.pulls.append({"number": 7, "state": "OPEN", "isDraft": False, "url": URL, "title": "t",
                       "headRefName": f"task/{bead}"})
    replied = act.reply(tracker.project, bead, "Keep going, it is not done.")
    assert replied["done"] and replied["agentConnected"]
    agents.until("the reply is prompted", lambda: len(fake.prompts()) == 2)
    agents.until("the reply's turn ends quietly", lambda: agents.status(bead) == {"status": "idle"})
    answer.set()

    # The end the worker judged is no longer the task's last end: nothing is sent for it, and the
    # newer end's own check sends nothing either, the pull request being up.
    end = time.monotonic() + 0.5
    while time.monotonic() < end and len(fake.prompts()) == 2:
        time.sleep(0.01)
    assert len(fake.prompts()) == 2
    assert all(act.autocontinue.AUTO_CONTINUE_TEXT not in prompt for prompt in fake.prompts())



def test_a_question_between_the_status_and_end_reads_sends_nothing(tracker: Tracker, host: Host,
                                                                   agents: Agents, continues: int,
                                                                   monkeypatch: pytest.MonkeyPatch):
    # The read of the last end takes a moment: the user replies meanwhile, and the reply's turn ends
    # asking, so the end read answers the question's own while the status read before it is the quiet
    # one's. Only the status read again under the lock still says the task moved on.
    # red-first: exempt pins the status compare the code already had; without it this case fails
    reading, read = threading.Event(), threading.Event()
    real_activity = acp.activity
    first = True

    def activity(project: Path, bead: str) -> list[dict]:
        nonlocal first
        reading.set()
        if first:
            first = False
            assert read.wait(5), "the test let the read go on"
        return real_activity(project, bead)

    monkeypatch.setattr(acp, "activity", activity)
    bead = tracker.bd.create("REPORT progress")
    agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", turns={
        "REPORT": _said("Half of it is done."),
        "QUERY": _said("Which way should I take?"),
    })
    assert act.step(tracker.project, "start", bead).done
    fake = agents.fakes[bead]

    agents.until("the quiet end's check is reading the last end", reading.is_set)
    replied = act.reply(tracker.project, bead, "QUERY which way?")
    assert replied["done"] and replied["agentConnected"]
    agents.until("the reply is prompted", lambda: len(fake.prompts()) == 2)
    agents.until("the reply's turn ends asking", lambda: agents.status(bead) == {"status": "idle", "asks": True})
    read.set()

    # The status judged was before the question; the end judged is the question's own: nothing is sent.
    end = time.monotonic() + 0.5
    while time.monotonic() < end and len(fake.prompts()) == 2:
        time.sleep(0.01)
    assert len(fake.prompts()) == 2
    assert all(act.autocontinue.AUTO_CONTINUE_TEXT not in prompt for prompt in fake.prompts())



def test_a_task_closed_during_the_pull_check_gets_nothing(tracker: Tracker, host: Host, agents: Agents,
                                                          continues: int, monkeypatch: pytest.MonkeyPatch):
    # gh's answer takes a moment: the task is closed in the tracker meanwhile.
    asking, answer = threading.Event(), threading.Event()
    real_now = pulls.now

    def now(project: Path) -> dict | None:
        asking.set()
        assert answer.wait(5), "the test let gh go on"
        return real_now(project)

    monkeypatch.setattr(pulls, "now", now)
    bead = tracker.bd.create("REPORT progress")
    agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", turns={"REPORT": _said("Half of it is done.")})
    assert act.step(tracker.project, "start", bead).done
    fake = agents.fakes[bead]

    agents.until("the quiet end's check is asking gh", asking.is_set)
    assert tracker.bd.run(["bd", "close", bead, "--reason", "done"]) == 0
    answer.set()

    # The task was live when the check began but is closed now: nothing is sent after all.
    end = time.monotonic() + 0.5
    while time.monotonic() < end and len(fake.prompts()) == 1:
        time.sleep(0.01)
    assert len(fake.prompts()) == 1
    assert act.autocontinue.AUTO_CONTINUE_TEXT not in "".join(fake.prompts())




def test_a_tracker_that_cannot_be_read_during_the_pull_check_sends_nothing(tracker: Tracker, host: Host, agents: Agents,
                                                                          continues: int, monkeypatch: pytest.MonkeyPatch,
                                                                          capsys: pytest.CaptureFixture[str]):
    # gh's answer takes a moment: the tracker stops answering meanwhile.
    asking, answer = threading.Event(), threading.Event()
    real_now = pulls.now

    def now(project: Path) -> dict | None:
        asking.set()
        assert answer.wait(5), "the test let gh go on"
        return real_now(project)

    monkeypatch.setattr(pulls, "now", now)
    bead = tracker.bd.create("REPORT progress")
    agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", turns={"REPORT": _said("Half of it is done.")})
    assert act.step(tracker.project, "start", bead).done
    fake = agents.fakes[bead]

    agents.until("the quiet end's check is asking gh", asking.is_set)
    read = tracker.read
    answer_reads(monkeypatch, lambda project, *args: None if args == ("export",) else read(project, *args))
    answer.set()

    # The task's status cannot be read again: nothing is sent, and the log says why, once.
    out, end = "", time.monotonic() + 5
    while time.monotonic() < end and "could not be read" not in out:
        out += capsys.readouterr().out
        time.sleep(0.01)
    assert [line for line in out.splitlines() if line.startswith(f"av: {bead}:")] == [
        f"av: {bead}: no continue was sent: the project's tracker could not be read."]
    assert len(fake.prompts()) == 1
    assert act.autocontinue.AUTO_CONTINUE_TEXT not in "".join(fake.prompts())


def test_a_reply_starts_the_count_again(tracker: Tracker, host: Host, agents: Agents,
                                        monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(act.autocontinue, "AUTO_CONTINUES", 2)
    bead = tracker.bd.create("REPORT progress")
    agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", turns={"REPORT": _said("Half of it is done.")})
    assert act.step(tracker.project, "start", bead).done
    fake = agents.fakes[bead]

    agents.until("two continues ran", lambda: len(fake.prompts()) == 3)
    agents.until("the second continue's turn ends", lambda: agents.status(bead) == {"status": "idle"})

    answer = act.reply(tracker.project, bead, "Keep going, it is not done.")
    assert answer["done"] and answer["agentConnected"]
    monkeypatch.setattr(act.autocontinue, "AUTO_CONTINUES", 3)

    agents.until("three more continues ran", lambda: len(fake.prompts()) == 3 + 1 + 3)
    agents.until("the last continue's turn ends", lambda: agents.status(bead) == {"status": "idle"})

    # The reply, then three continues: the count began again at what the user sent.
    assert "Keep going" in fake.prompts()[3]
    assert all(act.autocontinue.AUTO_CONTINUE_TEXT in prompt for prompt in fake.prompts()[4:])



def test_only_a_turn_the_agent_ended_is_continued(tracker: Tracker, host: Host, agents: Agents,
                                                  continues: int, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(client, "SILENT", 0.05)
    ends = {
        "LONG": lambda fake, process: "max_tokens",
        "NOPE": lambda fake, process: "refusal",
        "BOOM": lambda fake, process: {"code": -32603, "message": "the model is overloaded"},
    }
    for word, script in ends.items():
        bead = tracker.bd.create(f"{word} its turn")
        agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", turns={word: script})
        assert act.step(tracker.project, "start", bead).done
        agents.until(f"{bead}'s turn ends", lambda bead=bead: agents.status(bead).get("status") in ("idle", "failed"))
        assert len(_prompts(agents, bead)) == 1

    # A cancel is no more the agent's end: a text sent past a silent turn's mark cancels it, and the
    # scripted turn the cancel lets through ends cut off and sends nothing either.
    bead = tracker.bd.create("HANG on the first line")
    agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", turns={"HUSH": lambda f, p: "max_tokens"})
    assert act.step(tracker.project, "start", bead).done
    fake = agents.fakes[bead]
    agents.until("the turn is silent", lambda: "silent" in agents.status(bead))

    assert acp.send(meta(tracker, bead)["av_session"], "HUSH now") is None
    agents.until("the scripted end passes",
                 lambda: agents.status(bead) == {"status": "idle", "reason": "max_tokens"})
    assert fake.prompts()[-1:] == ["HUSH now"] and len(fake.prompts()) == 2

    for each in agents.fakes.values():
        assert all(act.autocontinue.AUTO_CONTINUE_TEXT not in prompt for prompt in each.prompts())



def _reviewer(agents: Agents, bead: str, **kwargs) -> FakeAgent:
    """The fake the next reviewer's spawn uses: `agents` makes one per worktree, named for it."""
    agents.fakes[f"review-{bead}"] = FakeAgent(session=f"sess-review-{bead}", **kwargs)
    return agents.fakes[f"review-{bead}"]


def _git(host: Host, calls: list[list[str]]):
    """act.press.call for this test: the worktree a review makes and removes is a real directory, and
    every other call is answered as Host answers it."""

    def ran(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        calls.append(argv)
        if argv[:3] == ["git", "worktree", "add"]:
            Path(argv[4]).mkdir(parents=True, exist_ok=True)
            return 0, ""
        if argv[:3] == ["git", "worktree", "remove"]:
            shutil.rmtree(argv[3], ignore_errors=True)
            return 0, ""
        return host.run(cwd, argv, timeout)

    return ran


def test_a_reviewer_is_never_continued(tracker: Tracker, host: Host, agents: Agents, continues: int,
                                     monkeypatch: pytest.MonkeyPatch):
    # As `opened`, but the pull request is up before the brief's turn can end: an end judged while
    # the request was not yet listed is continued, by design, so seeding it first fixes the count.
    bead = tracker.bd.create("one task")
    publish_pull(host, bead, monkeypatch)
    ticket = passkey.challenge("register")["publicKey"]["challenge"]
    assert passkey.register(make_fixtures.registration(ticket, origin=passkey.origin()), passkey.origin()) == ""
    assert act.step(tracker.project, "start", bead).done
    calls: list[list[str]] = []
    monkeypatch.setattr(act.press, "call", _git(host, calls))
    fake = _reviewer(agents, bead, turns={"Review": _said("Findings posted.")})
    assert act.step(tracker.project, "review", bead).done

    agents.until("the review's follow-up reached the task's agent",
                 lambda: any("Run pr-fix" in prompt for prompt in _prompts(agents, bead)))

    # The reviewer was ended: it was never sent the continue text.
    agents.until("the reviewer is ended", lambda: agents.status(f"{bead}:review") == {})
    assert len(fake.prompts()) == 1
    assert act.autocontinue.AUTO_CONTINUE_TEXT not in fake.prompts()[0]

    # The task's agent got the review's follow-up once, and no continue: its pull request was up
    # before any end of its turns was judged.
    prompts = _prompts(agents, bead)
    assert len([p for p in prompts if "Run pr-fix" in p]) == 1
    assert len([p for p in prompts if act.autocontinue.AUTO_CONTINUE_TEXT in p]) == 0



def test_no_answer_from_gh_continues_nothing(tracker: Tracker, host: Host, agents: Agents,
                                             continues: int, monkeypatch: pytest.MonkeyPatch):
    # gh itself gives no answer: pulls.now reads that as None, never as an empty list, so an end
    # judged on a question gh did not answer sends nothing. pulls.now itself runs as written; only
    # _gh is told to fail, and the wait is what `asked` is for.
    # red-first: exempt pins the no-answer rule the code already had; only the patched seam moved
    monkeypatch.setattr(pulls, "_gh", lambda project: None)
    asked = threading.Event()
    real_now = pulls.now

    def now(project: Path) -> dict | None:
        asked.set()
        return real_now(project)

    monkeypatch.setattr(pulls, "now", now)
    bead = tracker.bd.create("REPORT progress")
    agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", turns={"REPORT": _said("Half of it is done.")})
    assert act.step(tracker.project, "start", bead).done
    fake = agents.fakes[bead]

    agents.until("the turn's end asked the pull requests", asked.is_set)
    agents.until("the board shows Needs you", lambda: shown(tracker.project, bead) == "needs_you")

    end = time.monotonic() + 0.5
    while time.monotonic() < end and len(fake.prompts()) == 1:
        time.sleep(0.01)
    assert len(fake.prompts()) == 1



def test_a_queued_reply_goes_before_any_continue(tracker: Tracker, host: Host, agents: Agents,
                                                 monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(act.autocontinue, "AUTO_CONTINUES", 1)
    bead = tracker.bd.create("HELD work")
    agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", turns={"HELD": _said("On it.", hold=True)})
    assert act.step(tracker.project, "start", bead).done
    fake = agents.fakes[bead]
    agents.until("the turn spoke, so the script is holding it",
                 lambda: any(e.get("kind") == "agent" for e in acp.activity(tracker.project, bead)))

    answer = act.reply(tracker.project, bead, "Go on without me.")
    assert answer["done"] and answer["agentConnected"]
    fake.release()

    agents.until("the reply is the next prompt", lambda: len(fake.prompts()) >= 2)
    assert "Go on without me." in fake.prompts()[1]
    assert act.autocontinue.AUTO_CONTINUE_TEXT not in fake.prompts()[1]

    # The end the reply waited behind earned no continue at all; the reply's own end earns the one.
    agents.until("the continue follows the reply's end", lambda: len(fake.prompts()) == 3)
    assert act.autocontinue.AUTO_CONTINUE_TEXT in fake.prompts()[2]



@pytest.mark.slow
@pytest.mark.timing
def test_a_slow_tracker_read_holds_up_no_other_task(tracker: Tracker, host: Host, agents: Agents,
                                                    continues: int, monkeypatch: pytest.MonkeyPatch):
    # red-first: exempt only its tier markers changed; what it asserts is as before
    # The tracker read the continue makes before it sends takes a moment: held under the lock it made
    # the one status teller thread wait as long as the read, for every task.
    delay = 1.0
    reading = threading.Event()
    real_held = act.press.beads

    def held(project: Path) -> dict:
        reading.set()
        time.sleep(delay)
        return real_held(project)

    monkeypatch.setattr(act.press, "beads", held)
    bead = tracker.bd.create("REPORT progress")
    agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", turns={"REPORT": _said("Half of it is done.")})
    assert act.step(tracker.project, "start", bead).done
    fake = agents.fakes[bead]

    # An asks status for another task takes the same lock through `reset`: it answers at once, well
    # under the read's own delay, the lock covering memory reads alone.
    agents.until("the quiet end's check is reading the tracker", reading.is_set)
    # The asks status is another task's, a bead the tracker holds: its one kept key is written.
    other = tracker.bd.create("another task")
    began = time.monotonic()
    act.autocontinue.status(tracker.project, other, {"status": "idle", "asks": True})
    told = time.monotonic() - began

    agents.until("the continue is prompted", lambda: len(fake.prompts()) == 2)
    assert told < delay / 2
