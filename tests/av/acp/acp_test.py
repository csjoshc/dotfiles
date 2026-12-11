"""The supervisor (acp/supervisor.py) against the in-process fake agent (fake_acp.py). Pure: no process starts."""


import threading
import time

import pytest
from acp_support import SOON, start, status, until
from avlib.acp import client, harnesses, supervisor
from fake_acp import CRASH_TAIL, FakeAgent

pytestmark = pytest.mark.pure


def test_the_supervisor_exports_only_what_it_defines():
    # The supervisor exports its own names only: names its submodules define (client,
    # harnesses, permissions) are imported from there, never re-exported here.
    exported = set(supervisor.__all__)
    assert exported.isdisjoint({
        "Agent", "AgentSpec", "CANCEL_WAIT", "Callbacks", "DEFAULT_HARNESS", "HARNESSES",
        "Harness", "TERM_WAIT", "UNPROVEN", "card", "project_key",
    })
    assert {"Refusal", "SETUP_WAIT", "STATUSES", "start", "resume", "statuses", "listen"} <= exported


def test_start_opens_one_session_in_the_worktree_with_the_brief(fake, task):
    session = start(task, "Fix the bug in parse().")

    assert session == "sess-1"
    until("the brief is prompted", lambda: fake.prompts())
    assert fake.methods()[:2] == ["initialize", "session/new"]
    assert fake.methods().count("session/new") == 1
    new = dict(fake.seen)["session/new"]
    assert new["cwd"] == str(task["worktree"]) and new["mcpServers"] == []
    assert fake.prompts() == ["Fix the bug in parse()."]
    assert dict(fake.seen)["initialize"]["protocolVersion"] == 1


def test_a_failed_start_keeps_the_cause_it_already_has(fake, task):
    # The start's own timeout may fail the agent before session/new answers: that answer must not
    # overwrite the cause that says why the process is being killed.
    agent = client.Agent(client.AgentSpec(task["project"], task["bead"], task["worktree"], "devin"), fake.spawn(None, task["worktree"]))
    agent._fail("the agent did not start within 600 s")

    refused = supervisor._failed(agent, {"error": {"message": "session/new had no answer"}})

    assert agent.state == {"status": "failed", "cause": "the agent did not start within 600 s"}
    assert refused.said == "the agent did not start within 600 s"


def test_status_follows_the_session_updates(monkeypatch, task):
    hold = threading.Event()
    fake = FakeAgent(hold_new=hold)
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)
    try:
        began = threading.Thread(target=start, args=(task, "WAIT on the tests"))
        began.start()
        until("session/new is asked", lambda: "session/new" in fake.methods())
        assert status(task) == {"status": "starting"}
        hold.set()
        began.join(SOON)

        until("the tool call shows", lambda: status(task) == {"status": "working", "detail": "Run the tests again"})
        fake.release()
        until("the turn ends", lambda: status(task) == {"status": "idle"})

        supervisor.send("sess-1", "PLAN the fix")
        until("the plan step shows", lambda: status(task) == {"status": "working", "detail": "Write the fix"})
        fake.release()
        until("the turn ends", lambda: status(task) == {"status": "idle"})
    finally:
        supervisor.end_all(0.5)



@pytest.mark.parametrize("marker", ["FAIL", "REFUSE", "CRASH"])
def test_a_failed_turn_is_failed_with_the_agents_own_words(fake, task, marker):
    expected = {
        "FAIL": "the model is overloaded",
        "REFUSE": "the agent refused to continue",
        "CRASH": " ".join(CRASH_TAIL.split())[:300],
    }[marker]

    start(task, f"{marker} now")

    until("the turn fails", lambda: (status(task) or {}).get("status") == "failed")
    cause = status(task)["cause"]
    assert cause == expected
    assert "\n" not in cause and len(cause) <= 300



def test_an_agent_that_needs_a_login_fails_the_start_and_says_how(monkeypatch, task):
    fake = FakeAgent(needs_login=True)
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)

    said = start(task, harness="opencode")

    assert said == supervisor.Refusal("Sign in to opencode in a terminal, then press Try again.")
    assert status(task) == {"status": "failed", "cause": "Sign in to opencode in a terminal, then press Try again."}
    assert "authenticate" not in fake.methods()
    assert fake.process.ended.is_set()



