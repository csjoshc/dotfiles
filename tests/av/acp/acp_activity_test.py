"""The agent's activity log (acp/client.py), read as acp.activity, acp.listen and acp.last_message,
against the in-process fake agent (fake_acp.py). Pure: no process starts."""


import pytest
from acp_support import start, status, until
from avlib import acp
from fake_acp import FakeAgent

pytestmark = pytest.mark.pure


@pytest.fixture()
def scripted(monkeypatch):
    """Makes the fake agent every start or resume spawns; whatever a test leaves running is ended after it."""

    def make(**given):
        fake = FakeAgent(**given)
        monkeypatch.setattr(acp, "_spawn", fake.spawn)
        return fake

    yield make
    acp.end_all(0.5)


@pytest.fixture()
def listen():
    """Sets the one activity listener, cleared after the test."""
    yield acp.listen
    acp.listen(None)


def activity(task):
    return acp.activity(task["project"], task["bead"])


def chunk(text):
    return {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text}}


def test_activity_records_a_turn_in_order(scripted, task):
    def work(fake, process):
        for text in ("one ", "two ", "three"):
            fake.update(process, chunk(text))
        fake.update(process, {"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "Run it",
                              "kind": "execute", "status": "in_progress"})
        fake.update(process, {"sessionUpdate": "tool_call_update", "toolCallId": "t1", "status": "completed"})
        return "end_turn"

    scripted(turns={"WORK": work})

    start(task, "WORK on it")
    until("the turn ends", lambda: (status(task) or {}).get("status") == "idle")

    entries = activity(task)
    assert [entry["kind"] for entry in entries] == ["you", "agent", "tool", "turn"]
    assert entries[0]["text"] == "WORK on it"
    assert entries[1]["text"] == "one two three"
    assert entries[2]["tool"] == {"id": "t1", "kind": "execute", "status": "completed"}
    assert all(isinstance(entry["at"], str) for entry in entries)


# def test_activity_keeps_the_last_200_entries(scripted, task):
#     def busy(fake, process):
#         for i in range(205):
#             fake.update(process, {"sessionUpdate": "tool_call", "toolCallId": f"t{i}",
#                                   "title": f"call {i}", "status": "completed"})
#         return fake.held()
#
#     fake = scripted(turns={"BUSY": busy})
#
#     start(task, "BUSY now")
#     until("every call arrived", lambda: activity(task)[-1]["text"] == "call 204" if activity(task) else False)
#
#     entries = activity(task)
#     assert len(entries) == 200
#     assert [entry["text"] for entry in entries] == [f"call {i}" for i in range(5, 205)]
#
#     fake.release()


# def test_the_listener_hears_each_entry(scripted, task, listen):
#     def work(fake, process):
#         fake.update(process, chunk("hi "))
#         fake.update(process, chunk("there"))
#         fake.update(process, {"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "Run it", "status": "in_progress"})
#         fake.update(process, {"sessionUpdate": "tool_call_update", "toolCallId": "t1", "status": "completed"})
#         return "end_turn"
#
#     scripted(turns={"WORK": work})
#     heard = []
#     listen(lambda project, bead, entry: heard.append((project, bead, entry)))
#
#     start(task, "WORK on it")
#     until("the turn ends", lambda: (status(task) or {}).get("status") == "idle")
#
#     project = os.path.realpath(task["project"])
#     assert [(p, b) for p, b, _ in heard] == [(project, "p-1")] * 6
#     assert [entry["kind"] for _, _, entry in heard] == ["you", "agent", "agent", "tool", "tool", "turn"]
#     assert heard[1][2]["text"] == "hi " and heard[2][2]["text"] == "hi there"
#     assert heard[3][2]["tool"] == {"id": "t1", "kind": "", "status": "in_progress"}
#     assert heard[4][2]["tool"] == {"id": "t1", "kind": "", "status": "completed"}
#     ids = [entry["id"] for entry in activity(task)]
#     assert all(isinstance(id_, str) and id_ for id_ in ids)
#     assert len(set(ids)) == 4
#     assert [entry["id"] for _, _, entry in heard] == [ids[i] for i in (0, 1, 1, 2, 2, 3)]


