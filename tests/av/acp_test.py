"""The ACP client and the harness table against the in-process fake agent (fake_acp.py). Pure: no process starts."""

import dataclasses
import json
import threading
import time
from pathlib import Path

import pytest
from avlib import acp, board
from fake_acp import CRASH_TAIL, FakeAgent

pytestmark = pytest.mark.pure

SOON = 5.0


def until(what, held, within=SOON):
    end = time.monotonic() + within
    while time.monotonic() < end:
        if held():
            return
        time.sleep(0.005)
    raise AssertionError(f"not within {within:g} s: {what}")


@pytest.fixture(autouse=True)
def hosting(monkeypatch):
    """Each test is the av server: statuses are this process's own."""
    monkeypatch.setattr(acp, "_HOST", True)


@pytest.fixture()
def fake(monkeypatch):
    """A fake agent every start or resume spawns; whatever a test leaves running is ended after it."""
    agent = FakeAgent()
    monkeypatch.setattr(acp, "_spawn", agent.spawn)
    yield agent
    acp.end_all(0.5)


@pytest.fixture()
def task(tmp_path):
    worktree = tmp_path / "repo" / ".worktrees" / "p-1"
    worktree.mkdir(parents=True)
    return {"project": tmp_path / "repo", "bead": "p-1", "worktree": worktree}


def start(task, brief="Fix the bug.", harness="devin", **given):
    return acp.start(task["project"], task["bead"], task["worktree"], brief, harness, **given)


def status(task):
    return acp.statuses(task["project"]).get(task["bead"])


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


def test_status_follows_the_session_updates(monkeypatch, task):
    hold = threading.Event()
    fake = FakeAgent(hold_new=hold)
    monkeypatch.setattr(acp, "_spawn", fake.spawn)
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

        acp.send("sess-1", "PLAN the fix")
        until("the plan step shows", lambda: status(task) == {"status": "working", "detail": "Write the fix"})
        fake.release()
        until("the turn ends", lambda: status(task) == {"status": "idle"})
    finally:
        acp.end_all(0.5)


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
    monkeypatch.setattr(acp, "_spawn", fake.spawn)

    said = start(task, harness="g-omp")

    assert said == acp.Refusal("Sign in to g-omp in a terminal, then try again.")
    assert status(task) == {"status": "failed", "cause": "Sign in to g-omp in a terminal, then try again."}
    assert "authenticate" not in fake.methods()
    assert fake.process.ended.is_set()


def test_stop_cancels_the_turn_answers_open_requests_and_ends_the_process(fake, task):
    session = start(task, "ASK before deleting")
    until("the permission shows", lambda: (status(task) or {}).get("status") == "waiting")
    assert status(task)["request"]["title"] == "Delete the build folder"

    assert acp.stop(session) is None

    cancel = fake.methods().index("session/cancel")
    answers = [(i, said) for i, (method, said) in enumerate(fake.seen) if method == "answer"]
    assert answers == [(answers[0][0], {"outcome": {"outcome": "cancelled"}})] and answers[0][0] > cancel
    assert fake.process.ended.is_set()
    assert status(task) is None and not acp.holds(session)


def test_release_ends_the_hold_before_the_terminal_takes_the_session(fake, task):
    # red-first: exempt preservation; release came with Stop, and Open in terminal now relies on its order and its pid.
    session = start(task, "WAIT on the tests")
    until("the turn runs", lambda: (status(task) or {}).get("status") == "working")

    pid = acp.release(session)

    # By the time it answers, the turn was cancelled and the process that held the session has ended.
    assert pid == fake.process.pid and fake.process.ended.is_set()
    assert "session/cancel" in fake.methods() and not acp.holds(session) and status(task) is None
    assert acp.release(session) == acp.Refusal(f"no agent of this server holds {session}")


def answers(fake):
    return [said for method, said in fake.seen if method == "answer"]


def detail(task):
    """The task's side panel on the board, its agent's status as this server holds it."""
    run = {"av_worktree": str(task["worktree"]), "av_branch": "task/p-1", "av_base": "main"}
    issue = {"id": "p-1", "title": "t", "status": "in_progress", "priority": 2, "issue_type": "task", "metadata": run}
    data = board.shape(json.dumps(issue), "[]")
    data["agents"] = acp.statuses(task["project"])
    return board.task_state(data["issues"][0], data), board.panel._detail(data["issues"][0], data)


