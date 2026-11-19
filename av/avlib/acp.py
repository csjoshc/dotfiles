"""The av server's one ACP client: each task's agent is a process the server starts in the task's worktree
and owns, spoken to over its stdio in the Agent Client Protocol (v1: JSON-RPC 2.0, one message a line).

`start` opens one session (`session/new` in the worktree) and prompts the brief; `send` prompts again,
one prompt at a time, a text sent during a turn going next; `stop` cancels a turn and ends the process;
`resume` continues a session in a new process with `session/resume`, else `session/load`, else says
the harness cannot. The client offers the agent nothing (no `fs/*`, no `terminal/*`): it uses its own
tools. It never calls `authenticate`: an agent that wants a login fails the start and says how.

A task's status is read from its session, never stored: `starting` until `session/new` answers,
`working` while a prompt runs (with the tool call or plan step in progress), `waiting` while a
permission request is open, `idle` after a turn ends, `failed` with the agent's own words. A process
that exits between turns leaves the task with no agent. A permission request is drawn as the board's
card (`card`) and answered once only (`answer`); one the board cannot show whole is denied at once,
and a turn's end or a Stop withdraws one left open. `statuses` answers from this process in the
server (`host`), and from the server's API in any other process, such as a board's watcher.

One table, `HARNESSES`, has a row per harness with an ACP server: how it starts, what it needs, and
the trust it asks first (only Codex's, read from its config and never written: codex-acp trusts each
session's folder in memory). Codex and Claude Code run through the adapters av/runtime.py installs. A
`g-` row starts its harness inside the user's launcher of that name (a work pack's gateway account).
Each session opens in its harness's most permissive mode where the agent offers one, as the user runs
agents in their TUIs, relying on the repo's guards and hooks.
A row is offered only once the live smoke (tests/av/live) has shown the user's merge gate refusing a
merge in its ACP sessions, as in its TUI (`gate`): the board must not be a way around the gate.
Every process starts through `_spawn`, which tests replace with a fake agent (tests/av/fake_acp.py).
"""

from __future__ import annotations

import difflib
import itertools
import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
import tomllib
import unicodedata
import urllib.parse
import urllib.request
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import runtime

from avlib import core

DEFAULT = "codex"
PROTOCOL = 1
LINE_CAP = 16 * 1024 * 1024  # bytes of one message from an agent; a longer line ends it as failed
CAUSE_CAP = 300  # characters of a failure's cause
CARD_CAP = 8000  # characters of a permission request's detail the board shows; a longer one is denied unshown
SETUP_WAIT = 120.0  # seconds initialize, session/new, session/load or session/resume are given
CANCEL_WAIT = 5.0  # seconds a cancelled turn has to answer, then the process to end on its stdin closing
TERM_WAIT = 2.0  # seconds after SIGTERM before SIGKILL
NODE_MAJOR = 22  # the oldest node the adapters run on
NODE_CACHE = 60.0  # seconds a node or a launcher found is kept: the board asks on every refresh
AUTH_REQUIRED = -32000
FINISHED = ("end_turn", "max_tokens", "max_turn_requests")
STATUSES = ("starting", "working", "waiting", "idle", "failed")
SIGN_IN = "Sign in to {} in a terminal, then try again."
REFUSED = "the agent refused to continue"
UNPROVEN = "the merge gate is not yet shown to hold in {} sessions over ACP: run tests/live.sh tests/av/live"
# The markers of an agent session the server may itself have been started from, past core.SESSION_ENV.
SESSION_MARKERS = ("CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED")
# Where an installed CLI is when the server's PATH (launchd's) does not have it.
PLACES = (Path("/opt/homebrew/bin"), Path("/usr/local/bin"))


@dataclass(frozen=True)
class Refusal:
    said: str  # why nothing was done