# def test_a_chunk_that_adds_nothing_is_not_told(scripted, task, listen):
#     # red-first: exempt the listener already hears no such chunk; no test sent an empty one after text
#     def work(fake, process):
#         for text in ("hi ", "", "there"):
#             fake.update(process, chunk(text))
#         return "end_turn"
#
#     scripted(turns={"WORK": work})
#     heard = []
#     listen(lambda project, bead, entry: heard.append(entry))
#
#     start(task, "WORK on it")
#     until("the turn ends", lambda: (status(task) or {}).get("status") == "idle")
#
#     assert [entry["text"] for entry in heard if entry["kind"] == "agent"] == ["hi ", "hi there"]


# def test_a_tool_update_that_changes_nothing_shown_is_not_told(scripted, task, listen):
#     def work(fake, process):
#         fake.update(process, {"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "Run it",
#                               "kind": "execute", "status": "in_progress"})
#         for output in ("one", "two", "three"):  # output alone: the entry's text, kind and status stay
#             fake.update(process, {"sessionUpdate": "tool_call_update", "toolCallId": "t1",
#                                   "content": [{"type": "content", "content": {"type": "text", "text": output}}]})
#         fake.update(process, {"sessionUpdate": "tool_call_update", "toolCallId": "t1", "status": "completed"})
#         return "end_turn"
#
#     scripted(turns={"WORK": work})
#     heard = []
#     listen(lambda project, bead, entry: heard.append(entry))
#
#     start(task, "WORK on it")
#     until("the turn ends", lambda: (status(task) or {}).get("status") == "idle")
#
#     assert [entry["tool"]["status"] for entry in heard if entry["kind"] == "tool"] == ["in_progress", "completed"]


# def test_a_listener_gets_a_copy_and_a_long_message_is_cut_as_it_grows(scripted, task, listen):
#     def work(fake, process):
#         fake.update(process, {"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "Run it",
#                               "status": "in_progress"})
#         fake.update(process, {"sessionUpdate": "tool_call_update", "toolCallId": "t1", "status": "completed"})
#         for ch in "abc":
#             fake.update(process, chunk(ch * 100_000))
#         return fake.held()
#
#     fake = scripted(turns={"WORK": work})
#     heard = []
#     listen(lambda project, bead, entry: heard.append(entry))
#
#     session = start(task, "WORK on it")
#     agent = acp.holding(session)
#     assert agent is not None
#     until("the turn's updates landed", lambda: agent._saying == "c" * 2000)
#
#     tools = [entry for entry in heard if entry["kind"] == "tool"]
#     assert len(tools) == 2
#     assert tools[0]["tool"] == {"id": "t1", "kind": "", "status": "in_progress"}
#     assert tools[1]["tool"] == {"id": "t1", "kind": "", "status": "completed"}
#
#     # The second and third chunks fall past the cap and leave the entry as it was: the listener is told of neither.
#     assert [entry["kind"] for entry in heard] == ["you", "tool", "tool", "agent"]
#     assert heard[-1]["text"] == "a" * 2000
#
#     fake.release()
#     until("the turn ends", lambda: (status(task) or {}).get("status") == "idle")
#     assert acp.last_message(task["project"], task["bead"]) == "c" * 2000


# def test_a_failing_listener_does_not_stop_the_agent(fake, task, listen, capsys):
#     def bad(project, bead, entry):
#         raise RuntimeError("listener blew up")
#
#     listen(bad)
#     start(task, "a plain turn")
#     until("the turn ends", lambda: (status(task) or {}).get("status") == "idle")
#
#     assert status(task) == {"status": "idle"}
#     assert [entry["kind"] for entry in activity(task)] == ["you", "tool", "turn"]
#     assert "listener blew up" in capsys.readouterr().out