def test_stop_cancels_the_turn_answers_open_requests_and_ends_the_process(fake, task):
    session = start(task, "ASK before deleting")
    until("the permission shows", lambda: (status(task) or {}).get("status") == "waiting")
    assert status(task)["request"]["title"] == "Delete the build folder"

    assert supervisor.stop(session) is None

    cancel = fake.methods().index("session/cancel")
    answers = [(i, said) for i, (method, said) in enumerate(fake.seen) if method == "answer"]
    assert answers == [(answers[0][0], {"outcome": {"outcome": "cancelled"}})] and answers[0][0] > cancel
    assert fake.process.ended.is_set()
    assert status(task) is None and not supervisor.holds(session)



def test_release_ends_the_hold_before_the_terminal_takes_the_session(fake, task):
    # red-first: exempt preservation; release came with Stop, and Open in terminal now relies on its order and its pid.
    session = start(task, "WAIT on the tests")
    until("the turn runs", lambda: (status(task) or {}).get("status") == "working")

    pid = supervisor.release(session)

    # By the time it answers, the turn was cancelled and the process that held the session has ended.
    assert pid == fake.process.pid and fake.process.ended.is_set()
    assert "session/cancel" in fake.methods() and not supervisor.holds(session) and status(task) is None
    assert supervisor.release(session) == supervisor.Refusal(f"no agent of this server holds {session}")



def test_resume_uses_session_resume_else_session_load(monkeypatch, task):
    resumable = FakeAgent()
    monkeypatch.setattr(supervisor, "_spawn", resumable.spawn)
    session = start(task, "first")
    until("the first turn ends", lambda: status(task) == {"status": "idle"})
    supervisor.stop(session)

    assert supervisor.resume(client.AgentSpec(task["project"], "p-1", task["worktree"], "opencode"), "sess-1", "carry on") == ("sess-1", "resume")
    until("the text is prompted", lambda: resumable.prompts() == ["first", "carry on"])
    assert len(resumable.spawned) == 2 and resumable.spawned[1][0].poll() is None
    assert dict(resumable.seen)["session/resume"]["sessionId"] == "sess-1"
    assert "session/load" not in resumable.methods()
    supervisor.end_all(0.5)

    loadable = FakeAgent(resume=False)
    monkeypatch.setattr(supervisor, "_spawn", loadable.spawn)
    seen = []
    resumed = supervisor.resume(client.AgentSpec(task["project"], "p-1", task["worktree"], "opencode",
                                client.Callbacks(on_change=lambda bead: seen.append(status(task)))), "sess-1")
    assert resumed == ("sess-1", "load")
    assert dict(loadable.seen)["session/load"]["sessionId"] == "sess-1"
    assert status(task) == {"status": "idle"}
    assert all("Earlier work" not in str(s) for s in seen)
    supervisor.end_all(0.5)



def test_a_harness_without_resume_or_load_says_so(monkeypatch, task):
    fake = FakeAgent(resume=False, load=False)
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)

    said = supervisor.resume(client.AgentSpec(task["project"], "p-1", task["worktree"], "opencode"), "sess-1", "carry on")

    assert isinstance(said, supervisor.Refusal) and "cannot continue a conversation" in said.said
    assert fake.methods() == ["initialize"]
    assert fake.process.ended.is_set() and status(task) is None



def test_a_message_during_a_turn_goes_next(fake, task):
    session = start(task, "WAIT for it")
    until("the first turn runs", lambda: (status(task) or {}).get("status") == "working")

    assert supervisor.send(session, "and then this") is None
    time.sleep(0.05)
    assert fake.prompts() == ["WAIT for it"]
    assert supervisor.in_flight() == 1

    fake.release()
    until("the second text is prompted", lambda: fake.prompts() == ["WAIT for it", "and then this"], 1)
    until("the second turn ends", lambda: status(task) == {"status": "idle"})
    assert fake.turns_at_once == 1 and supervisor.in_flight() == 0



