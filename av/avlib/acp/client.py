"""One agent process over ACP (`Agent`), and the table of the agents this process holds.

An `Agent` owns one process and its one session: its reader thread takes every message the agent sends
(an answer, a `session/update`, a permission request, drawn by permissions.card), its turn thread runs
the prompts one at a time, and its status is what those leave in `state`. It knows nothing of a harness
row: the supervisor (avlib.acp) starts the process, enters the agent in the table and opens the session.

The table (`_TASKS`, with `_OPENING` and its lock `_TABLE`) lives here because an agent that exits
between turns takes itself out of it (`_forget`). It is changed in place and never rebound, so the
supervisor imports those names. Of the acp modules it imports permissions only.
"""

from __future__ import annotations

import itertools
import json
import os
import queue
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from avlib.acp.permissions import _option, card

PROTOCOL = 1
LINE_CAP = 16 * 1024 * 1024  # bytes of one message from an agent; a longer line ends it as failed
CAUSE_CAP = 300  # characters of a failure's cause
ENTRY_CAP = 2000  # characters of one activity entry's text, and of the message a turn ended on
CANCEL_WAIT = 5.0  # seconds a cancelled turn has to answer, then the process to end on its stdin closing
SILENT = 20 * 60.0  # seconds a turn may run without a word from its agent before it waits on the user
TERM_WAIT = 2.0  # seconds after SIGTERM before SIGKILL
AUTH_REQUIRED = -32000
FINISHED = ("end_turn", "max_tokens", "max_turn_requests")
SIGN_IN = "Sign in to {} in a terminal, then press Try again."
REFUSED = "the agent refused to continue"
# Markdown closers that may follow the `?` a turn's last message asks with, once every trailing
# whitespace character is trimmed (`rstrip()` trims them all; the set keeps a space for what
# lies between the closers, as `? *` asks).
_QUESTION = " *_`'\"”’)]}"


def _one_line(text: str) -> str:
    return " ".join(text.split())[:CAUSE_CAP]


