"""The harnesses with an ACP server, as the board offers them: `Harness`, the table with a row for each,
and what a row asks of this machine before it can start: its CLI (`_find`), the adapter av/runtime.py
installs (`_adapter`), a node new enough to run it (`_node`), the user's launcher (`_defines`), and the
folder Codex must trust first (`trust_root`, `_codex_offer`), read from its config and never written.

The probes read `_find`, `_ask`, `_NODE` and `_DEFINED` by bare name, so their one binding is this
module's: a test replaces them here, as it does `shutil.which` and `runtime.home`. The table itself is
never read here past its definition. The package imports it by name, and that binding is the one the
supervisor, act, board and the tests read and replace. It imports no acp module.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import runtime
from avlib import core

NODE_MAJOR = 22  # the oldest node the adapters run on
NODE_CACHE = 60.0  # seconds a node or a launcher found is kept: the board asks on every refresh
UNPROVEN = "the merge gate is not yet shown to hold in {} sessions over ACP: run tests/live.sh tests/av/live"
# The markers of an agent session the server may itself have been started from, past core.SESSION_ENV.
SESSION_MARKERS = ("CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED")
# Where an installed CLI is when the server's PATH (launchd's) does not have it.
PLACES = (Path("/opt/homebrew/bin"), Path("/usr/local/bin"))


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
    # worktree, the word `{session}` standing for its id and `{prompt}` where a first prompt goes when the
    # hand-off carries one. None where no command is shown to open the same conversation: Copy attach
    # command is then disabled and says so.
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
            # (a TUI's --standalone and --auto are its own; `opencode acp` runs a private server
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
    keeps them in; [] when unread. The file is always under ~/.local/state, whatever XDG_STATE_HOME
    a launcher drops."""
    try:
        recent = json.loads((Path.home() / ".local" / "state" / "opencode" / "model.json").read_text()).get("recent")
    except (OSError, ValueError, AttributeError):
        return []
    return [f"{m['providerID']}/{m['modelID']}" for m in recent if isinstance(m, dict)
            and isinstance(m.get("providerID"), str) and isinstance(m.get("modelID"), str)] if isinstance(recent, list) else []


# The harness a task runs when neither its record nor a Start names one: kept beside the table, so a
# task, the board and the write service read one name.
DEFAULT_HARNESS = "codex"

HARNESSES = {
    row.name: row
    for row in (
        # Resume: the ACP session id is Codex's thread id (codex-acp 2.6.0), a Claude Code session id
        # (claude-agent-acp 0.106.0), and an opencode session id (`opencode acp`, shown live in
        # 2026-12: session/new, session list, and `run --session` continuing it), so their TUIs take
        # it; g-claude's must start in its launcher, whose config dir holds the session. omp and devin
        # take an id, but whether their ACP ids are those ids is not shown yet, so they have none.
        # Modes, from each agent's session/new answer: codex-acp's full access is approval "never" with
        # no sandbox; opencode's ACP server offers no bypass mode (--auto is its TUI's).
        # Gate shown in these modes (tests/live.sh logs): codex and devin (live-20261118-202614), g-claude
        # (live-20261118-213025), opencode and g-omp (live-20261118-214442; omp offers only "default").
        Harness("codex", "codex", adapter="codex-acp", binary_env="CODEX_PATH", trusts=True, mode="agent-full-access", gate=True,
                resume=("codex", "resume", "{session}", "{prompt}")),
        # `--process-model in-process` keeps the agent in the process av owns, so Stop ends it; the
        # default daemon would outlive it. Never `--cloud`: a cloud box cannot see the worktree.
        Harness("devin", "devin", ("acp", "--process-model", "in-process"), mode="bypass", gate=True),
        Harness("g-claude", "claude", adapter="claude-agent-acp", binary_env="CLAUDE_CODE_EXECUTABLE", launcher="g-claude",
                mode="bypassPermissions", gate=True, resume=("zsh", "-ic", 'g-claude --resume "$1"', "zsh", "{session}")),
        # opencode's ACP server picks its first configured model, not the one the TUI last used, so a
        # session takes that model from opencode's own state (_opencode_models). No model id is named
        # here: it is the user's setup, not the repo's. The TUI continues an ACP session by its id
        # (`opencode --session`); the row carries no {prompt} word, so a hand-off that cut a turn
        # pastes the plain continue command and the turn is picked up by hand.
        Harness("opencode", "opencode", ("acp",), models=_opencode_models, gate=True,
                resume=("opencode", "--session", "{session}")),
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