# --- the harness table ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Harness:
    """A harness with an ACP server, as the board offers it. A native one runs `binary args`; an adapter row
    runs the av runtime's `adapter` under node, with `binary_env` naming the installed `binary` for it to
    drive. `binary` is the harness (harness.NAMES) whatever the row's name."""

    name: str
    binary: str
    args: tuple[str, ...] = ()
    adapter: str = ""
    binary_env: str = ""
    # A shell function of the user's that starts `binary` with its own account and config dir, such as a
    # work pack's g-claude (PARITY.md, Rex). The ACP server starts inside it, so a board-started session
    # has that login and that config dir's hooks; the row cannot start where the user's zsh lacks it.
    launcher: str = ""
    # The session mode (ACP `session/set_mode`) a session is put in once it opens, when the agent offers
    # it: the harness's bypass of its own permission prompts. "" leaves the agent's own mode.
    mode: str = ""
    # The models the harness's TUI last used, newest first, read at each session's start from the user's
    # own setup: the session is put on the newest the agent offers (ACP config option `model`), where its
    # ACP server would pick another. None, or none offered, leaves the agent's own pick.
    models: Callable[[], list[str]] | None = None
    # The words of the terminal command that continue a session in the harness's own TUI, in the session's
    # worktree, the word `{session}` standing for its id. None where no command is shown to open the same
    # conversation: Copy attach command is then disabled and says so.
    resume: tuple[str, ...] | None = None
    trusts: bool = False  # whether the board asks before a start (Codex's folder trust)
    # Whether tests/live.sh tests/av/live has shown the user's merge gate refusing a merge inside an ACP
    # session of this harness, as in its TUI. Until it has, the board does not offer it: it must not be a
    # way around the gate.
    gate: bool = False

    def available(self) -> str:
        """"" when the board may start this harness here, else why not."""
        return self.missing() or ("" if self.gate else UNPROVEN.format(self.name))

    def missing(self) -> str:
        """"" when this harness can start here, else what is missing."""
        if not _find(self.binary):
            return f"{self.binary} is not installed"
        if self.adapter and not _adapter(self.adapter).exists():
            return f"the {self.adapter} adapter is not installed: run dt up av-runtime"
        if self.adapter and _node()[1]:
            return _node()[1]
        if self.launcher and not _find("zsh"):
            return "zsh is not installed"
        if self.launcher and not _defines(self.launcher):
            return f"{self.launcher} is not defined in your zsh"
        return ""

    def launch(self) -> tuple[list[str], dict[str, str]]:
        """The argv and environment of its ACP server. Raises OSError saying what is missing."""
        missing = self.missing()
        if missing:
            raise OSError(missing)
        binary, env = str(_find(self.binary)), _env()
        argv = [binary, *self.args]
        if self.adapter:
            node = str(_node()[0])
            argv = [node, str(_adapter(self.adapter))]
            env[self.binary_env] = binary
            env["PATH"] = os.pathsep.join([str(Path(node).parent), env.get("PATH", "")])
        if self.launcher:
            # The launcher runs `binary` by name, its own flags after it, and inside it that name is this
            # function: the ACP server starts with the environment the launcher made, its flags dropped
            # (g-opencode's --standalone and --auto are its TUI's; `opencode acp` runs a private server
            # anyway). Nothing of av's own environment is passed on; the launcher keeps only what it keeps.
            named = f"{self.binary_env}=$av[1] " if self.adapter else ""
            script = f'av=("$@"); {self.binary}() {{ {named}exec "${{(@)av[2,-1]}}" }}; {self.launcher}'
            return [str(_find("zsh")), "-ic", script, "zsh", binary, *argv], env
        return argv, env

    def trust_offer(self, worktree: Path) -> dict[str, str] | None:
        """The folder the board asks to trust before a start in `worktree`, or None when none needs it."""
        return _codex_offer(Path(worktree)) if self.trusts else None


def _opencode_models() -> list[str]:
    """The models the opencode TUI last used, newest first, as `provider/model`, from the state file it
    keeps them in; [] when unread. g-opencode's TUI keeps them there too: its launcher drops
    XDG_STATE_HOME, so the file is always under ~/.local/state."""
    try:
        recent = json.loads((Path.home() / ".local" / "state" / "opencode" / "model.json").read_text()).get("recent")
    except (OSError, ValueError, AttributeError):
        return []
    return [f"{m['providerID']}/{m['modelID']}" for m in recent if isinstance(m, dict)
            and isinstance(m.get("providerID"), str) and isinstance(m.get("modelID"), str)] if isinstance(recent, list) else []


