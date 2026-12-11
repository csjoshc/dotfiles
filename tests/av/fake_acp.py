"""An ACP agent in this process, on three pipes, standing in for an agent's ACP server. No process starts.

`FakeAgent.spawn` stands where `supervisor._spawn` starts a real server: it answers a `Process` whose stdin,
stdout and stderr are pipes to a thread speaking ACP v1 (JSON-RPC 2.0, one message per line).

The contract the client under test can rely on:
- `initialize` answers protocol version 1, `loadSession` and `sessionCapabilities.resume` as the fake
  was made with, and no auth methods.
- `session/new` answers `{sessionId: <session>}`, once `hold_new` is set when the fake was given one;
  a fake made with `needs_login` answers the `auth_required` error (-32000) instead.
- `session/load` replays one tool call titled "Earlier work" as a `session/update`, then answers null;
  `session/resume` answers `{}`. Either answers "Method not found" when not advertised.
- A fake made with `modes` lists them in the answers of `session/new`, `session/load` and
  `session/resume` (`modes.availableModes`, the first current); `session/set_mode` answers `{}` for one
  of them, else (or always, when made with `mode_fails`) an error naming the mode.
- A fake made with `models` lists them the same way as a `model` select in `configOptions`;
  `session/set_config_option` answers the options for one of them, else an error naming the value.
- `session/prompt`: the first marker word in its text decides the turn.
  WAIT reports a tool call "Run the tests", retitles it "Run the tests again", and holds the turn
  until `release()` (end_turn) or a `session/cancel` (cancelled);
  PLAN reports a plan whose step in progress is "Write the fix" and holds the turn as WAIT does;
  ASK sends `session/request_permission` (its `toolCall` and `options` as the fake was made with, else
  an execute of `rm -rf build` offering allow_once "yes" and reject_once "no") and ends the turn once
  answered: cancelled when the answer was, else end_turn;
  ABANDON sends the same request and holds the turn as WAIT does, never waiting for the answer;
  HANG holds the turn until a `session/cancel`;
  FAIL answers a JSON-RPC error, "the model is overloaded";
  REFUSE answers stopReason refusal;
  CRASH writes two lines on stderr, the last over 300 characters, and exits with status 1 mid-turn;
  any other text reports a tool call "Read the brief" and answers end_turn.
- A fake made with `turns={WORD: script}` has WORD as a marker word too, and `script(fake, process)` runs
  the turn of a prompt whose first marker word it is, in the built-in turn's place when WORD has one.
  What the script answers ends the turn as a built-in turn's answer does: a str is the stop reason, a
  dict a JSON-RPC error, and None no answer at all, for a script that ended the process itself.
  A script sends a `session/update` with `fake.update(process, update)` and any other message with
  `process.say(message)`, reads what the client sent in `fake.seen`, and waits with `fake.held()`:
  end_turn after `release()`, cancelled after a `session/cancel`. A turn's start forgets an earlier
  release and cancel, so a test calls `release()` once it has seen something the script sent.
- A fake made with `answers={method: answer}` asks `answer(fake, process, rid, params)` first for a
  request of that method. True says it took the request: it answered it with `process.say(...)`, or left
  it unanswered on purpose, and the fake says nothing more. False lets the fake answer as above.
  The fake reads nothing more from the client until `answer` returns. A prompt is a turn, not a request:
  `session/prompt` goes to `turns`.
- Its stdin closing ends it with status 0; `terminate()` and `kill()` end it at once.

What it saw is kept for the test: `seen` holds (method, params) for every message the client sent,
and ("answer", result) for each answer to a request of the fake's own.
"""

from __future__ import annotations

import itertools
import json
import os
import select
import threading
import time
from collections.abc import Callable
from typing import Any

_PIDS = itertools.count(90001)
REPLAYED = "Earlier work"
MARKERS = ("WAIT", "PLAN", "ASK", "ABANDON", "HANG", "FAIL", "REFUSE", "CRASH")
ASK_TOOL = {"toolCallId": "t2", "title": "Delete the build folder", "kind": "execute", "status": "pending",
            "rawInput": {"command": "rm -rf build"}}
ASK_OPTIONS = [
    {"optionId": "yes", "name": "Allow once", "kind": "allow_once"},
    {"optionId": "no", "name": "Reject", "kind": "reject_once"},
]
CRASH_TAIL = "fatal: lost the connection to the model " + "x" * 400