def test_a_permission_request_puts_the_task_in_needs_you_with_the_request(fake, task):
    start(task, "ASK before deleting")

    until("the permission shows", lambda: (status(task) or {}).get("status") == "waiting")
    assert status(task) == {"status": "waiting", "request": {
        "id": 1001, "kind": "execute", "title": "Delete the build folder", "shown": "```\nrm -rf build\n```",
        "allow": "yes", "deny": "no",
    }}
    state, html = detail(task)
    assert state == "needs_you" and "Needs you" in html
    card = html[html.index('class="orch-ask"'):html.index('class="orch-actions"')]
    assert "The agent wants to run a command" in card and "<code>```\nrm -rf build\n```</code>" in card
    assert 'data-av-ask="allow" data-bead="p-1" data-request="1001"' in html
    assert 'data-av-ask="deny" data-bead="p-1" data-request="1001"' in html
    assert answers(fake) == []


OPTIONS = {
    "allow_once": {"optionId": "once", "name": "Allow once", "kind": "allow_once"},
    "allow_always": {"optionId": "always", "name": "Always allow", "kind": "allow_always"},
    "reject_once": {"optionId": "no", "name": "Reject", "kind": "reject_once"},
    "reject_always": {"optionId": "never", "name": "Always reject", "kind": "reject_always"},
}


def asking(monkeypatch, task, kinds):
    """A task whose agent asks with the options of `kinds`, waiting: (its fake, the request)."""
    fake = FakeAgent(options=[OPTIONS[k] for k in kinds])
    monkeypatch.setattr(acp, "_spawn", fake.spawn)
    start(task, "ASK first")
    until("the permission shows", lambda: (status(task) or {}).get("status") == "waiting")
    return fake, status(task)["request"]


def test_the_card_answers_once_only_and_never_always_allows(monkeypatch, task):
    try:
        fake, request = asking(monkeypatch, task, ["allow_always", "allow_once", "reject_always", "reject_once"])
        assert (request["allow"], request["deny"]) == ("once", "no")
        _, html = detail(task)
        assert [v for v in ("allow", "deny", "reply") if f'data-av-ask="{v}"' in html] == ["allow", "deny"]
        said = acp.answer("sess-1", request["id"], "always")
        assert isinstance(said, acp.Refusal) and "always" in said.said
        assert answers(fake) == [] and status(task)["status"] == "waiting"
        assert acp.answer("sess-1", request["id"], request["allow"]) is None
        until("the answer arrives", lambda: answers(fake) == [{"outcome": {"outcome": "selected", "optionId": "once"}}])
        acp.end_all(0.5)

        # No allow_once: Deny alone, and the card says where to answer it.
        fake, request = asking(monkeypatch, task, ["allow_always", "reject_once"])
        assert (request["allow"], request["deny"]) == ("", "no")
        _, html = detail(task)
        assert 'data-av-ask="allow"' not in html and 'data-av-ask="deny"' in html
        assert "This agent only offers to always allow; answer it in its terminal (Copy attach command)." in html
        acp.end_all(0.5)

        # No reject_once: Deny is the remembered refusal, still a refusal.
        fake, request = asking(monkeypatch, task, ["allow_once", "allow_always", "reject_always"])
        assert (request["allow"], request["deny"]) == ("once", "never")
        assert acp.answer("sess-1", request["id"], request["deny"]) is None
        until("the answer arrives", lambda: answers(fake) == [{"outcome": {"outcome": "selected", "optionId": "never"}}])
    finally:
        acp.end_all(0.5)


@pytest.mark.parametrize("tool, why", [
    ({"title": "Write it", "kind": "edit", "rawInput": {"text": "x" * 8001}}, "over 8000"),
    ({"title": "Edit", "kind": "edit", "locations": [{"path": "/repo/a\nb.py"}]}, "line break or an invisible character"),
    ({"title": "Edit", "kind": "edit", "locations": [{"path": "/repo/a\u202eyp.exe"}]}, "line break or an invisible character"),
])
def test_a_request_the_board_cannot_show_whole_is_denied(monkeypatch, task, capsys, tool, why):
    fake = FakeAgent(tool={"toolCallId": "t9", **tool})
    monkeypatch.setattr(acp, "_spawn", fake.spawn)
    seen = []
    try:
        start(task, "ASK to write", on_change=lambda bead: seen.append(status(task)))

        until("the agent is answered", lambda: answers(fake))
        assert answers(fake) == [{"outcome": {"outcome": "selected", "optionId": "no"}}]
        until("the turn ends", lambda: status(task) == {"status": "idle"})
        assert seen and all(s.get("status") != "waiting" for s in seen if s)
        log = capsys.readouterr().out
        assert "p-1" in log and "denied" in log and why in log
    finally:
        acp.end_all(0.5)