HARNESSES = {
    row.name: row
    for row in (
        # Resume: the ACP session id is Codex's thread id (codex-acp 2.6.0) and a Claude Code session id
        # (claude-agent-acp 0.106.0), so their TUIs take it; g-claude's must start in its launcher, whose
        # config dir holds the session. opencode, omp and devin take an id, but whether their ACP ids are
        # those ids is not shown yet, so they have none.
        # Modes, from each agent's session/new answer: codex-acp's full access is approval "never" with
        # no sandbox; opencode's ACP server offers no bypass mode (--auto is its TUI's).
        # Gate shown in these modes (tests/live.sh logs): codex and devin (live-20261118-202614), g-claude
        # (live-20261118-213025), g-opencode and g-omp (live-20261118-214442; omp offers only "default").
        Harness("codex", "codex", adapter="codex-acp", binary_env="CODEX_PATH", trusts=True, mode="agent-full-access", gate=True,
                resume=("codex", "resume", "{session}")),
        # `--process-model in-process` keeps the agent in the process av owns, so Stop ends it; the
        # default daemon would outlive it. Never `--cloud`: a cloud box cannot see the worktree.
        Harness("devin", "devin", ("acp", "--process-model", "in-process"), mode="bypass", gate=True),
        Harness("g-claude", "claude", adapter="claude-agent-acp", binary_env="CLAUDE_CODE_EXECUTABLE", launcher="g-claude",
                mode="bypassPermissions", gate=True, resume=("zsh", "-ic", 'g-claude --resume "$1"', "zsh", "{session}")),
        # opencode's ACP server picks its first configured model (a spent key here), not the one the
        # g-opencode TUI uses, so a session takes the model that TUI last used from opencode's own state
        # (_opencode_models). No model id is named here: it is the user's setup, not the repo's.
        Harness("g-opencode", "opencode", ("acp",), launcher="g-opencode", models=_opencode_models, gate=True),
        Harness("g-omp", "omp", ("acp",), launcher="g-omp", gate=True),
    )
}


def _find(name: str) -> str | None:
    """An installed CLI: on PATH, else where Homebrew or ~/.local/bin keeps it."""
    found = shutil.which(name)
    if found:
        return found
    for place in (*PLACES, Path.home() / ".local" / "bin"):
        if (place / name).is_file() and os.access(place / name, os.X_OK):
            return str(place / name)
    return None


def _adapter(name: str) -> Path:
    return runtime.home() / "node_modules" / ".bin" / name


def _ask(argv: list[str]) -> str | None:
    """What a short query prints, or None when it cannot run or refuses. What tests replace."""
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


_DEFINED: dict[str, tuple[float, bool]] = {}


def _defines(launcher: str) -> bool:
    """Whether the user's interactive zsh defines the function `launcher`."""
    if launcher in _DEFINED and time.monotonic() - _DEFINED[launcher][0] < NODE_CACHE:
        return _DEFINED[launcher][1]
    said = _ask([str(_find("zsh")), "-ic", f"whence -w {launcher}"]) or ""
    _DEFINED[launcher] = (time.monotonic(), said.splitlines()[-1:] == [f"{launcher}: function"])
    return _DEFINED[launcher][1]


def _major(node: str) -> int:
    said = _ask([node, "--version"]) or ""
    try:
        return int(said.removeprefix("v").split(".")[0])
    except ValueError:
        return 0


_NODE: tuple[float, tuple[str | None, str]] | None = None


def _node() -> tuple[str | None, str]:
    """(the node the adapters run on, ""), or (None, why there is none): node on PATH when it is 22 or
    later, else the one mise names."""
    global _NODE
    if _NODE and time.monotonic() - _NODE[0] < NODE_CACHE:
        return _NODE[1]
    found: list[tuple[str, int]] = []
    mise = _find("mise")
    for node in (shutil.which("node"), _ask([mise, "which", "node"]) if mise else None):
        if node:
            found.append((node, _major(node)))
            if found[-1][1] >= NODE_MAJOR:
                break
    best = next((node for node, major in found if major >= NODE_MAJOR), None)
    why = "" if best else f"the adapters need node {NODE_MAJOR} or later" + (
        f"; found node {max(major for _, major in found)}" if found else "; node is not installed")
    _NODE = (time.monotonic(), (best, why))
    return _NODE[1]