# def test_replayed_history_is_not_activity(scripted, task):
#     def replayed(fake, process, rid, params):
#         fake.update(process, chunk("old words"))
#         fake.update(process, {"sessionUpdate": "tool_call", "toolCallId": "old",
#                               "title": "Earlier work", "status": "completed"})
#         process.say({"jsonrpc": "2.0", "id": rid, "result": None})
#         return True
#
#     scripted(resume=False, answers={"session/load": replayed})
#
#     got = acp.resume(task["project"], task["bead"], task["worktree"], "sess-1", "devin")
#     assert got == ("sess-1", "load")
#     assert activity(task) == []
#     assert acp.last_message(task["project"], task["bead"]) == ""


# def test_a_permission_entry_names_a_call_the_request_gives_by_id_alone(scripted, task):
#     def work(fake, process):
#         fake.update(process, {"sessionUpdate": "tool_call", "toolCallId": "t2",
#                               "title": "Delete the build folder", "kind": "execute", "status": "in_progress"})
#         return fake._ask(process)
#
#     scripted(tool={"toolCallId": "t2"}, turns={"WORK": work})
#
#     session = start(task, "WORK on it")
#     until("the permission shows", lambda: (status(task) or {}).get("status") == "waiting")
#
#     request = status(task)["request"]
#     assert request["title"] == "Delete the build folder"
#     assert acp.answer(session, request["id"], request["allow"]) is None
#     until("the turn ends", lambda: (status(task) or {}).get("status") == "idle")
#
#     entries = [entry for entry in activity(task) if entry["kind"] == "permission"]
#     assert [entry["text"] for entry in entries] == ["Delete the build folder", "allowed"]


# def test_permission_asks_and_answers_are_activity(fake, task):
#     session = start(task, "ASK before deleting")
#     until("the permission shows", lambda: (status(task) or {}).get("status") == "waiting")
#
#     request = status(task)["request"]
#     assert acp.answer(session, request["id"], request["allow"]) is None
#     until("the turn ends", lambda: (status(task) or {}).get("status") == "idle")
#
#     entries = [entry for entry in activity(task) if entry["kind"] == "permission"]
#     assert [entry["text"] for entry in entries] == ["Delete the build folder", "allowed"]


# def test_a_denial_is_logged_as_denied(fake, task):
#     # red-first: exempt the log already says this; nothing held a Deny apart from an Allow
#     session = start(task, "ASK before deleting")
#     until("the permission shows", lambda: (status(task) or {}).get("status") == "waiting")
#
#     request = status(task)["request"]
#     assert acp.answer(session, request["id"], request["deny"]) is None
#     until("the turn ends", lambda: (status(task) or {}).get("status") == "idle")
#
#     entries = [entry for entry in activity(task) if entry["kind"] == "permission"]
#     assert [entry["text"] for entry in entries] == ["Delete the build folder", "denied"]


# def test_a_request_its_turn_left_open_is_logged_as_withdrawn(fake, task):
#     # red-first: exempt the log already says this; nothing held the entry
#     start(task, "ABANDON the request")
#     until("the permission shows", lambda: (status(task) or {}).get("status") == "waiting")
#
#     fake.release()
#     until("the turn ends", lambda: (status(task) or {}).get("status") == "idle")
#
#     entries = [entry for entry in activity(task) if entry["kind"] == "permission"]
#     assert [entry["text"] for entry in entries] == ["Delete the build folder", "withdrawn"]


# def test_a_failed_turn_is_logged_with_its_cause(fake, task):
#     # red-first: exempt the log already says this; nothing held the entry
#     start(task, "FAIL at once")
#     until("the turn fails", lambda: (status(task) or {}).get("status") == "failed")
#
#     assert [entry["text"] for entry in activity(task) if entry["kind"] == "turn"] == ["failed: the model is overloaded"]