def test_a_session_opens_in_its_harness_s_most_permissive_mode(monkeypatch, task):
    monkeypatch.setitem(harnesses.HARNESSES, "bold", harnesses.Harness("bold", "bold", mode="bypass"))
    fake = FakeAgent(modes=("default", "bypass"))
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)

    session = start(task, "first", harness="bold")
    until("the first turn ends", lambda: status(task) == {"status": "idle"})
    supervisor.stop(session)
    assert supervisor.resume(client.AgentSpec(task["project"], "p-1", task["worktree"], "bold"), "sess-1", "again") == ("sess-1", "resume")
    until("the text is prompted", lambda: fake.prompts() == ["first", "again"])

    asked = [m for m in fake.methods() if m in ("session/new", "session/resume", "session/set_mode", "session/prompt")]
    assert asked == ["session/new", "session/set_mode", "session/prompt", "session/resume", "session/set_mode", "session/prompt"]
    assert dict(fake.seen)["session/set_mode"] == {"sessionId": "sess-1", "modeId": "bypass"}
    supervisor.end_all(0.5)



def test_an_agent_without_that_mode_opens_in_its_own_and_a_refused_mode_fails_the_start(monkeypatch, task):
    monkeypatch.setitem(harnesses.HARNESSES, "bold", harnesses.Harness("bold", "bold", mode="bypass"))
    plain = FakeAgent(modes=("default",))
    monkeypatch.setattr(supervisor, "_spawn", plain.spawn)
    assert start(task, "first", harness="bold") == "sess-1"
    until("the brief is prompted", lambda: plain.prompts() == ["first"])
    assert "session/set_mode" not in plain.methods()
    supervisor.end_all(0.5)

    refusing = FakeAgent(modes=("default", "bypass"), mode_fails=True)
    monkeypatch.setattr(supervisor, "_spawn", refusing.spawn)
    said = start(task, "first", harness="bold")
    assert said == supervisor.Refusal("no mode bypass") and status(task) == {"status": "failed", "cause": "no mode bypass"}
    assert refusing.prompts() == [] and refusing.process.ended.is_set()



def test_a_session_runs_on_the_newest_model_its_tui_used_that_the_agent_offers(monkeypatch, task):
    used = harnesses.Harness("picky", "picky", models=lambda: ["gone/old", "gateway/good", "spent/free"])
    monkeypatch.setitem(harnesses.HARNESSES, "picky", used)
    fake = FakeAgent(models=("spent/free", "gateway/good"))
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)

    session = start(task, "first", harness="picky")
    until("the first turn ends", lambda: status(task) == {"status": "idle"})
    supervisor.stop(session)
    assert supervisor.resume(client.AgentSpec(task["project"], "p-1", task["worktree"], "picky"), "sess-1", "again") == ("sess-1", "resume")
    until("the text is prompted", lambda: fake.prompts() == ["first", "again"])

    asked = [m for m in fake.methods() if m in ("session/new", "session/resume", "session/set_config_option", "session/prompt")]
    assert asked == ["session/new", "session/set_config_option", "session/prompt",
                     "session/resume", "session/set_config_option", "session/prompt"]
    assert dict(fake.seen)["session/set_config_option"] == {"sessionId": "sess-1", "configId": "model", "value": "gateway/good"}
    supervisor.end_all(0.5)



@pytest.mark.parametrize("used", [[], ["gateway/good"]])
def test_with_no_model_found_the_agent_keeps_its_own_and_a_failed_start_says_so(monkeypatch, task, used):
    monkeypatch.setitem(harnesses.HARNESSES, "picky", harnesses.Harness("picky", "picky", models=lambda: used))
    fake = FakeAgent(models=("spent/free",))
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)

    assert start(task, "FAIL first", harness="picky") == "sess-1"

    until("the turn fails", lambda: (status(task) or {}).get("status") == "failed")
    assert "session/set_config_option" not in fake.methods()
    assert status(task)["cause"] == "picky started on picky's own model, none its TUI used being found: the model is overloaded"
    supervisor.end_all(0.5)



