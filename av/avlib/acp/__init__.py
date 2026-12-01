"""The av server's one ACP client: each task's agent is a process the server starts in the task's worktree
and owns, spoken to over its stdio in the Agent Client Protocol (v1: JSON-RPC 2.0, one message a line).

`start` opens one session (`session/new` in the worktree) and prompts the brief; `send` prompts again,
one prompt at a time, a text sent during a turn going next; `stop` cancels a turn and ends the process;
`resume` continues a session in a new process with `session/resume`, else `session/load`, else says
the harness cannot. The client offers the agent nothing (no `fs/*`, no `terminal/*`): it uses its own
tools. It never calls `authenticate`: an agent that wants a login fails the start and says how.

A task's status is read from its session, never stored: `starting` until `session/new` answers,
`working` while a prompt runs (with the tool call or plan step in progress), `waiting` while a
permission request is open or the turn has had no word from its agent for `client.SILENT` (`silent`),
`idle` after a turn ends (with `asks` or the stop `reason`), `failed` with the agent's own words. A process
that exits between turns leaves the task with no agent. A permission request is drawn as the board's
card (`card`, permissions.py) and answered once only (`answer`); one the board cannot show whole is denied at once,
and a turn's end or a Stop withdraws one left open. `statuses` answers from this process in the
server (`host`), and from the server's API in any other process, such as a board's watcher.

One table, `HARNESSES` (harnesses.py), has a row per harness with an ACP server: how it starts, what it needs, and
the trust it asks first (only Codex's, read from its config and never written: codex-acp trusts each
session's folder in memory). Codex and Claude Code run through the adapters av/runtime.py installs. A
`g-` row starts its harness inside the user's launcher of that name (a work pack's gateway account).
Each session opens in its harness's most permissive mode where the agent offers one, as the user runs
agents in their TUIs, relying on the repo's guards and hooks.
A row is offered only once the live smoke (tests/av/live) has shown the user's merge gate refusing a
merge in its ACP sessions, as in its TUI (`gate`): the board must not be a way around the gate.
Every process starts through `_spawn`, which tests replace with a fake agent (tests/av/fake_acp.py).

This module is the supervisor and the package's face. harnesses.py holds the table and what its rows
probe, permissions.py the card, and client.py one agent's process and session (`Agent`) with the table
of the agents this process holds. Every function that reads a name tests replace on the package
(`HARNESSES`, `_spawn`, `_HOST`, and `resume` and `release`, which `reattach` and `stop` call) is
defined here, so each of those names has one binding.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from avlib import core
from avlib.acp.client import (
    _OPENING,
    _TABLE,
    _TASKS,
    AUTH_REQUIRED,
    CANCEL_WAIT,
    CAUSE_CAP,
    FINISHED,
    LINE_CAP,
    PROTOCOL,
    REFUSED,
    SIGN_IN,
    TERM_WAIT,
    Agent,
    _forget,
    _listen,
    project_key,
)
from avlib.acp.harnesses import (
    DEFAULT,
    HARNESSES,
    NODE_CACHE,
    NODE_MAJOR,
    PLACES,
    SESSION_MARKERS,
    UNPROVEN,
    Harness,
    trust_root,
)
from avlib.acp.permissions import CARD_CAP, card, invisible

# What other code reads as `acp.<name>`: the public names defined below, and those the modules of this
# package define, re-exported.
__all__ = [
    "AUTH_REQUIRED",
    "Agent",
    "CANCEL_WAIT",
    "CARD_CAP",
    "CAUSE_CAP",
    "DEFAULT",
    "FINISHED",
    "HARNESSES",
    "Harness",
    "LINE_CAP",
    "NODE_CACHE",
    "NODE_MAJOR",
    "PLACES",
    "PROTOCOL",
    "REFUSED",
    "Refusal",
    "SESSION_MARKERS",
    "SETUP_WAIT",
    "SIGN_IN",
    "STATUSES",
    "TERM_WAIT",
    "UNPROVEN",
    "activity",
    "answer",
    "card",
    "end_all",
    "held",
    "holds",
    "host",
    "in_flight",
    "invisible",
    "last_message",
    "listen",
    "live",
    "offers",
    "project_key",
    "reattach",
    "release",
    "resume",
    "send",
    "start",
    "status",
    "statuses",
    "stop",
    "trust_root",
]

SETUP_WAIT = 120.0  # seconds initialize, session/new, session/load or session/resume are given
STATUSES = ("starting", "working", "waiting", "idle", "failed")


@dataclass(frozen=True)
class Refusal(core.Refusal):
    """Why nothing was done (`said`, the core.Refusal every module shares), plus `gone` for resume
    only: the conversation itself cannot be continued, so the caller starts fresh. Left out of
    equality: it is what a refusal means, not what was said."""

    gone: bool = field(default=False, compare=False)


def offers(project: Path) -> dict[str, dict[str, str]]:
    """{harness: its trust offer} for each harness that can start here and asks one for `project`."""
    found = {}
    for row in HARNESSES.values():
        offer = row.trust_offer(project) if row.trusts else None
        if offer and not row.available():
            found[row.name] = offer
    return found


class _Group(subprocess.Popen[bytes]):
    """An agent's process, signalled with its process group (it leads one): a launcher's shell and the
    agent it runs, or an adapter and the CLI it drives, end together."""

    def send_signal(self, sig: int) -> None:
        self.poll()
        if self.returncode is None:
            try:
                os.killpg(self.pid, sig)
            except ProcessLookupError:
                pass
            except PermissionError:
                # macOS answers EPERM for a group whose only member is its exited, unreaped leader.
                super().send_signal(sig)


def _spawn(row: Harness, cwd: Path) -> Any:
    """Start a harness's ACP server in `cwd`: a Popen, or what a test gives in its place. Raises OSError."""
    argv, env = row.launch()
    return _Group(
        argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True
    )