def _env() -> dict[str, str]:
    """The server's environment, without the markers of an agent session it may have been started from."""
    return {name: value for name, value in core.scrub_session_env(dict(os.environ)).items() if name not in SESSION_MARKERS}


def _codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def _gitdir(dotgit: Path) -> Path | None:
    """The directory a linked worktree's `.git` file points at."""
    try:
        said = dotgit.read_text().strip()
    except (OSError, UnicodeDecodeError):
        return None
    if not said.startswith("gitdir:"):
        return None
    return (dotgit.parent / said.removeprefix("gitdir:").strip()).resolve()


def trust_root(path: Path) -> Path:
    """The folder Codex keys a repository's trust by: the parent of `git rev-parse --git-common-dir`, so a
    linked worktree's main checkout (codex's resolve_root_git_project_for_trust). Read from the files git
    keeps, so no process starts; `path` itself when it is in no repository."""
    here = path.resolve()
    for top in (here, *here.parents):
        dotgit = top / ".git"
        if dotgit.is_dir():
            return top
        if dotgit.is_file():
            gitdir = _gitdir(dotgit)
            if gitdir is None:
                return top
            common = gitdir / "commondir"
            shared = gitdir / common.read_text().strip() if common.is_file() else gitdir
            return shared.resolve().parent
    return here


def _codex_offer(worktree: Path) -> dict[str, str] | None:
    """{folder} when Codex's config.toml trusts neither the worktree (as given or resolved) nor its trust
    root. The config is read, never written."""
    root = trust_root(worktree)
    try:
        projects = tomllib.loads((_codex_home() / "config.toml").read_text()).get("projects")
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        projects = None
    projects = projects if isinstance(projects, dict) else {}
    for path in (str(worktree), str(worktree.resolve()), str(root)):
        entry = projects.get(path)
        if isinstance(entry, dict) and entry.get("trust_level") == "trusted":
            return None
    return {"folder": str(root)}


def offers(project: Path) -> dict[str, dict[str, str]]:
    """{harness: its trust offer} for each harness that can start here and asks one for `project`."""
    found = {}
    for row in HARNESSES.values():
        offer = row.trust_offer(project) if row.trusts else None
        if offer and not row.available():
            found[row.name] = offer
    return found


# --- permission requests -------------------------------------------------------------------------

# Characters that draw as nothing or as something else, past the control and format ones: Hangul
# fillers, the combining grapheme joiner, the braille blank (Plannotator's list, inbox-launch.md).
_INVISIBLE = frozenset("\u034f\u115f\u1160\u3164\uffa0\u2800")


def invisible(ch: str) -> bool:
    """Whether a character is a control or invisible one, which the board draws by its code point."""
    if ch in _INVISIBLE or 0xFE00 <= ord(ch) <= 0xFE0F or 0xE0100 <= ord(ch) <= 0xE01EF:  # variation selectors
        return True
    category = unicodedata.category(ch)
    return category in ("Cc", "Cf", "Co", "Cs", "Cn", "Zl", "Zp") or (category == "Zs" and ch != " ")


def _named(text: str, keep: str = "\n\t") -> str:
    """`text` with every control or invisible character but those of `keep` written as ⟨U+XXXX⟩."""
    return "".join(f"⟨U+{ord(ch):04X}⟩" if ch not in keep and invisible(ch) else ch for ch in text)


def _content(item: Any) -> str | None:
    """What the card draws of one item of a tool call's content: a text block as it is, a diff as a
    unified diff; None for any other (an image, a resource, a terminal), which it cannot draw."""
    if not isinstance(item, dict):
        return None
    inner = item.get("content")
    if item.get("type") == "content" and isinstance(inner, dict) and inner.get("type") == "text" and isinstance(inner.get("text"), str):
        return str(inner["text"])
    old, new, path = item.get("oldText"), item.get("newText"), item.get("path")
    if item.get("type") == "diff" and isinstance(path, str) and isinstance(new, str) and (old is None or isinstance(old, str)):
        lines = difflib.unified_diff((old or "").splitlines(), new.splitlines(), "/dev/null" if old is None else path, path, lineterm="")
        return "\n".join(lines) or f"--- {path}\n+++ {path}"
    return None