def test_a_turn_end_or_stop_withdraws_the_open_request(fake, task):
    session = start(task, "ABANDON the request")
    until("the permission shows", lambda: (status(task) or {}).get("status") == "waiting")
    request = status(task)["request"]
    assert detail(task)[0] == "needs_you" and 'class="orch-ask"' in detail(task)[1]

    fake.release()  # the turn ends with the request never answered

    until("the turn ends", lambda: status(task) == {"status": "idle"})
    assert 'class="orch-ask"' not in detail(task)[1]
    assert isinstance(acp.answer(session, request["id"], "yes"), acp.Refusal) and answers(fake) == []

    acp.send(session, "ABANDON again")
    until("the second permission shows", lambda: (status(task) or {}).get("status") == "waiting")
    assert acp.stop(session) is None
    assert answers(fake) == [{"outcome": {"outcome": "cancelled"}}]
    assert status(task) is None and 'class="orch-ask"' not in detail(task)[1]


def test_a_message_the_client_cannot_read_fails_the_agent_and_ends_it(fake, task):
    start(task, "WAIT for the tests.")
    until("the turn runs", lambda: (status(task) or {}).get("status") == "working")

    # The protocol's params are an object: an agent that sends anything else is not left Working with nothing reading it.
    fake.process.say({"jsonrpc": "2.0", "method": "session/update", "params": ["not", "an", "object"]})

    until("the task is failed", lambda: (status(task) or {}).get("status") == "failed")
    assert "sent a message av could not read" in status(task)["cause"] and "AttributeError" in status(task)["cause"]
    until("its process is ended", lambda: fake.process.ended.is_set())


def test_resume_uses_session_resume_else_session_load(monkeypatch, task):
    resumable = FakeAgent()
    monkeypatch.setattr(acp, "_spawn", resumable.spawn)
    session = start(task, "first")
    until("the first turn ends", lambda: status(task) == {"status": "idle"})
    acp.stop(session)

    assert acp.resume(task["project"], "p-1", task["worktree"], "sess-1", "devin", "carry on") == ("sess-1", "resume")
    until("the text is prompted", lambda: resumable.prompts() == ["first", "carry on"])
    assert len(resumable.spawned) == 2 and resumable.spawned[1][0].poll() is None
    assert dict(resumable.seen)["session/resume"]["sessionId"] == "sess-1"
    assert "session/load" not in resumable.methods()
    acp.end_all(0.5)

    loadable = FakeAgent(resume=False)
    monkeypatch.setattr(acp, "_spawn", loadable.spawn)
    seen = []
    resumed = acp.resume(task["project"], "p-1", task["worktree"], "sess-1", "devin", on_change=lambda bead: seen.append(status(task)))
    assert resumed == ("sess-1", "load")
    assert dict(loadable.seen)["session/load"]["sessionId"] == "sess-1"
    assert status(task) == {"status": "idle"}
    assert all("Earlier work" not in str(s) for s in seen)
    acp.end_all(0.5)


def test_a_harness_without_resume_or_load_says_so(monkeypatch, task):
    fake = FakeAgent(resume=False, load=False)
    monkeypatch.setattr(acp, "_spawn", fake.spawn)

    said = acp.resume(task["project"], "p-1", task["worktree"], "sess-1", "devin", "carry on")

    assert isinstance(said, acp.Refusal) and "cannot continue a conversation" in said.said
    assert fake.methods() == ["initialize"]
    assert fake.process.ended.is_set() and status(task) is None