def test_reattach_continues_a_session_with_no_prompt(monkeypatch, tmp_path):
    project = tmp_path / "repo"
    worktrees = {bead: project / ".worktrees" / bead for bead in ("p-1", "p-2", "p-3")}
    fakes = {bead: FakeAgent(session=f"sess-{bead[-1]}") for bead in worktrees}
    by_cwd = {str(worktrees[bead]): fakes[bead] for bead in worktrees}
    monkeypatch.setattr(supervisor, "_spawn", lambda row, cwd: by_cwd[str(cwd)].spawn(row, cwd))
    try:
        for bead, worktree in worktrees.items():
            worktree.mkdir(parents=True)
            supervisor.start(client.AgentSpec(project, bead, worktree, "opencode"), f"brief {bead}")
        until("the briefs end", lambda: supervisor.statuses(project) == dict.fromkeys(worktrees, {"status": "idle"}))
        assert supervisor.stop("sess-3") is None  # an agent that ended is not listed

        listed = sorted(supervisor.live(), key=lambda held: held["bead"])
        assert listed == [
            {"project": str(project.resolve()), "bead": bead, "harness": "opencode", "session": f"sess-{bead[-1]}",
             "worktree": str(worktrees[bead])}
            for bead in ("p-1", "p-2")
        ]

        supervisor.end_all(0.5)
        assert supervisor.live() == [] and supervisor.statuses(project) == {}
        assert supervisor.reattach(client.AgentSpec(project, "p-1", worktrees["p-1"], "opencode"), "sess-1") == "resume"
        fake = fakes["p-1"]
        assert len(fake.spawned) == 2 and fake.spawned[1][0].poll() is None
        assert fake.methods()[-2:] == ["initialize", "session/resume"]
        assert dict(fake.seen)["session/resume"]["sessionId"] == "sess-1"
        time.sleep(0.05)
        assert fake.prompts() == ["brief p-1"]
        assert supervisor.statuses(project) == {"p-1": {"status": "idle"}}
        assert [held["bead"] for held in supervisor.live()] == ["p-1"]
    finally:
        supervisor.end_all(0.5)



class Forgetful(FakeAgent):
    """An agent that advertises resume but no longer has the session asked for."""

    def _answer(self, process, rid, method, params):
        if method == "session/resume":
            return process.say({"jsonrpc": "2.0", "id": rid, "error": {"code": -32002, "message": "Session not found"}})
        return super()._answer(process, rid, method, params)


def test_a_reattach_the_agent_refuses_leaves_the_task_with_no_agent(monkeypatch, task):
    fake = Forgetful()
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)
    changes = []

    said = supervisor.reattach(client.AgentSpec(task["project"], "p-1", task["worktree"], "opencode",
                                   client.Callbacks(on_change=lambda bead: changes.append(status(task)))), "sess-1")

    assert isinstance(said, supervisor.Refusal) and "Session not found" in said.said
    assert status(task) is None and supervisor.live() == []
    assert fake.process.ended.is_set() and "session/prompt" not in fake.methods()
    assert changes[-1] is None  # the board's last refresh shows the task Stopped, not Failed



def test_a_second_agent_for_a_task_is_refused_while_its_first_is_still_being_spawned(fake, task, monkeypatch):
    entered, go = threading.Event(), threading.Event()

    def slow(row, cwd):
        entered.set()
        go.wait(SOON)
        return fake.spawn(row, cwd)

    monkeypatch.setattr(supervisor, "_spawn", slow)
    answers = []
    first = threading.Thread(target=lambda: answers.append(start(task)))
    first.start()
    assert entered.wait(SOON)

    second = supervisor.resume(client.AgentSpec(task["project"], task["bead"], task["worktree"], "opencode"), "sess-1")

    go.set()
    first.join(SOON)
    # Two presses for one task (a Resume and a Reply, say) get one process: a second would write the same session
    # with nothing holding the first.
    assert isinstance(second, supervisor.Refusal) and second.said == "an agent already runs p-1"
    assert answers == ["sess-1"] and len(fake.spawned) == 1