def _entry(kind: str, text: str = "") -> dict[str, Any]:
    return {"id": str(uuid4()), "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "kind": kind, "text": text[:ENTRY_CAP]}


class _Texts(queue.Queue[str | None]):
    """A turn thread's texts, stamped with the last one's arrival: a marked turn's watch interrupts
    for a text sent after its mark, never for one queued while the turn still spoke."""

    def __init__(self) -> None:
        super().__init__()
        self.at = 0.0  # the monotonic time the last text arrived

    def put(self, item: str | None, block: bool = True, timeout: float | None = None) -> None:
        super().put(item, block, timeout)
        self.at = time.monotonic()


@dataclass(frozen=True)
class Callbacks:
    """What an agent tells its server: `on_change(bead)` when its status changes, `on_alive(bead)` when it
    speaks. Either may be None, when nothing is told of that moment."""

    on_change: Callable[[str], None] | None = None
    on_alive: Callable[[str], None] | None = None


@dataclass(frozen=True)
class AgentSpec:
    """One task's agent to start or continue: where it runs (`project`, `worktree`), which task and harness
    it is, and what it tells its server (`callbacks`)."""

    project: Path
    bead: str
    worktree: Path
    harness: str
    callbacks: Callbacks = field(default_factory=Callbacks)


class Agent:
    """One agent process and its one session. Its reader thread takes every message the agent sends; its
    turn thread runs the prompts, one at a time, and each turn's watch tells when it has heard nothing
    for too long."""

    def __init__(self, spec: AgentSpec, process: Any) -> None:
        self.project = project_key(spec.project)
        self.bead, self.harness, self.worktree, self.process = spec.bead, spec.harness, str(spec.worktree), process
        self.on_change, self.on_alive = spec.callbacks.on_change, spec.callbacks.on_alive
        self.session = ""
        self.caps: dict[str, Any] = {}
        self.state: dict[str, Any] = {"status": "starting"}
        self.detail = ""
        self.model = ""  # the model the session runs on, when the agent offers a choice and its row reads one
        self.note = ""  # what a failure's cause starts with: the row's model was not found
        self.requests: dict[Any, dict[str, Any]] = {}  # open permission requests by id: {card, options}
        self.calls: dict[str, dict[str, Any]] = {}  # the turn's tool calls by id, as its updates left them
        self._current_call: str | None = None
        self.kind = ""  # the current tool call's ACP ToolKind, carried on a working status beside detail
        self.log: deque[dict[str, Any]] = deque(maxlen=200)  # the last entries of what the agent did
        self.message = ""  # the message the last finished turn ended on
        self._spoken: dict[str, Any] | None = None  # the agent entry message chunks still join into
        self._saying = ""  # the turn's message since its last tool call, plan update or permission request
        self.texts: _Texts = _Texts()
        self.turn = False
        self.between = threading.Event()  # set while no turn runs
        self.between.set()
        self._heard = threading.Event()  # a word from the agent, or its turn's end, pokes the silent watch
        self._heard_at = 0.0  # the monotonic time of its last word; a turn's start begins the count
        self._turn_count = 0  # the turns run: a watch stops with the one that started it
        self.stopping = False  # an exit from now on is av's doing, and changes no status
        self.ended = threading.Event()
        self.replaying: int | None = None  # the session/load whose replayed history is dropped
        self._ids = itertools.count(1)
        self._waiting: dict[int, tuple[threading.Event, list[dict[str, Any]]]] = {}
        self._lock = threading.RLock()
        self._write = threading.Lock()
        self._said: deque[str] = deque(maxlen=20)  # the last lines of its stderr
        self._stderr = threading.Thread(target=self._read_stderr, daemon=True)

    def begin(self) -> None:
        self._stderr.start()
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._turns, daemon=True).start()

    def opened(self, session: str) -> bool:
        """Take the session a start or resume got, under the lock its start's watch reads. False when
        that watch already gave the start up: its process is being killed, so the caller must not
        answer a session of a dying agent."""
        with self._lock:
            if self.stopping:
                return False
            self.session = session
            return True

    # The wire.

    def _put(self, message: dict[str, Any]) -> None:
        try:
            with self._write:
                self.process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")
                self.process.stdin.flush()
        except (OSError, ValueError):
            pass  # it is gone; the reader sees the end

    def request(self, method: str, params: dict[str, Any], timeout: float | None, replay: bool = False) -> dict[str, Any]:
        """The agent's answer: a message with `result` or `error`; `{"exited": True}` when it ended first."""
        rid = next(self._ids)
        done: tuple[threading.Event, list[dict[str, Any]]] = (threading.Event(), [])
        with self._lock:
            if self.ended.is_set():
                return {"exited": True}
            self._waiting[rid] = done
            if replay:
                self.replaying = rid
        self._put({"id": rid, "method": method, "params": params})
        if not done[0].wait(timeout):
            with self._lock:
                self._waiting.pop(rid, None)
            return {"error": {"message": f"{method} had no answer in {timeout:g} s"}}
        return done[1][0]

    def _read(self) -> None:
        while True:
            line = self.process.stdout.readline(LINE_CAP + 1)
            if not line:
                break
            if len(line) > LINE_CAP:
                self._drop(f"the agent sent a message over {LINE_CAP} bytes")
                break
            try:
                message = json.loads(line)
            except ValueError:
                continue  # not a message: some agents log to stdout
            if isinstance(message, dict):
                try:
                    self._take(message)
                except Exception as e:  # a shape the protocol does not have: this thread ending would leave it Working, unread
                    self._drop(f"the agent sent a message av could not read: {e!r}")
                    break
        self._exited()

    def _drop(self, cause: str) -> None:
        """Fail the agent with `cause` and end its process: nothing it sends is read from here on."""
        self._fail(cause)
        self.stopping = True
        self.process.kill()

    def _read_stderr(self) -> None:
        for line in iter(lambda: self.process.stderr.readline(4096), b""):
            if text := line.decode(errors="replace").strip():
                self._said.append(text)

    def _take(self, message: dict[str, Any]) -> None:
        with self._lock:
            self._heard_at = time.monotonic()
            self._heard.set()  # a message that parses is a word: the turn is not silent
        if "method" not in message:
            with self._lock:
                if message.get("id") == self.replaying:
                    self.replaying = None
                done = self._waiting.pop(message.get("id"), None)  # type: ignore[arg-type]
            if done:
                done[1].append(message)
                done[0].set()
        elif "id" in message:
            self._asked(message)
        elif message["method"] == "session/update":
            self._updated(message.get("params") or {})

    def _asked(self, message: dict[str, Any]) -> None:
        """A request from the agent: a permission is shown as waiting, or denied at once when the board
        cannot show it (`card`), the task's activity then naming the reason; any other method is not
        offered."""
        params = message.get("params") or {}
        if message["method"] != "session/request_permission" or not isinstance(params, dict):
            return self._put({"id": message["id"], "error": {"code": -32601, "message": f"Method not found: {message['method']}"}})
        options = [o for o in params.get("options") or [] if isinstance(o, dict)]
        update: dict[str, Any] = params["toolCall"] if isinstance(params.get("toolCall"), dict) else {}
        with self._lock:
            call = update.get("toolCallId")
            earlier = self.calls.get(call, {}) if isinstance(call, str) else {}
            merged = {**earlier, **{k: v for k, v in update.items() if v is not None}}
            shown = card(message["id"], merged, options)
            title = merged.get("title")
            entry = self._note("permission", title if isinstance(title, str) else "")
            if isinstance(shown, dict) and self.turn:
                shown["asked_at"] = entry["at"]
                self.requests[message["id"]] = {"card": shown, "options": options}
            elif isinstance(shown, dict):
                shown = "it came with no turn running"
        self._tell(entry)
        if isinstance(shown, str):
            print(f"av: {self.bead}: a permission request was denied unshown: {shown}", flush=True)
            deny = _option(options, "reject_once", "reject_always")
            outcome = {"outcome": "selected", "optionId": deny} if deny else {"outcome": "cancelled"}
            self._tell(self._note("permission", f"{'denied' if deny else 'withdrawn'} unshown: {shown}"))
            return self._put({"id": message["id"], "result": {"outcome": outcome}})
        self._asking()

    def _updated(self, params: dict[str, Any]) -> None:
        self._call(self.on_alive)
        update: dict[str, Any] = params["update"] if isinstance(params.get("update"), dict) else {}
        told: dict[str, Any] | None = None
        working = False
        with self._lock:
            if self.replaying is not None:
                return  # the history session/load replays is not what the agent does now
            kind = update.get("sessionUpdate")
            fresh = False
            if kind in ("tool_call", "tool_call_update"):
                told, fresh = self._update_call(update)
            elif kind == "agent_message_chunk":
                told = self._logged_said(update)
            elif kind == "plan":
                steps = [e.get("content") for e in update.get("entries") or [] if isinstance(e, dict) and e.get("status") == "in_progress"]
                # A plan update ends the turn's message even when it leaves no entry.
                self._spoken, self._saying = None, ""
                if steps:
                    self.detail = str(steps[0])
                    self._current_call, self.kind = None, ""
                    fresh = True
                    told = self._note("plan", str(steps[0]))
            # A word ends the mark whatever it says; unmarked, only a fresh detail rewrites working.
            working = "silent" in self.state or (fresh and self.state["status"] == "working")
        self._tell(told)
        if working:
            self._set({"status": "working", **({"detail": self.detail} if self.detail else {}),
                       **({"kind": self.kind} if self.kind else {})})

    def _update_call(self, update: dict[str, Any]) -> tuple[dict[str, Any] | None, bool]:
        """Log every tool update, but only the current call sets the working detail."""
        cid = update.get("toolCallId")
        if not isinstance(cid, str):
            if not isinstance(update.get("title"), str):
                return None, False
            # A tool call whose id cannot be read leaves no entry but still ends the message.
            self._spoken, self._saying = None, ""
            self._current_call, self.detail, self.kind = None, update["title"], ""
            return None, True
        fields = {k: v for k, v in update.items() if v is not None and k != "sessionUpdate"}
        call = self.calls[cid] = {**self.calls.get(cid, {}), **fields}
        entry = self._logged_call(update)
        if update["sessionUpdate"] == "tool_call":
            self._current_call = cid
        if cid != self._current_call:
            return entry, False
        self.detail = call["title"] if isinstance(call.get("title"), str) else ""
        self.kind = str(call.get("kind") or "")
        return entry, True

    def _exited(self) -> None:
        self._stderr.join(1.0)
        try:
            code: int | None = self.process.wait(1.0)
        except subprocess.TimeoutExpired:
            code = None
        with self._lock:
            mid = not self.stopping and (self.turn or self.state["status"] == "starting")
            quiet = not self.stopping and not mid and self.state["status"] != "failed"
            waiting, self._waiting = self._waiting, {}
            self.ended.set()
            self._heard.set()  # a turn's watch ends with the agent
        if mid:
            self._fail(self._said[-1] if self._said else f"the agent exited with status {code}")
        for done in waiting.values():
            done[1].append({"exited": True})
            done[0].set()
        self.texts.put(None)
        with self._write:  # what it read from and wrote to; stderr only once its reader is done with it
            for pipe in (self.process.stdin, self.process.stdout, *(() if self._stderr.is_alive() else (self.process.stderr,))):
                try:
                    pipe.close()
                except OSError:
                    pass
        if quiet:
            _forget(self)  # between turns: the task has no agent now
            self._call(self.on_change)

    # Status.

    def _set(self, state: dict[str, Any]) -> None:
        with self._lock:
            if state == self.state:
                return
            self.state = state
        self._call(self.on_change)

    def _fail(self, cause: str) -> None:
        cause = _one_line(cause) or "the agent failed"
        with self._lock:
            if self.turn:  # a turn this ends: fix its last message before the buffer is emptied
                self.message = self._saying[-ENTRY_CAP:]
        self._tell(self._note("turn", f"failed: {cause}"))
        self._set({"status": "failed", "cause": _one_line(f"{self.note}: {cause}" if self.note else cause)})

    def _call(self, callback: Callable[[str], None] | None) -> None:
        if callback:
            try:
                callback(self.bead)
            except Exception as e:  # the agent's messages are read whatever a listener does
                print(f"av: a callback for {self.bead} failed: {e!r}", flush=True)

    # Activity.

    def _note(self, kind: str, text: str) -> dict[str, Any]:
        """One entry appended under the lock; the caller tells the listener of it outside it."""
        entry = _entry(kind, text)
        with self._lock:
            self._spoken, self._saying = None, ""
            self.log.append(entry)
        return entry

    def _tell(self, entry: dict[str, Any] | None) -> None:
        """Tell the one listener of a new or updated entry, a copy of it (a consumer may keep it past a
        later update); a listener that raises is logged, and the agent's messages are still read, as
        `_call` does for `on_change`."""
        if _LISTENER is None or entry is None:
            return
        entry = dict(entry)
        if isinstance(entry.get("tool"), dict):
            entry["tool"] = dict(entry["tool"])
        try:
            _LISTENER(self.project, self.bead, entry)
        except Exception as e:
            print(f"av: a listener for {self.bead} failed: {e!r}", flush=True)

    def _logged_call(self, update: dict[str, Any]) -> dict[str, Any] | None:
        """The call's tool entry: a new one for `tool_call`; the same id's, updated in place, for
        `tool_call_update` (or a new one when none is held), so an update adds nothing to the log. None
        for an update that leaves the entry as it was (one that carries output alone), as for a message."""
        cid = update["toolCallId"]
        call = self.calls[cid]
        entry = None
        if update["sessionUpdate"] == "tool_call_update":
            entry = next((e for e in reversed(self.log)
                          if e.get("kind") == "tool" and isinstance(e.get("tool"), dict) and e["tool"].get("id") == cid), None)
        before = None  # a new entry is told whatever it holds
        if entry is None:
            entry = _entry("tool")
            entry["tool"] = {"id": cid, "kind": "", "status": ""}
            self.log.append(entry)
        else:
            before = (entry["text"], dict(entry["tool"]))
        tool = entry["tool"]
        for name in ("kind", "status"):
            if isinstance(call.get(name), str):
                tool[name] = call[name]
        if isinstance(call.get("title"), str):
            entry["text"] = str(call["title"])[:ENTRY_CAP]
        self._spoken, self._saying = None, ""
        return entry if (entry["text"], tool) != before else None

    def _logged_said(self, update: dict[str, Any]) -> dict[str, Any] | None:
        """The agent's message: consecutive chunks join into the one entry until another kind arrives,
        and into `_saying`, the message the turn's end keeps. None for a chunk that leaves the entry as
        it was (an empty one, or any past `ENTRY_CAP`): the listener is told of no entry that did not change."""
        content = update.get("content")
        text = content.get("text") if isinstance(content, dict) and isinstance(content.get("text"), str) else None
        if text is None:
            return None  # a chunk without text says nothing
        before = None  # a new entry is told whatever it holds
        if not self.log or self.log[-1] is not self._spoken:
            self._spoken = _entry("agent")
            self.log.append(self._spoken)
        else:
            before = self._spoken["text"]
        self._spoken["text"] = (self._spoken["text"] + text)[:ENTRY_CAP]
        self._saying = (self._saying + text)[-ENTRY_CAP:]
        return self._spoken if self._spoken["text"] != before else None

    def failure(self, answer: dict[str, Any]) -> str:
        """The cause an answer of the agent carries: how to sign in for auth_required, else its own words."""
        error = answer.get("error") or {}
        if error.get("code") == AUTH_REQUIRED:
            return SIGN_IN.format(self.harness)
        said = error.get("message") or ""
        if isinstance(error.get("data"), str | dict):
            said = f"{said}: {error['data']}" if said else str(error["data"])
        return _one_line(str(said)) or "the agent answered an error"

    # Turns.

    def _turns(self) -> None:
        while (text := self.texts.get()) is not None:
            with self._lock:
                self.turn, self._current_call, self.detail, self.kind = True, None, "", ""
                self._heard_at = time.monotonic()
                turn_count = self._turn_count = self._turn_count + 1
                self.between.clear()
            self._tell(self._note("you", text))
            self._set({"status": "working"})
            threading.Thread(target=self._watch, args=(turn_count,), daemon=True).start()
            prompt = {"sessionId": self.session, "prompt": [{"type": "text", "text": text}]}
            answer = self.request("session/prompt", prompt, None)
            with self._lock:  # a request left open is withdrawn with its turn
                self.turn = False
                self._heard.set()  # the turn's watch ends with it
                withdrawn = len(self.requests)
                self.requests.clear()
                self.calls.clear()
                # The last message is set before the status is told - here, or in `_fail` when the agent's end ended the turn.
                if not answer.get("exited"):
                    self.message = self._saying[-ENTRY_CAP:]
                self._saying, self._spoken = "", None
            for _ in range(withdrawn):
                self._tell(self._note("permission", "withdrawn"))
            if not answer.get("exited") and not self.stopping:
                self._ended_turn(answer)
            self.between.set()

    def _ended_turn(self, answer: dict[str, Any]) -> None:
        reason = (answer.get("result") or {}).get("stopReason")
        if "error" in answer:
            self._fail(self.failure(answer))
        elif reason == "refusal":
            self._fail(REFUSED)
        else:  # end_turn, max_tokens, max_turn_requests, or a cancel (a silent turn's interrupt, or one av did not ask for)
            self._tell(self._note("turn", str(reason or "ended")))
            state: dict[str, Any] = {"status": "idle"}
            if reason != "end_turn":
                # A turn that ended another way says why: the board's JSON and the continue rule read it.
                state["reason"] = str(reason or "ended")
            elif self.message.rstrip().rstrip(_QUESTION).rstrip().endswith("?"):
                # Its last message asks: the board's JSON shows it and the count starts again.
                state["asks"] = True
            self._set(state)

    def _watch(self, turn_count: int) -> None:
        """One turn's watch, started with it and stopped with it: SILENT without a word from the
        agent while nothing is asked marks the turn waiting on the user (the board's Needs you;
        the turn still runs, and a word makes it working again). A text sent after the mark cancels
        the turn, so the text prompts next rather than queueing behind a turn that never ends; one
        queued before it waits for the turn's end, as it always did."""
        marked = 0.0  # when this watch marked the turn: only a text after it interrupts
        while True:
            interrupt, changed = False, False
            with self._lock:
                mine = self.turn and self._turn_count == turn_count
                if not mine or self.ended.is_set() or self.state["status"] == "failed":
                    return
                now = time.monotonic()
                elapsed = now - self._heard_at
                if "silent" in self.state:
                    interrupt, left = self.texts.at > marked, min(SILENT, 0.25)
                elif self.requests or self.state["status"] != "working":
                    left = min(SILENT, 1.0)  # it already waits on a request: look again soon
                elif elapsed < SILENT:
                    left = SILENT - elapsed
                else:
                    marked = now
                    minutes = int(elapsed // 60)
                    self.state = {"status": "waiting", "silent": minutes,
                                  "detail": f"No word from the agent for {minutes} minutes"}
                    changed, left = True, min(SILENT, 0.25)
            if changed:
                self._call(self.on_change)
            if interrupt:
                self._put({"method": "session/cancel", "params": {"sessionId": self.session}})
                self.between.wait(CANCEL_WAIT)
                return
            self._heard.wait(left)
            self._heard.clear()

    def answer(self, request: Any, outcome: dict[str, Any]) -> bool:
        with self._lock:
            held = self.requests.pop(request, None)
            if held is not None:  # the silence count runs from the answer too, not the request's age
                self._heard_at = time.monotonic()
                self._heard.set()
        if held is None:
            return False
        if outcome.get("outcome") == "cancelled":
            said = "withdrawn"
        else:
            option: dict[str, Any] = next(
                (o for o in held["options"] if o.get("optionId") == outcome.get("optionId")), {})
            said = "allowed" if str(option.get("kind") or "").startswith("allow") else "denied"
        self._tell(self._note("permission", said))
        self._put({"id": request, "result": {"outcome": outcome}})
        self._asking()
        return True

    def _asking(self) -> None:
        """The status while a turn runs: waiting on its first open request, else working."""
        with self._lock:
            if not self.turn:
                return  # the turn ended: its status is the end's
            first = next(iter(self.requests.values()), None)
            state = {"status": "waiting", "request": first["card"]} if first else {
                "status": "working", **({"detail": self.detail} if self.detail else {}),
                **({"kind": self.kind} if self.kind else {})}
            if state == self.state:
                return
            self.state = state
        self._call(self.on_change)

    def end(self, cancel: bool = True) -> int:
        """Stop: cancel a running turn (every open permission request answered cancelled) and wait for it,
        then close stdin; SIGTERM when it has not ended, SIGKILL after that. Answers its pid."""
        self.stopping = True
        if cancel and not self.between.is_set():
            self._put({"method": "session/cancel", "params": {"sessionId": self.session}})
            for request in list(self.requests):
                self.answer(request, {"outcome": "cancelled"})
            self.between.wait(CANCEL_WAIT)
        self.close()
        for wait, signal in ((CANCEL_WAIT, self.process.terminate), (TERM_WAIT, self.process.kill)):
            if self.ended.wait(wait):
                break
            signal()
        self.ended.wait(TERM_WAIT)
        return int(self.process.pid)

    def close(self) -> None:
        self.texts.put(None)
        try:
            with self._write:
                self.process.stdin.close()
        except OSError:
            pass


# --- the agents this process holds ----------------------------------------------------------------

_TASKS: dict[tuple[str, str], Agent] = {}
# The tasks whose agent is being spawned: found to have none, and not yet in the table.
_OPENING: set[tuple[str, str]] = set()
_TABLE = threading.Lock()
_LISTENER: Callable[[str, str, dict[str, Any]], None] | None = None  # the one activity listener acp.listen sets


def _listen(listener: Callable[[str, str, dict[str, Any]], None] | None) -> None:
    global _LISTENER
    _LISTENER = listener


def project_key(project: Path | str) -> str:
    return os.path.realpath(project)


def _forget(agent: Agent) -> None:
    with _TABLE:
        if _TASKS.get((agent.project, agent.bead)) is agent:
            del _TASKS[(agent.project, agent.bead)]