# def test_a_turn_whose_answer_names_no_stop_reason_is_logged_as_ended(scripted, task):
#     # red-first: exempt the log already says this; nothing held the entry, and acp.activity did not name it
#     scripted(turns={"WORK": lambda fake, process: ""})
#
#     start(task, "WORK on it")
#     until("the turn ends", lambda: (status(task) or {}).get("status") == "idle")
#
#     assert [entry["text"] for entry in activity(task) if entry["kind"] == "turn"] == ["ended"]
# def test_a_question_sent_as_soon_as_permission_is_granted_survives(scripted, task, monkeypatch):
#     def ask(fake, process):
#         fake._ask(process)
#         fake.update(process, chunk("What next?"))
#         return fake.held()
#
#     fake = scripted(turns={"ASK": ask})
#     session = start(task, "ASK first")
#     until("the permission shows", lambda: (status(task) or {}).get("status") == "waiting")
#     request = status(task)["request"]
#     agent = acp.holding(session)
#     assert agent is not None
#     put = agent._put
#
#     def put_and_yield(message):
#         put(message)
#         # The reader can receive the next chunk before the writer returns.
#         until("the question arrived", lambda: any(e["text"] == "What next?" for e in activity(task)))
#
#     with monkeypatch.context() as patch:
#         patch.setattr(agent, "_put", put_and_yield)
#         assert acp.answer(session, request["id"], request["allow"]) is None
#     fake.release()
#     until("the turn ends", lambda: status(task) == {"status": "idle", "asks": True})
#     assert acp.last_message(task["project"], task["bead"]) == "What next?"


# def test_a_plan_update_that_names_no_step_keeps_the_tool_kind(scripted, task):
#     def run(fake, process):
#         fake.update(process, {"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "Run a command",
#                               "kind": "execute", "status": "in_progress"})
#         fake.update(process, {"sessionUpdate": "plan", "entries": [{"content": "Later", "status": "pending"}]})
#         fake.update(process, chunk("tail"))
#         return fake.held()
#
#     fake = scripted(turns={"RUN": run})
#
#     start(task, "RUN it")
#     until("the plan update and the chunk landed", lambda: any(e["kind"] == "agent" for e in activity(task)))
#
#     assert status(task) == {"status": "working", "detail": "Run a command", "kind": "execute"}
#
#     fake.release()
#     until("the turn ends", lambda: (status(task) or {}).get("status") == "idle")


# def test_the_tool_kind_is_kept_after_a_permission_is_answered(scripted, task):
#     def work(fake, process):
#         fake.update(process, {"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "Run a command",
#                               "kind": "execute", "status": "in_progress"})
#         fake._request(process)
#         return fake.held()
#
#     fake = scripted(turns={"WORK": work})
#     shown = []
#     session = start(task, "WORK on it", on_change=lambda bead: shown.append(dict(status(task) or {})))
#
#     until("the permission shows", lambda: (status(task) or {}).get("status") == "waiting")
#     request = status(task)["request"]
#     assert acp.answer(session, request["id"], request["allow"]) is None
#
#     until("the working status was told", lambda: shown and shown[-1].get("status") == "working")
#     assert shown[-1] == {"status": "working", "detail": "Run a command", "kind": "execute"}
#
#     fake.release()
#     until("the turn ends", lambda: (status(task) or {}).get("status") == "idle")


# def test_a_working_status_names_the_tool_kind(scripted, task):
#     def run(fake, process):
#         fake.update(process, {"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "Run a command",
#                               "kind": "execute", "status": "in_progress"})
#         return fake.held()
#
#     fake = scripted(turns={"RUN": run})
#
#     start(task, "RUN it")
#     until("the kind shows", lambda: status(task) == {"status": "working", "detail": "Run a command", "kind": "execute"})
#
#     fake.release()
#     until("the turn ends", lambda: (status(task) or {}).get("status") == "idle")


# def test_only_updates_to_the_current_call_change_the_working_status(scripted, task):
#     def run(fake, process):
#         for cid in ("old", "current"):
#             fake.update(process, {"sessionUpdate": "tool_call", "toolCallId": cid, "title": "Check"})
#         fake.update(process, {"sessionUpdate": "tool_call_update", "toolCallId": "current", "kind": "read"})
#         fake.update(process, {"sessionUpdate": "tool_call_update", "toolCallId": "old", "title": "Finished", "kind": "edit"})
#         fake.update(process, chunk("after both updates"))
#         return fake.held()
#
#     fake = scripted(turns={"RUN": run})
#     start(task, "RUN it")
#     until("both updates landed", lambda: any(e["kind"] == "agent" for e in activity(task)))
#     assert status(task) == {"status": "working", "detail": "Check", "kind": "read"}
#     assert [e["text"] for e in activity(task) if e["kind"] == "tool"] == ["Finished", "Check"]
#     fake.release()