class Process:
    """What `subprocess.Popen` gives the client: the pipes, a pid and the process's end."""

    def __init__(self, agent: FakeAgent) -> None:
        to_agent, self._stdin_end = os.pipe()
        self._stdout_end, from_agent = os.pipe()
        self._stderr_end, errors = os.pipe()
        self.stdin = os.fdopen(self._stdin_end, "wb")
        self.stdout = os.fdopen(self._stdout_end, "rb")
        self.stderr = os.fdopen(self._stderr_end, "rb")
        self._in = os.fdopen(to_agent, "rb")
        self._out = os.fdopen(from_agent, "wb")
        self._err = os.fdopen(errors, "wb")
        self.pid = next(_PIDS)
        self.returncode: int | None = None
        self.signals: list[str] = []
        self.ended = threading.Event()
        self._write = threading.Lock()
        self.agent = agent
        threading.Thread(target=agent.serve, args=(self,), daemon=True).start()

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        import subprocess

        if not self.ended.wait(timeout):
            raise subprocess.TimeoutExpired("fake-acp", timeout or 0)
        assert self.returncode is not None
        return self.returncode

    def terminate(self) -> None:
        self.signals.append("TERM")
        self.end(-15)

    def kill(self) -> None:
        self.signals.append("KILL")
        self.end(-9)

    def end(self, code: int) -> None:
        with self._write:
            if self.ended.is_set():
                return
            self.returncode = code
            for end in (self._out, self._err):
                end.close()
            self.ended.set()

    def say(self, message: dict[str, Any]) -> None:
        with self._write:
            if not self.ended.is_set():
                self._out.write(json.dumps(message).encode() + b"\n")
                self._out.flush()

    def complain(self, text: str) -> None:
        with self._write:
            if not self.ended.is_set():
                self._err.write(text.encode())
                self._err.flush()