def test_a_message_during_a_turn_goes_next(fake, task):
    session = start(task, "WAIT for it")
    until("the first turn runs", lambda: (status(task) or {}).get("status") == "working")

    assert acp.send(session, "and then this") is None
    time.sleep(0.05)
    assert fake.prompts() == ["WAIT for it"]
    assert acp.in_flight() == 1

    fake.release()
    until("the second text is prompted", lambda: fake.prompts() == ["WAIT for it", "and then this"], 1)
    until("the second turn ends", lambda: status(task) == {"status": "idle"})
    assert fake.turns_at_once == 1 and acp.in_flight() == 0


def test_a_session_opens_in_its_harness_s_most_permissive_mode(monkeypatch, task):
    monkeypatch.setitem(acp.HARNESSES, "bold", acp.Harness("bold", "bold", mode="bypass"))
    fake = FakeAgent(modes=("default", "bypass"))
    monkeypatch.setattr(acp, "_spawn", fake.spawn)

    session = start(task, "first", harness="bold")
    until("the first turn ends", lambda: status(task) == {"status": "idle"})
    acp.stop(session)
    assert acp.resume(task["project"], "p-1", task["worktree"], "sess-1", "bold", "again") == ("sess-1", "resume")
    until("the text is prompted", lambda: fake.prompts() == ["first", "again"])

    asked = [m for m in fake.methods() if m in ("session/new", "session/resume", "session/set_mode", "session/prompt")]
    assert asked == ["session/new", "session/set_mode", "session/prompt", "session/resume", "session/set_mode", "session/prompt"]
    assert dict(fake.seen)["session/set_mode"] == {"sessionId": "sess-1", "modeId": "bypass"}
    acp.end_all(0.5)


def test_an_agent_without_that_mode_opens_in_its_own_and_a_refused_mode_fails_the_start(monkeypatch, task):
    monkeypatch.setitem(acp.HARNESSES, "bold", acp.Harness("bold", "bold", mode="bypass"))
    plain = FakeAgent(modes=("default",))
    monkeypatch.setattr(acp, "_spawn", plain.spawn)
    assert start(task, "first", harness="bold") == "sess-1"
    until("the brief is prompted", lambda: plain.prompts() == ["first"])
    assert "session/set_mode" not in plain.methods()
    acp.end_all(0.5)

    refusing = FakeAgent(modes=("default", "bypass"), mode_fails=True)
    monkeypatch.setattr(acp, "_spawn", refusing.spawn)
    said = start(task, "first", harness="bold")
    assert said == acp.Refusal("no mode bypass") and status(task) == {"status": "failed", "cause": "no mode bypass"}
    assert refusing.prompts() == [] and refusing.process.ended.is_set()


def test_a_session_runs_on_the_newest_model_its_tui_used_that_the_agent_offers(monkeypatch, task):
    used = acp.Harness("picky", "picky", models=lambda: ["gone/old", "gateway/good", "spent/free"])
    monkeypatch.setitem(acp.HARNESSES, "picky", used)
    fake = FakeAgent(models=("spent/free", "gateway/good"))
    monkeypatch.setattr(acp, "_spawn", fake.spawn)

    session = start(task, "first", harness="picky")
    until("the first turn ends", lambda: status(task) == {"status": "idle"})
    acp.stop(session)
    assert acp.resume(task["project"], "p-1", task["worktree"], "sess-1", "picky", "again") == ("sess-1", "resume")
    until("the text is prompted", lambda: fake.prompts() == ["first", "again"])

    asked = [m for m in fake.methods() if m in ("session/new", "session/resume", "session/set_config_option", "session/prompt")]
    assert asked == ["session/new", "session/set_config_option", "session/prompt",
                     "session/resume", "session/set_config_option", "session/prompt"]
    assert dict(fake.seen)["session/set_config_option"] == {"sessionId": "sess-1", "configId": "model", "value": "gateway/good"}
    acp.end_all(0.5)


@pytest.mark.parametrize("used", [[], ["gateway/good"]])
def test_with_no_model_found_the_agent_keeps_its_own_and_a_failed_start_says_so(monkeypatch, task, used):
    monkeypatch.setitem(acp.HARNESSES, "picky", acp.Harness("picky", "picky", models=lambda: used))
    fake = FakeAgent(models=("spent/free",))
    monkeypatch.setattr(acp, "_spawn", fake.spawn)

    assert start(task, "FAIL first", harness="picky") == "sess-1"

    until("the turn fails", lambda: (status(task) or {}).get("status") == "failed")
    assert "session/set_config_option" not in fake.methods()
    assert status(task)["cause"] == "picky started on picky's own model, none its TUI used being found: the model is overloaded"
    acp.end_all(0.5)