# --- the agents this process holds ----------------------------------------------------------------

_HOST = False


def host() -> None:
    """Say this process is the av server: statuses are its own, not asked of the API."""
    global _HOST
    _HOST = True


def holding(session: str) -> Agent | None:
    with _TABLE:
        agents = list(_TASKS.values())
    return next((a for a in agents if a.session == session and session and not a.ended.is_set()), None)


def _open(project: Path, bead: str, harness: str, worktree: Path, on_change: Callable[[str], None] | None,
          on_alive: Callable[[str], None] | None) -> Agent | Refusal:
    """A new agent process for a task, initialized, or why there is none."""
    row = HARNESSES.get(harness)
    if row is None:
        return Refusal(f"{harness!r} is no harness av starts over ACP")
    key = (project_key(project), bead)
    # The task is taken under the lock, before its process starts: of two presses that both found it with no
    # agent, the second is refused rather than start a process on the same session that nothing would hold.
    with _TABLE:
        held = _TASKS.get(key)
        if key in _OPENING or (held and not held.ended.is_set()):
            return Refusal(f"an agent already runs {bead}")
        _OPENING.add(key)
    try:
        process = _spawn(row, Path(worktree))
        agent = Agent(key[0], bead, harness, str(worktree), process, on_change, on_alive)
        with _TABLE:
            _TASKS[key] = agent
    except OSError as e:
        return Refusal(f"{harness} could not start: {e.strerror or e}")
    finally:
        with _TABLE:
            _OPENING.discard(key)
    agent.begin()
    hello = {
        "protocolVersion": PROTOCOL,
        "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
        "clientInfo": {"name": "av", "version": "1"},
    }
    answer = agent.request("initialize", hello, SETUP_WAIT)
    if not isinstance(answer.get("result"), dict):
        return _failed(agent, answer)
    agent.caps = answer["result"].get("agentCapabilities") or {}
    return agent


def _failed(agent: Agent, answer: dict[str, Any], gone: bool = False) -> Refusal:
    """A start that did not get a session: the task is failed with why, and the process ended."""
    if not answer.get("exited"):
        agent._fail(agent.failure(answer))
    agent.end(cancel=False)
    return Refusal(agent.state.get("cause") or "the agent did not start", gone)