def _option(options: list[dict[str, Any]], *kinds: str) -> str:
    """The id of the first option of the first of `kinds` the agent offers, else ""."""
    for kind in kinds:
        for option in options:
            if option.get("kind") == kind and isinstance(option.get("optionId"), str):
                return str(option["optionId"])
    return ""


def card(request: Any, tool: dict[str, Any], options: list[dict[str, Any]]) -> dict[str, Any] | str:
    """The card the board shows for a permission request, or why it cannot show it whole (it is then
    denied, never shown cut or reshaped). `tool` is the tool call as the request and the turn's updates
    left it. The card is {id, kind, title, shown, allow, deny}: `shown` is the exact text drawn, the
    command, the rest of the tool's input as JSON, its content and its locations, in a fence longer
    than any run of backticks in it, every control or invisible character named by its code point.
    It answers once only: Allow is allow_once, Deny reject_once, else reject_always; "" when not offered.
    allow_always is never offered: it would change the agent's rules for requests the board never shows."""
    title = str(tool["title"]) if isinstance(tool.get("title"), str) else ""
    blocks: list[str] = []
    raw = tool.get("rawInput")
    if isinstance(raw, dict) and isinstance(raw.get("command"), str):
        blocks.append(raw["command"])
        raw = {k: v for k, v in raw.items() if k != "command"} or None
    if raw is not None:
        blocks.append(json.dumps(raw, indent=2, ensure_ascii=False))
    content, locations = tool.get("content"), tool.get("locations")
    for item in content if isinstance(content, list) else []:
        drawn = _content(item)
        if drawn is None:
            kind = item.get("type") if isinstance(item, dict) else None
            return f"its content holds {kind if isinstance(kind, str) else 'something'} the board cannot draw as text"
        blocks.append(drawn)
    if not blocks and title:
        blocks.append(title)
    paths = []
    for location in locations if isinstance(locations, list) else []:
        path = location.get("path") if isinstance(location, dict) else None
        if not isinstance(path, str) or any(ch in "\n\r" or invisible(ch) for ch in path):
            return "a location holds a line break or an invisible character, or names no path"
        line = location.get("line")
        paths.append(f"{path}:{line}" if type(line) is int else path)
    if paths:
        blocks.append("\n".join(paths))
    detail = "\n\n".join(blocks)
    if max(len(detail), len(title)) > CARD_CAP:
        return f"its detail is {max(len(detail), len(title))} characters, over {CARD_CAP}"
    fence = "`" * max(3, 1 + max((len(run) for run in re.findall("`+", detail)), default=0))
    return {
        "id": request,
        "kind": str(tool["kind"]) if isinstance(tool.get("kind"), str) else "",
        "title": _named(title, keep=""),
        "shown": f"{fence}\n{_named(detail)}\n{fence}",
        "allow": _option(options, "allow_once"),
        "deny": _option(options, "reject_once", "reject_always"),
    }


# --- one agent -----------------------------------------------------------------------------------


def _one_line(text: str) -> str:
    return " ".join(text.split())[:CAUSE_CAP]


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