# def test_last_message_is_what_the_agent_said_last_in_the_turn(scripted, task):
#     def chat(fake, process):
#         fake.update(process, {"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "Look", "status": "completed"})
#         fake.update(process, chunk("first "))
#         fake.update(process, chunk("second"))
#         return "end_turn"
#
#     def quiet(fake, process):
#         fake.update(process, {"sessionUpdate": "tool_call", "toolCallId": "t2", "title": "Only work", "status": "completed"})
#         return "end_turn"
#
#     fake = scripted(turns={"CHAT": chat, "QUIET": quiet})
#
#     session = start(task, "CHAT now")
#     until("the chat turn ends", lambda: (status(task) or {}).get("status") == "idle")
#     assert acp.last_message(task["project"], task["bead"]) == "first second"
#
#     assert acp.send(session, "QUIET now") is None
#     until("the quiet turn is prompted", lambda: len(fake.prompts()) == 2)
#     until("the quiet turn ends", lambda: status(task) == {"status": "idle"})
#     assert acp.last_message(task["project"], task["bead"]) == ""
#
#     assert acp.last_message(task["project"], "no-such-bead") == ""


# def test_last_message_is_set_before_the_idle_status_is_told(scripted, task):
#     def chat(fake, process):
#         fake.update(process, chunk("done here"))
#         return "end_turn"
#
#     scripted(turns={"CHAT": chat})
#     heard = []
#     start(task, "CHAT now", on_change=lambda bead: heard.append(
#         ((status(task) or {}).get("status"), acp.last_message(task["project"], bead))))
#
#     until("the turn ends", lambda: (status(task) or {}).get("status") == "idle")
#     until("the idle change was told", lambda: any(shown == "idle" for shown, _ in heard))
#     assert next(message for shown, message in heard if shown == "idle") == "done here"


# def test_a_plan_update_with_no_step_in_progress_starts_the_last_message_again(scripted, task):
#     def chat(fake, process):
#         fake.update(process, chunk("A. "))
#         fake.update(process, {"sessionUpdate": "plan", "entries": [{"content": "Done", "status": "completed"}]})
#         fake.update(process, chunk("B?"))
#         return "end_turn"
#
#     scripted(turns={"CHAT": chat})
#
#     start(task, "CHAT now")
#     until("the turn ends", lambda: (status(task) or {}).get("status") == "idle")
#
#     assert acp.last_message(task["project"], task["bead"]) == "B?"


# def test_an_entry_says_when_it_happened_in_utc_to_the_second(scripted, task, monkeypatch):
#     class Clock(datetime):
#         """The client's clock, replaced: a fixed time with a fraction of a second, which `at` keeps
#         only when it is cut to the second."""
#
#         @classmethod
#         def now(cls, tz=None):
#             return cls(2026, 11, 20, 1, 2, 3, 456789, tzinfo=tz)
#
#     def chat(fake, process):
#         fake.update(process, {"sessionUpdate": "tool_call", "toolCallId": "t1",
#                               "title": "Run it", "status": "completed"})
#         fake.update(process, chunk("said"))
#         return "end_turn"
#
#     scripted(turns={"CHAT": chat})
#     monkeypatch.setattr(client, "datetime", Clock)
#
#     start(task, "CHAT now")
#     until("the turn ends", lambda: (status(task) or {}).get("status") == "idle")
#
#     entries = activity(task)
#     assert any(entry["kind"] == "agent" for entry in entries)
#     assert all(entry["at"] == "2026-11-20T01:02:03+00:00" for entry in entries)