def _permissive(agent: Agent, opened: Any) -> dict[str, Any] | None:
    """Put a session just opened in its row's mode and on its row's model, each when the agent's answer
    `opened` offers it and it is not current: None, or the agent's answer when it refused."""
    row = HARNESSES[agent.harness]
    opened = opened if isinstance(opened, dict) else {}
    modes = opened.get("modes") if isinstance(opened.get("modes"), dict) else {}
    offered = [m.get("id") for m in modes.get("availableModes") or [] if isinstance(m, dict)]
    if row.mode and row.mode in offered and modes.get("currentModeId") != row.mode:
        answer = agent.request("session/set_mode", {"sessionId": agent.session, "modeId": row.mode}, SETUP_WAIT)
        if "result" not in answer:
            return answer
    if row.models is None:
        return None
    model = next((o for o in opened.get("configOptions") or [] if isinstance(o, dict) and o.get("id") == "model"), {})
    values = [v.get("value") for v in model.get("options") or [] if isinstance(v, dict)]
    chosen = next((m for m in row.models() if m in values), "")
    agent.model = chosen or str(model.get("currentValue") or "")
    if not chosen:
        agent.note = f"{row.name} started on {row.binary}'s own model, none its TUI used being found"
    elif model.get("currentValue") != chosen:
        params = {"sessionId": agent.session, "configId": "model", "value": chosen}
        answer = agent.request("session/set_config_option", params, SETUP_WAIT)
        if "result" not in answer:
            return answer
    return None


def start(project: Path, bead: str, worktree: Path, brief: str, harness: str, trust: bool = False,
          on_change: Callable[[str], None] | None = None, on_alive: Callable[[str], None] | None = None) -> str | Refusal:
    """Start a task's agent in its worktree and prompt the brief: the session id, or why not. A harness
    that asks for trust first (`trust_offer`) starts only with `trust`, the user's press."""
    row = HARNESSES.get(harness)
    offer = row.trust_offer(Path(worktree)) if row else None
    if offer and not trust:
        return Refusal(f"{harness} does not trust {offer['folder']} yet: Trust and start asks first")
    agent = _open(project, bead, harness, Path(worktree), on_change, on_alive)
    if isinstance(agent, Refusal):
        return agent
    answer = agent.request("session/new", {"cwd": str(worktree), "mcpServers": []}, SETUP_WAIT)
    session = (answer.get("result") or {}).get("sessionId") if isinstance(answer.get("result"), dict) else None
    if not isinstance(session, str) or not session:
        return _failed(agent, answer)
    agent.session = session
    refused = _permissive(agent, answer["result"])
    if refused:
        return _failed(agent, refused)
    agent.texts.put(brief)
    return session


# ACP's resource-not-found: the session an agent was asked to resume or load is one it does not have.
SESSION_GONE = -32002


def _codex_gone(error: dict[str, Any], session: str) -> bool:
    """What codex-acp (2.6.0) answers to a resume of a session it does not have: an internal error whose
    data.details names the thread it found no rollout for."""
    data = error.get("data")
    if not isinstance(data, dict):
        data = {}
    return error.get("code") == -32603 and data.get("details") == f"no rollout found for thread id {session}"


# Each harness's own answer for a session it does not have, as a predicate on the error, never on free
# text alone. SESSION_GONE is the protocol default for every harness.
_GONE_BY: dict[str, Callable[[dict[str, Any], str], bool]] = {
    "codex": _codex_gone,
}


def _gone(harness: str, session: str, answer: dict[str, Any]) -> bool:
    """Whether the agent's answer to session/resume or session/load says the conversation is gone."""
    error = answer.get("error")
    if not isinstance(error, dict):
        return False
    if error.get("code") == SESSION_GONE:
        return True
    predicate = _GONE_BY.get(harness)
    return predicate(error, session) if predicate is not None else False