def test_the_g_opencode_row_reads_the_models_its_tui_last_used(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    models = acp.HARNESSES["g-opencode"].models
    assert models is not None and models() == []

    state = tmp_path / ".local" / "state" / "opencode" / "model.json"
    state.parent.mkdir(parents=True)
    state.write_text('{"recent": [{"providerID": "gw", "modelID": "fast"}, {"providerID": "local", "modelID": "q"}, 3]}')
    assert models() == ["gw/fast", "local/q"]

    state.write_text("not json")
    assert models() == []


def _repository(top: Path) -> Path:
    """A main checkout with a linked worktree, laid out as git lays them out: (the worktree)."""
    (top / ".git" / "worktrees" / "p-1").mkdir(parents=True)
    (top / ".git" / "worktrees" / "p-1" / "commondir").write_text("../..\n")
    worktree = top / ".worktrees" / "p-1"
    worktree.mkdir(parents=True)
    (worktree / ".git").write_text(f"gitdir: {top / '.git' / 'worktrees' / 'p-1'}\n")
    return worktree


def test_codex_trust_is_offered_only_for_an_untrusted_repository_and_nothing_is_written(fake, tmp_path, monkeypatch):
    home = tmp_path / "codex-home"
    home.mkdir()
    trusted, other = (tmp_path / "trusted").resolve(), (tmp_path / "other").resolve()
    config = home / "config.toml"
    config.write_text(f'model = "gpt"\n\n[projects."{trusted}"]\ntrust_level = "trusted"\n')
    before = config.read_bytes()
    monkeypatch.setenv("CODEX_HOME", str(home))
    codex = acp.HARNESSES["codex"]
    worktree, untrusted = _repository(trusted), _repository(other)

    assert codex.trust_offer(worktree) is None
    assert codex.trust_offer(untrusted) == {"folder": str(other)}
    said = acp.start(other, "p-1", untrusted, "brief", "codex")
    assert isinstance(said, acp.Refusal) and str(other) in said.said
    assert fake.spawned == []
    assert acp.start(other, "p-1", untrusted, "brief", "codex", trust=True) == "sess-1"
    assert config.read_bytes() == before


def test_available_says_why_a_harness_cannot_start(monkeypatch, tmp_path):
    monkeypatch.setattr(acp.harnesses, "_find", lambda name: None)
    for row in acp.HARNESSES.values():
        assert row.available() == f"{row.binary} is not installed"

    monkeypatch.setattr(acp.harnesses, "_find", lambda name: f"/opt/bin/{name}")
    monkeypatch.setattr(acp.harnesses.runtime, "home", lambda: tmp_path / "runtime")
    assert acp.HARNESSES["codex"].available() == "the codex-acp adapter is not installed: run dt up av-runtime"

    (tmp_path / "runtime" / "node_modules" / ".bin").mkdir(parents=True)
    (tmp_path / "runtime" / "node_modules" / ".bin" / "claude-agent-acp").touch()
    monkeypatch.setattr(acp.harnesses, "_NODE", None)
    monkeypatch.setattr(acp.harnesses.shutil, "which", lambda name: "/usr/bin/node" if name == "node" else None)
    monkeypatch.setattr(acp.harnesses, "_ask", lambda argv: "v20.11.0" if argv[-1] == "--version" else None)
    assert acp.HARNESSES["g-claude"].available() == "the adapters need node 22 or later; found node 20"
    # Installed, but the merge gate not yet shown in its ACP sessions: not offered until it is.
    unproven = acp.Harness("omp", "omp", ("acp",))
    assert unproven.missing() == "" and unproven.available() == acp.UNPROVEN.format("omp")
    assert dataclasses.replace(unproven, gate=True).available() == ""
    # A launcher row starts only through the launcher the user's zsh defines.
    monkeypatch.setattr(acp.harnesses, "_DEFINED", {})
    monkeypatch.setattr(acp.harnesses, "_ask", lambda argv: "g-opencode: none")
    assert acp.HARNESSES["g-opencode"].missing() == "g-opencode is not defined in your zsh"
    monkeypatch.setattr(acp.harnesses, "_DEFINED", {})
    monkeypatch.setattr(acp.harnesses, "_ask", lambda argv: "g-opencode: function")
    assert acp.HARNESSES["g-opencode"].missing() == ""


def test_every_row_is_a_harness_av_knows():
    from avlib import harness

    assert {row.binary for row in acp.HARNESSES.values()} <= set(harness.NAMES) and acp.DEFAULT in acp.HARNESSES


def test_reattach_continues_a_session_with_no_prompt(monkeypatch, tmp_path):
    project = tmp_path / "repo"
    worktrees = {bead: project / ".worktrees" / bead for bead in ("p-1", "p-2", "p-3")}
    fakes = {bead: FakeAgent(session=f"sess-{bead[-1]}") for bead in worktrees}
    by_cwd = {str(worktrees[bead]): fakes[bead] for bead in worktrees}
    monkeypatch.setattr(acp, "_spawn", lambda row, cwd: by_cwd[str(cwd)].spawn(row, cwd))
    try:
        for bead, worktree in worktrees.items():
            worktree.mkdir(parents=True)
            acp.start(project, bead, worktree, f"brief {bead}", "devin")
        until("the briefs end", lambda: acp.statuses(project) == dict.fromkeys(worktrees, {"status": "idle"}))
        assert acp.stop("sess-3") is None  # an agent that ended is not listed

        listed = sorted(acp.live(), key=lambda held: held["bead"])
        assert listed == [
            {"project": str(project.resolve()), "bead": bead, "harness": "devin", "session": f"sess-{bead[-1]}",
             "worktree": str(worktrees[bead])}
            for bead in ("p-1", "p-2")
        ]

        acp.end_all(0.5)
        assert acp.live() == [] and acp.statuses(project) == {}
        assert acp.reattach(project, "p-1", worktrees["p-1"], "sess-1", "devin") == "resume"
        fake = fakes["p-1"]
        assert len(fake.spawned) == 2 and fake.spawned[1][0].poll() is None
        assert fake.methods()[-2:] == ["initialize", "session/resume"]
        assert dict(fake.seen)["session/resume"]["sessionId"] == "sess-1"
        time.sleep(0.05)
        assert fake.prompts() == ["brief p-1"]
        assert acp.statuses(project) == {"p-1": {"status": "idle"}}
        assert [held["bead"] for held in acp.live()] == ["p-1"]
    finally:
        acp.end_all(0.5)


class Forgetful(FakeAgent):
    """An agent that advertises resume but no longer has the session asked for."""

    def _answer(self, process, rid, method, params):
        if method == "session/resume":
            return process.say({"jsonrpc": "2.0", "id": rid, "error": {"code": -32002, "message": "Session not found"}})
        return super()._answer(process, rid, method, params)


def test_a_reattach_the_agent_refuses_leaves_the_task_with_no_agent(monkeypatch, task):
    fake = Forgetful()
    monkeypatch.setattr(acp, "_spawn", fake.spawn)
    changes = []

    said = acp.reattach(task["project"], "p-1", task["worktree"], "sess-1", "devin",
                        on_change=lambda bead: changes.append(status(task)))

    assert isinstance(said, acp.Refusal) and "Session not found" in said.said
    assert status(task) is None and acp.live() == []
    assert fake.process.ended.is_set() and "session/prompt" not in fake.methods()
    assert changes[-1] is None  # the board's last refresh shows the task Stopped, not Failed


def test_a_second_agent_for_a_task_is_refused_while_its_first_is_still_being_spawned(fake, task, monkeypatch):
    entered, go = threading.Event(), threading.Event()

    def slow(row, cwd):
        entered.set()
        go.wait(SOON)
        return fake.spawn(row, cwd)

    monkeypatch.setattr(acp, "_spawn", slow)
    answers = []
    first = threading.Thread(target=lambda: answers.append(start(task)))
    first.start()
    assert entered.wait(SOON)

    second = acp.resume(task["project"], task["bead"], task["worktree"], "sess-1", "devin")

    go.set()
    first.join(SOON)
    # Two presses for one task (a Resume and a Reply, say) get one process: a second would write the same session
    # with nothing holding the first.
    assert isinstance(second, acp.Refusal) and second.said == "an agent already runs p-1"
    assert answers == ["sess-1"] and len(fake.spawned) == 1