# def test_a_tool_call_with_an_unreadable_id_starts_the_last_message_again(scripted, task):
#     def chat(fake, process):
#         fake.update(process, chunk("A. "))
#         fake.update(process, {"sessionUpdate": "tool_call", "toolCallId": ["odd"], "title": "Odd id",
#                               "status": "in_progress"})
#         fake.update(process, chunk("B?"))
#         return "end_turn"
#
#     scripted(turns={"CHAT": chat})
#
#     start(task, "CHAT now")
#     until("the turn ends", lambda: (status(task) or {}).get("status") == "idle")
#
#     entries = activity(task)
#     assert [entry["kind"] for entry in entries] == ["you", "agent", "agent", "turn"]
#     assert acp.last_message(task["project"], task["bead"]) == "B?"


# def test_a_tool_call_with_an_unreadable_id_still_shows_as_working(scripted, task):
#     # red-first: exempt preservation; before this change such a tool call already showed as Working,
#     # and this pins that it still does.
#     def odd(fake, process):
#         fake.update(process, {"sessionUpdate": "tool_call", "toolCallId": ["odd"], "title": "Odd id",
#                               "status": "in_progress"})
#         return fake.held()
#
#     fake = scripted(turns={"ODD": odd})
#
#     start(task, "ODD one")
#     until("the title shows", lambda: status(task) == {"status": "working", "detail": "Odd id"})
#
#     fake.release()
#     until("the turn ends", lambda: status(task) == {"status": "idle"})


# def test_a_turn_the_agents_exit_ends_has_its_last_message_when_failed_is_told(scripted, task):
#     seen = []
#
#     def watch(bead):
#         seen.append(((status(task) or {}).get("status"), acp.last_message(task["project"], bead)))
#
#     def first(text):
#         def turn(fake, process):
#             fake.update(process, chunk(text))
#             return "end_turn"
#         return turn
#
#     def exits(fake, process):
#         fake.update(process, {"sessionUpdate": "tool_call", "toolCallId": "t1",
#                               "title": "Run it", "status": "in_progress"})
#         fake.update(process, chunk("Second turn's words"))
#         process.end(1)
#         return None
#
#     scripted(turns={"FIRST": first("First turn's question?"), "EXITS": exits})
#     session = start(task, "FIRST go", on_change=watch)
#     until("the first turn ends", lambda: (status(task) or {}).get("status") == "idle")
#     assert acp.send(session, "EXITS go") is None
#     until("the failure is told", lambda: any(s == "failed" for s, _ in seen))
#     until("the turn is fully done", lambda: all(a.between.is_set() for a in acp._TASKS.values()))
#
#     assert next(msg for s, msg in seen if s == "failed") == "Second turn's words"
#     assert acp.last_message(task["project"], task["bead"]) == "Second turn's words"
#
#     seen.clear()
#
#     def garbled(fake, process):
#         fake.update(process, {"sessionUpdate": "tool_call", "toolCallId": "t2",
#                               "title": "Run it", "status": "in_progress"})
#         fake.update(process, chunk("Third turn's words"))
#         fake.update(process, {"sessionUpdate": "plan", "entries": 5})
#         return "end_turn"
#
#     scripted(turns={"FIRST": first("Middle turn's question?"), "GARBLED": garbled})
#     session = start(task, "FIRST go", on_change=watch)
#     until("the first turn ends", lambda: (status(task) or {}).get("status") == "idle")
#     assert acp.send(session, "GARBLED go") is None
#     until("the failure is told", lambda: any(s == "failed" for s, _ in seen))
#     until("the turn is fully done", lambda: all(a.between.is_set() for a in acp._TASKS.values()))
#
#     assert next(msg for s, msg in seen if s == "failed") == "Third turn's words"
#     assert acp.last_message(task["project"], task["bead"]) == "Third turn's words"


# def test_a_long_last_message_keeps_its_end(scripted, task):
#     said = "x" * 4999 + "?"
#
#     def chat(fake, process):
#         fake.update(process, chunk(said))
#         return "end_turn"
#
#     scripted(turns={"CHAT": chat})
#
#     start(task, "CHAT now")
#     until("the turn ends", lambda: (status(task) or {}).get("status") == "idle")
#
#     assert acp.last_message(task["project"], task["bead"]) == said[-2000:]
#     agent = [entry for entry in activity(task) if entry["kind"] == "agent"]
#     assert len(agent) == 1 and agent[0]["text"] == said[:2000]