def resume(project: Path, bead: str, worktree: Path, session: str, harness: str, text: str = "",
           on_change: Callable[[str], None] | None = None,
           on_alive: Callable[[str], None] | None = None) -> tuple[str, str] | Refusal:
    """Continue a task's session in a new process: (session, "resume" or "load"), or why not. The
    refusal's `gone` says the conversation cannot be continued — the harness offers no way, or the
    agent answered it has no such session — so the caller starts fresh; any other refusal keeps it.
    `text`, when given, is prompted once the session is back."""
    agent = _open(project, bead, harness, Path(worktree), on_change, on_alive)
    if isinstance(agent, Refusal):
        return agent
    how = "resume" if (agent.caps.get("sessionCapabilities") or {}).get("resume") is not None else (
        "load" if agent.caps.get("loadSession") else "")
    if not how:
        agent.end(cancel=False)
        _forget(agent)
        return Refusal(f"{harness} cannot continue a conversation: Resume starts a fresh agent", gone=True)
    params = {"sessionId": session, "cwd": str(worktree), "mcpServers": []}
    answer = agent.request(f"session/{how}", params, SETUP_WAIT, replay=how == "load")
    if "error" in answer or answer.get("exited"):
        return _failed(agent, answer, gone=_gone(harness, session, answer))
    agent.session = session
    refused = _permissive(agent, answer.get("result"))
    if refused:
        return _failed(agent, refused)
    agent._set({"status": "idle"})
    if text:
        agent.texts.put(text)
    return session, how


def reattach(project: Path, bead: str, worktree: Path, session: str, harness: str,
             on_change: Callable[[str], None] | None = None,
             on_alive: Callable[[str], None] | None = None) -> str | Refusal:
    """Continue a session a server that handed over held (`live`), as `resume` does with no text: "resume"
    or "load", or why not. A session that cannot be continued leaves its task with no agent, so it shows
    Stopped, as it would have after the restart, and Resume continues it as before."""
    got = resume(project, bead, worktree, session, harness, "", on_change, on_alive)
    if not isinstance(got, Refusal):
        return got[1]
    with _TABLE:
        agent = _TASKS.get((project_key(project), bead))
    if agent and agent.ended.is_set():
        _forget(agent)
        agent._call(on_change)
    return got


def send(session: str, text: str) -> Refusal | None:
    """Prompt a held session; during a turn the text goes next."""
    agent = holding(session)
    if agent is None:
        return Refusal(f"no agent of this server holds {session}")
    agent.texts.put(text)
    return None


def answer(session: str, request: Any, option_id: str) -> Refusal | None:
    """Answer an open permission request with one of the options it offered, never allow_always."""
    agent = holding(session)
    held = agent.requests.get(request) if agent else None
    if agent is None or held is None:
        return Refusal("the permission request is no longer open")
    option = next((o for o in held["options"] if o.get("optionId") == option_id), None)
    if option is None:
        return Refusal(f"{option_id!r} is not an option of that request")
    if option.get("kind") == "allow_always":
        return Refusal("av never answers allow_always: answer it in the agent's terminal")
    if not agent.answer(request, {"outcome": "selected", "optionId": option_id}):
        return Refusal("the permission request is no longer open")
    return None


def release(session: str) -> int | Refusal:
    """End a held session's process as `stop` does: the pid that ended."""
    agent = holding(session)
    if agent is None:
        return Refusal(f"no agent of this server holds {session}")
    pid = agent.end()
    _forget(agent)
    agent._call(agent.on_change)
    return pid


def stop(session: str) -> Refusal | None:
    """Cancel the session's turn and end its process; the task then has no agent."""
    ended = release(session)
    return ended if isinstance(ended, Refusal) else None


def end_all(grace: float = TERM_WAIT) -> None:
    """End every agent this process holds, as the server leaves: stdin closed, SIGTERM after `grace`."""
    with _TABLE:
        agents = list(_TASKS.values())
        _TASKS.clear()
    for agent in agents:
        agent.stopping = True
        agent.close()
    until = time.monotonic() + grace
    for agent in agents:
        if not agent.ended.wait(max(0.0, until - time.monotonic())):
            agent.process.terminate()
            if not agent.ended.wait(TERM_WAIT):
                agent.process.kill()