class FakeAgent:
    """One scripted agent; each process it is spawned as speaks the contract in the module docstring."""

    def __init__(self, session: str = "sess-1", load: bool = True, resume: bool = True, needs_login: bool = False,
                 hold_new: threading.Event | None = None, modes: tuple[str, ...] = (),
                 mode_fails: bool = False, models: tuple[str, ...] = (), tool: dict[str, Any] | None = None,
                 options: list[dict[str, Any]] | None = None, first_request: int = 1001,
                 turns: dict[str, Callable[[FakeAgent, Process], str | dict[str, Any] | None]] | None = None,
                 answers: dict[str, Callable[[FakeAgent, Process, int, Any], bool]] | None = None) -> None:
        self.session, self.load, self.resume, self.needs_login = session, load, resume, needs_login
        self.hold_new = hold_new  # session/new is answered once this is set
        self.modes, self.mode_fails, self.models = modes, mode_fails, models
        self.tool, self.options = tool or ASK_TOOL, ASK_OPTIONS if options is None else options  # what ASK asks
        self._turn_of, self._answer_of = turns or {}, answers or {}  # from the test: a word's turn, a method's answer
        self.asked: list[int] = []  # the id of each permission request sent
        self.seen: list[tuple[str, Any]] = []
        self.spawned: list[tuple[Process, str]] = []  # each process, and the directory it was started in
        self._release = threading.Event()
        self._cancel = threading.Event()
        self._answers: dict[int, Any] = {}
        self._answered = threading.Condition()
        self._ids = itertools.count(first_request)
        self.turns_at_once = 0
        self._turns = 0
        self._lock = threading.Lock()

    # The seam: what supervisor._spawn would start.
    def spawn(self, row: Any, cwd: Any) -> Process:
        process = Process(self)
        self.spawned.append((process, str(cwd)))
        return process

    @property
    def process(self) -> Process:
        return self.spawned[-1][0]

    def methods(self) -> list[str]:
        return [method for method, _ in self.seen]

    def prompts(self) -> list[str]:
        return ["".join(block.get("text", "") for block in params["prompt"]) for method, params in self.seen if method == "session/prompt"]

    def release(self) -> None:
        """End a WAIT or PLAN turn with end_turn."""
        self._release.set()

    def serve(self, process: Process) -> None:
        held = b""
        while not process.ended.is_set():
            if not select.select([process._in], [], [], 0.02)[0]:
                continue
            more = os.read(process._in.fileno(), 65536)  # not readline: what a buffer holds, select does not see
            if not more:
                process.end(0)
                break
            held += more
            while b"\n" in held:
                line, held = held.split(b"\n", 1)
                self._take(process, json.loads(line))
        process._in.close()

    def _take(self, process: Process, message: dict[str, Any]) -> None:
        if "method" not in message:
            self.seen.append(("answer", message.get("result")))
            with self._answered:
                self._answers[message["id"]] = message.get("result")
                self._answered.notify_all()
            return
        method, params, rid = message["method"], message.get("params"), message.get("id")
        self.seen.append((method, params))
        if method == "session/cancel":
            self._cancel.set()
        elif method == "session/prompt":
            threading.Thread(target=self._turn, args=(process, rid, params), daemon=True).start()
        elif rid is not None:
            self._answer(process, rid, method, params)

    def _answer(self, process: Process, rid: int, method: str, params: Any) -> None:
        answer = self._answer_of.get(method)
        if answer and answer(self, process, rid, params):
            return  # the test's answer took the request
        if method == "initialize":
            caps: dict[str, Any] = {"loadSession": self.load, "sessionCapabilities": {"resume": {}} if self.resume else {}}
            return process.say({"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": 1, "agentCapabilities": caps, "authMethods": []}})
        if method == "session/new" and self.hold_new:
            self.hold_new.wait(10)
        if method == "session/new" and self.needs_login:
            return process.say({"jsonrpc": "2.0", "id": rid, "error": {"code": -32000, "message": "Authentication required"}})
        listed: dict[str, Any] = {"modes": {"currentModeId": self.modes[0], "availableModes": [{"id": m, "name": m} for m in self.modes]}} if self.modes else {}
        if self.models:
            options = [{"value": m, "name": m} for m in self.models]
            listed["configOptions"] = [{"id": "model", "name": "Model", "category": "model", "type": "select",
                                        "currentValue": self.models[0], "options": options}]
        if method == "session/new":
            return process.say({"jsonrpc": "2.0", "id": rid, "result": {"sessionId": self.session, **listed}})
        if method == "session/load" and self.load:
            self.update(process, {"sessionUpdate": "tool_call", "toolCallId": "old", "title": REPLAYED, "status": "completed"})
            return process.say({"jsonrpc": "2.0", "id": rid, "result": listed or None})
        if method == "session/resume" and self.resume:
            return process.say({"jsonrpc": "2.0", "id": rid, "result": listed})
        if method in ("session/set_mode", "session/set_config_option"):
            return process.say({"jsonrpc": "2.0", "id": rid, **self._setting(method, params, listed)})
        process.say({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {method}"}})

    def _setting(self, method: str, params: Any, listed: dict[str, Any]) -> dict[str, Any]:
        """The answer to a mode or model set: the result, or an error naming what was not offered."""
        if method == "session/set_mode":
            ok, said = params.get("modeId") in self.modes and not self.mode_fails, f"no mode {params.get('modeId')}"
            return {"result": {}} if ok else {"error": {"code": -32602, "message": said}}
        if params.get("configId") == "model" and params.get("value") in self.models:
            return {"result": {"configOptions": listed["configOptions"]}}
        return {"error": {"code": -32602, "message": f"no model {params.get('value')}"}}

    def update(self, process: Process, update: dict[str, Any]) -> None:
        """Send one `session/update` of this session."""
        process.say({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": self.session, "update": update}})

    def _turn(self, process: Process, rid: int, params: dict[str, Any]) -> None:
        with self._lock:
            self._turns += 1
            self.turns_at_once = max(self.turns_at_once, self._turns)
        try:
            text = "".join(block.get("text", "") for block in params["prompt"])
            marker = next((word for word in text.split() if word in MARKERS or word in self._turn_of), "")
            self._release.clear()
            self._cancel.clear()
            script = self._turn_of.get(marker)
            outcome = script(self, process) if script else getattr(self, f"_{marker.lower()}", self._plain)(process)
        finally:
            with self._lock:
                self._turns -= 1
        if isinstance(outcome, dict):
            process.say({"jsonrpc": "2.0", "id": rid, "error": outcome})
        elif outcome is not None:
            process.say({"jsonrpc": "2.0", "id": rid, "result": {"stopReason": outcome}})

    def held(self) -> str:
        """Hold the turn: its stop reason, end_turn once `release()` is called or cancelled once the client cancels."""
        while not self._release.is_set():
            if self._cancel.is_set():
                return "cancelled"
            time.sleep(0.005)
        return "end_turn"

    def _plain(self, process: Process) -> str:
        self.update(process, {"sessionUpdate": "tool_call", "toolCallId": "t0", "title": "Read the brief", "status": "completed"})
        return "end_turn"

    def _wait(self, process: Process) -> str:
        self.update(process, {"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "Run the tests", "status": "in_progress"})
        self.update(process, {"sessionUpdate": "tool_call_update", "toolCallId": "t1", "title": "Run the tests again"})
        self.update(process, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "running"}})
        return self.held()

    def _plan(self, process: Process) -> str:
        entries = [
            {"content": "Read the code", "priority": "high", "status": "completed"},
            {"content": "Write the fix", "priority": "high", "status": "in_progress"},
            {"content": "Run the tests", "priority": "medium", "status": "pending"},
        ]
        self.update(process, {"sessionUpdate": "plan", "entries": entries})
        return self.held()

    def _request(self, process: Process) -> int:
        rid = next(self._ids)
        self.asked.append(rid)
        params = {"sessionId": self.session, "toolCall": self.tool, "options": self.options}
        process.say({"jsonrpc": "2.0", "id": rid, "method": "session/request_permission", "params": params})
        return rid

    def answer_to(self, rid: int) -> Any:
        """What the client answered request `rid`, or None while it has not."""
        with self._answered:
            return self._answers.get(rid)

    def _ask(self, process: Process) -> str:
        rid = self._request(process)
        with self._answered:
            self._answered.wait_for(lambda: rid in self._answers or process.ended.is_set(), timeout=10)
        answer = self._answers.get(rid) or {}
        return "cancelled" if answer.get("outcome", {}).get("outcome") == "cancelled" else "end_turn"

    def _abandon(self, process: Process) -> str:
        self._request(process)
        return self.held()

    def _hang(self, process: Process) -> str:
        self._cancel.wait(10)
        return "cancelled"

    def _fail(self, process: Process) -> dict[str, Any]:
        return {"code": -32603, "message": "the model is overloaded"}

    def _refuse(self, process: Process) -> str:
        return "refusal"

    def _crash(self, process: Process) -> None:
        process.complain("starting turn\n" + CRASH_TAIL + "\n")
        time.sleep(0.02)
        process.end(1)
        return None