class Agent:
    """One agent process and its one session. Its reader thread takes every message the agent sends; its
    turn thread runs the prompts, one at a time."""

    def __init__(self, project: str, bead: str, harness: str, worktree: str, process: Any,
                 on_change: Callable[[str], None] | None, on_alive: Callable[[str], None] | None) -> None:
        self.project, self.bead, self.harness, self.worktree, self.process = project, bead, harness, worktree, process
        self.on_change, self.on_alive = on_change, on_alive
        self.session = ""
        self.caps: dict[str, Any] = {}
        self.state: dict[str, Any] = {"status": "starting"}
        self.detail = ""
        self.model = ""  # the model the session runs on, when the agent offers a choice and its row reads one
        self.note = ""  # what a failure's cause starts with: the row's model was not found
        self.requests: dict[Any, dict[str, Any]] = {}  # open permission requests by id: {card, options}
        self.calls: dict[str, dict[str, Any]] = {}  # the turn's tool calls by id, as its updates left them
        self.texts: queue.Queue[str | None] = queue.Queue()
        self.turn = False
        self.between = threading.Event()  # set while no turn runs
        self.between.set()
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
        cannot show it whole (`card`); any other method is not offered."""
        params = message.get("params") or {}
        if message["method"] != "session/request_permission" or not isinstance(params, dict):
            return self._put({"id": message["id"], "error": {"code": -32601, "message": f"Method not found: {message['method']}"}})
        options = [o for o in params.get("options") or [] if isinstance(o, dict)]
        update: dict[str, Any] = params["toolCall"] if isinstance(params.get("toolCall"), dict) else {}
        with self._lock:
            call = update.get("toolCallId")
            earlier = self.calls.get(call, {}) if isinstance(call, str) else {}
            shown = card(message["id"], {**earlier, **{k: v for k, v in update.items() if v is not None}}, options)
            if isinstance(shown, dict) and self.turn:
                self.requests[message["id"]] = {"card": shown, "options": options}
            elif isinstance(shown, dict):
                shown = "it came with no turn running"
        if isinstance(shown, str):
            print(f"av: {self.bead}: a permission request was denied unshown: {shown}", flush=True)
            deny = _option(options, "reject_once", "reject_always")
            outcome = {"outcome": "selected", "optionId": deny} if deny else {"outcome": "cancelled"}
            return self._put({"id": message["id"], "result": {"outcome": outcome}})
        self._asking()

    def _updated(self, params: dict[str, Any]) -> None:
        self._call(self.on_alive)
        update: dict[str, Any] = params["update"] if isinstance(params.get("update"), dict) else {}
        with self._lock:
            if self.replaying is not None:
                return  # the history session/load replays is not what the agent does now
            kind = update.get("sessionUpdate")
            if kind in ("tool_call", "tool_call_update") and isinstance(update.get("toolCallId"), str):
                # A permission request names a tool call these reported; it is shown as they left it.
                fields = {k: v for k, v in update.items() if v is not None and k != "sessionUpdate"}
                self.calls[update["toolCallId"]] = {**self.calls.get(update["toolCallId"], {}), **fields}
            if kind in ("tool_call", "tool_call_update") and isinstance(update.get("title"), str):
                self.detail = update["title"]
            elif kind == "plan":
                steps = [e.get("content") for e in update.get("entries") or [] if isinstance(e, dict) and e.get("status") == "in_progress"]
                self.detail = str(steps[0]) if steps else self.detail
            else:
                return
            if self.state["status"] != "working":
                return
        self._set({"status": "working", **({"detail": self.detail} if self.detail else {})})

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
        self._set({"status": "failed", "cause": _one_line(f"{self.note}: {cause}" if self.note else cause)})

    def _call(self, callback: Callable[[str], None] | None) -> None:
        if callback:
            try:
                callback(self.bead)
            except Exception as e:  # the agent's messages are read whatever a listener does
                print(f"av: a callback for {self.bead} failed: {e!r}", flush=True)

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
                self.turn, self.detail = True, ""
                self.between.clear()
            self._set({"status": "working"})
            prompt = {"sessionId": self.session, "prompt": [{"type": "text", "text": text}]}
            answer = self.request("session/prompt", prompt, None)
            with self._lock:  # a request left open is withdrawn with its turn
                self.turn = False
                self.requests.clear()
                self.calls.clear()
            if not answer.get("exited") and not self.stopping:
                self._ended_turn(answer)
            self.between.set()

    def _ended_turn(self, answer: dict[str, Any]) -> None:
        reason = (answer.get("result") or {}).get("stopReason")
        if "error" in answer:
            self._fail(self.failure(answer))
        elif reason == "refusal":
            self._fail(REFUSED)
        else:  # end_turn, max_tokens, max_turn_requests, or a cancel av did not ask for
            self._set({"status": "idle"})

    def answer(self, request: Any, outcome: dict[str, Any]) -> bool:
        with self._lock:
            held = self.requests.pop(request, None)
        if held is None:
            return False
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
                "status": "working", **({"detail": self.detail} if self.detail else {})}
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
_HOST = False


def host() -> None:
    """Say this process is the av server: statuses are its own, not asked of the API."""
    global _HOST
    _HOST = True


def _key(project: Path | str) -> str:
    return os.path.realpath(project)


def _forget(agent: Agent) -> None:
    with _TABLE:
        if _TASKS.get((agent.project, agent.bead)) is agent:
            del _TASKS[(agent.project, agent.bead)]


def _holding(session: str) -> Agent | None:
    with _TABLE:
        agents = list(_TASKS.values())
    return next((a for a in agents if a.session == session and session and not a.ended.is_set()), None)


def _open(project: Path, bead: str, harness: str, worktree: Path, on_change: Callable[[str], None] | None,
          on_alive: Callable[[str], None] | None) -> Agent | Refusal:
    """A new agent process for a task, initialized, or why there is none."""
    row = HARNESSES.get(harness)
    if row is None:
        return Refusal(f"{harness!r} is no harness av starts over ACP")
    key = (_key(project), bead)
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


def _failed(agent: Agent, answer: dict[str, Any]) -> Refusal:
    """A start that did not get a session: the task is failed with why, and the process ended."""
    if not answer.get("exited"):
        agent._fail(agent.failure(answer))
    agent.end(cancel=False)
    return Refusal(agent.state.get("cause") or "the agent did not start")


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


def resume(project: Path, bead: str, worktree: Path, session: str, harness: str, text: str = "",
           on_change: Callable[[str], None] | None = None,
           on_alive: Callable[[str], None] | None = None) -> tuple[str, str] | Refusal:
    """Continue a task's session in a new process: (session, "resume" or "load"), or why not. With
    neither advertised nothing is left running, and the caller starts fresh. `text`, when given, is
    prompted once the session is back."""
    agent = _open(project, bead, harness, Path(worktree), on_change, on_alive)
    if isinstance(agent, Refusal):
        return agent
    how = "resume" if (agent.caps.get("sessionCapabilities") or {}).get("resume") is not None else (
        "load" if agent.caps.get("loadSession") else "")
    if not how:
        agent.end(cancel=False)
        _forget(agent)
        return Refusal(f"{harness} cannot continue a conversation: Resume starts a fresh agent")
    params = {"sessionId": session, "cwd": str(worktree), "mcpServers": []}
    answer = agent.request(f"session/{how}", params, SETUP_WAIT, replay=how == "load")
    if "error" in answer or answer.get("exited"):
        return _failed(agent, answer)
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
        agent = _TASKS.get((_key(project), bead))
    if agent and agent.ended.is_set():
        _forget(agent)
        agent._call(on_change)
    return got


def send(session: str, text: str) -> Refusal | None:
    """Prompt a held session; during a turn the text goes next."""
    agent = _holding(session)
    if agent is None:
        return Refusal(f"no agent of this server holds {session}")
    agent.texts.put(text)
    return None


def answer(session: str, request: Any, option_id: str) -> Refusal | None:
    """Answer an open permission request with one of the options it offered, never allow_always."""
    agent = _holding(session)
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
    agent = _holding(session)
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
    return _holding(session) is not None


def status(session: str) -> dict[str, Any] | None:
    agent = _holding(session)
    return dict(agent.state) if agent else None


def in_flight() -> int:
    """Turns running or waiting to run, on every agent this process holds."""
    with _TABLE:
        agents = list(_TASKS.values())
    return sum(1 for a in agents if not a.ended.is_set() and (a.turn or not a.texts.empty()))


def held(project: Path | str) -> dict[str, dict[str, Any]]:
    """{bead: status} of the agents this process holds for a project: a live one, or one that failed."""
    key = _key(project)
    with _TABLE:
        agents = [a for (p, _), a in _TASKS.items() if p == key]
    return {a.bead: dict(a.state) for a in agents if not a.ended.is_set() or a.state["status"] == "failed"}


def statuses(project: Path | str) -> dict[str, dict[str, Any]]:
    """{bead: status} for a project's tasks: this process's own in the server, else the server's, asked
    over its API. No answer means no agent."""
    return held(project) if _HOST else _asked(project)


def _asked(project: Path | str) -> dict[str, dict[str, Any]]:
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