def live() -> list[dict[str, str]]:
    """The agents this process holds that run and have a session: what a server that hands over records,
    for the next one to `reattach`."""
    with _TABLE:
        agents = list(_TASKS.values())
    return [{"project": a.project, "bead": a.bead, "harness": a.harness, "session": a.session, "worktree": a.worktree}
            for a in agents if a.session and not a.ended.is_set()]


def holds(session: str) -> bool:
    return holding(session) is not None


def status(session: str) -> dict[str, Any] | None:
    agent = holding(session)
    return dict(agent.state) if agent else None


def in_flight() -> int:
    """Turns running or waiting to run, on every agent this process holds."""
    with _TABLE:
        agents = list(_TASKS.values())
    return sum(1 for a in agents if not a.ended.is_set() and (a.turn or not a.texts.empty()))


def held(project: Path | str) -> dict[str, dict[str, Any]]:
    """{bead: status} of the agents this process holds for a project: a live one, or one that failed."""
    key = project_key(project)
    with _TABLE:
        agents = [a for (p, _), a in _TASKS.items() if p == key]
    return {a.bead: dict(a.state) for a in agents if not a.ended.is_set() or a.state["status"] == "failed"}


def activity(project: Path | str, bead: str) -> list[dict[str, Any]]:
    """A copy of the agent's recent activity entries, oldest first; [] when this process holds no agent
    for the task. Entries are kept in memory only: a server restart loses them.

    An entry is `{id, at, kind, text}`. `kind` is one of you (a prompt sent), agent (its message, the
    chunks joined), tool (the call's title), plan (the step in progress), permission (the asked call's
    title, and in an entry of its own allowed, denied or withdrawn) and turn (the stop reason, `ended`
    when it has none, or `failed: <cause>`). A tool entry also holds `tool`: `{id, kind, status}`, the call's id and the
    agent's own words for its kind and status, neither checked. An update changes an entry in place:
    `id` and `at` stay as first given, so a reader replaces the entry of that `id`. `text` is the
    first `client.ENTRY_CAP` characters."""
    with _TABLE:
        agent = _TASKS.get((project_key(project), bead))
    if agent is None:
        return []
    entries = []
    with agent._lock:
        for each in agent.log:
            entry = dict(each)
            if isinstance(entry.get("tool"), dict):
                entry["tool"] = dict(entry["tool"])
            entries.append(entry)
    return entries


def listen(listener: Callable[[str, str, dict[str, Any]], None] | None) -> None:
    """Set the one listener told of every agent's activity entries: `listener(project, bead, entry)`,
    after each new or updated entry, outside the agent's lock. None stops it."""
    _listen(listener)


def last_message(project: Path | str, bead: str) -> str:
    """The message the agent's last finished turn ended on: the chunks it sent after the turn's last tool
    call, plan update or permission request, joined, its last 2000 characters. "" when the turn ended on
    something else, when no turn has ended, or this process holds no agent for the task."""
    with _TABLE:
        agent = _TASKS.get((project_key(project), bead))
    return agent.message if agent is not None else ""


def statuses(project: Path | str) -> dict[str, dict[str, Any]]:
    """{bead: status} for a project's tasks: this process's own in the server, else the server's, asked
    over its API. No answer means no agent."""
    return held(project) if _HOST else _from_server(project)


def _from_server(project: Path | str) -> dict[str, dict[str, Any]]:
    # No token means no server ever ran with this state: nothing to ask.
    if not (core.state_dir() / "token").exists():
        return {}
    query = urllib.parse.urlencode({"project": str(project)})
    request = urllib.request.Request(
        f"http://{core.HOST}:{core.api_port()}/api/tasks?{query}", headers={"Authorization": f"Bearer {core.token()}"}
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as answer:
            said = json.loads(answer.read())
    except (OSError, ValueError):
        return {}
    if not isinstance(said, dict):
        return {}
    return {bead: s for bead, s in said.items() if isinstance(s, dict) and s.get("status") in STATUSES}
