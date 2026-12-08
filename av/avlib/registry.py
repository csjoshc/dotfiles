"""Which agent session is where: registry.json maps sessions to Rex blocks and files to
sessions. Hooks (`av hook agent`) note sessions; `av doc`/`av page` bind files. Binding
is explicit — no "most recently active" guessing: an ambiguous pane yields a picker on
a tty or an error naming the candidates plus `--agent`."""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from avlib import atomic, core

# One RMW cycle per call; ThreadingHTTPServer runs handlers concurrently, and two server
# processes overlap during a restart handover (avlib/restart.py), so each mutator holds
# both the intra-process lock and an exclusive flock on registry.lock for its whole RMW.
_LOCK = threading.Lock()


@contextlib.contextmanager
def _locked() -> Iterator[None]:
    """Serialize registry and page_ids RMW cycles across threads and across processes."""
    with _LOCK:
        fd = os.open(core.state_dir() / "registry.lock", os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


def _path() -> Path:
    return core.state_dir() / "registry.json"


def load() -> dict[str, Any]:
    try:
        data = json.loads(_path().read_text())
    except (OSError, ValueError):
        data = {}
    data.setdefault("sessions", {})
    data.setdefault("files", {})
    data.setdefault("picks", {})
    # subject -> the harness it was bound to, kept after that session's row goes (drop_session, reap).
    data.setdefault("harnesses", {})
    return data


def _write(path: Path, data: dict[str, Any]) -> None:
    atomic.write(path, json.dumps(data, indent=1) + "\n")


def save(data: dict[str, Any]) -> None:
    _write(_path(), data)


@dataclass(frozen=True)
class SessionIdentity:
    """Which session is where, as reported by its hook or the spawn that opened its page.

    `socket` is the inbox an omp session's av extension bound; other harnesses have none.
    `config_dir` is the CLAUDE_CONFIG_DIR a launcher gave the session, or a codex session's CODEX_HOME."""

    session_id: str
    harness: str
    rex_block: str | None = None
    cwd: str | None = None
    pid: int | None = None
    socket: str | None = None
    config_dir: str | None = None


def note_session(identity: SessionIdentity) -> None:
    if identity.config_dir is not None and not isinstance(identity.config_dir, str):
        raise core.Refused("config_dir must be a path")
    with _locked():
        data = load()
        row = {"harness": identity.harness, "rex_block": identity.rex_block, "cwd": identity.cwd, "pid": identity.pid, "seen": time.time()}
        if identity.socket:
            row["socket"] = identity.socket
        if identity.config_dir:
            row["config_dir"] = identity.config_dir
        data["sessions"][identity.session_id] = row
        save(data)


def config_dirs() -> list[str]:
    """Every CLAUDE_CONFIG_DIR a session reported."""
    return sorted({s["config_dir"] for s in load()["sessions"].values()
                   if s.get("config_dir") and s.get("harness") != "codex"})


def session(session_id: str) -> dict[str, Any] | None:
    return load()["sessions"].get(session_id)


def session_of(harness: str, pid: int) -> str | None:
    """The session a harness process runs now: its latest row, since /new keeps the process."""
    rows = load()["sessions"].items()
    seen = [(s["seen"], sid) for sid, s in rows if s.get("harness") == harness and s.get("pid") == pid]
    return max(seen)[1] if seen else None


# What a session that ends leaves behind elsewhere, told before its row goes: a task taken to it is
# given back. A listener keeps none of the session from being dropped.
_ENDED: list[Callable[[str], None]] = []


def on_session_end(listener: Callable[[str], None]) -> None:
    """Have `listener` told of each session that ends, before its row is dropped."""
    _ENDED.append(listener)


def _ended(session_id: str) -> None:
    """Tell every listener the session ended. A failing listener cannot keep the session, or the
    listeners after it, from being told and dropped."""
    for listener in tuple(_ENDED):
        try:
            listener(session_id)
        except Exception:  # a listener's failure is its own; the session still goes
            continue


def drop_session(session_id: str) -> None:
    _ended(session_id)
    with _locked():
        data = load()
        data["sessions"].pop(session_id, None)
        data["picks"] = {b: s for b, s in data["picks"].items() if s != session_id}
        save(data)


def reap(sessions: set[str], subjects: set[str], page_ids: set[str]) -> None:
    """Drop dead state in one write: sessions (their picks and bindings go with them),
    subjects' bindings and page ids. server.sweep_stale composes the sets."""
    # A reaped session ended too; it just never said so, so the give-back runs here as well.
    for session_id in sessions:
        _ended(session_id)
    with _locked():
        data = load()
        for session_id in sessions:
            data["sessions"].pop(session_id, None)
        data["files"] = {
            f: s for f, s in data["files"].items() if f not in subjects and s not in sessions
        }
        data["harnesses"] = {f: h for f, h in data["harnesses"].items() if f in data["files"]}
        data["picks"] = {b: s for b, s in data["picks"].items() if s not in sessions}
        save(data)
        if page_ids:
            pages = load_pages()
            for page_id in page_ids:
                pages.pop(page_id, None)
            _write(core.page_ids_path(), pages)


def bind(subject: str, session_id: str) -> str:
    """Bind `subject` to `session_id`, the session that answers it now, and answer that session.

    Every claim on a note comes through here: a page opened from a session, and a harness hook
    handing its held requests to one. The newest claim answers, so the two paths cannot disagree
    about which session a note is bound to, and a page reads the one this wrote.
    """
    with _locked():
        data = load()
        data["files"][subject] = session_id
        sess = data["sessions"].get(session_id)
        if sess and sess.get("harness"):
            data["harnesses"][subject] = sess["harness"]
        if sess and sess.get("rex_block"):
            data["picks"][sess["rex_block"]] = session_id
        save(data)
        return session_id


def load_pages() -> dict[str, str]:
    try:
        return json.loads(core.page_ids_path().read_text())
    except (OSError, ValueError):
        return {}


def save_page(page_id: str, subject: str) -> None:
    with _locked():
        pages = load_pages()
        pages[page_id] = subject
        _write(core.page_ids_path(), pages)


def bound(subject: str) -> str | None:
    return load()["files"].get(subject)


def harness_of(subject: str, data: dict[str, Any] | None = None) -> str | None:
    """The harness of the session `subject` is bound to, still there after that session's row goes
    (SessionEnd, reap): a page must keep knowing how its harness takes requests. `data` is a
    registry read the caller already has."""
    data = load() if data is None else data
    sid = data["files"].get(subject)
    row = data["sessions"].get(sid) if sid else None
    return (row or {}).get("harness") or data["harnesses"].get(subject)


def _sessions_in(data: dict[str, Any], rex_block: str) -> list[str]:
    found = [(s["seen"], sid) for sid, s in data["sessions"].items() if s.get("rex_block") == rex_block]
    return [sid for _, sid in sorted(found, reverse=True)]


def sessions_in(rex_block: str) -> list[str]:
    return _sessions_in(load(), rex_block)


def resolve_pane(rex_block: str, agent: str | None = None) -> tuple[str | None, list[str]]:
    """The session a shell in `rex_block` means: --agent, the pane's pick, or its only
    session. Returns (session_id, candidates) — session_id None when ambiguous/none."""
    with _locked():
        data = load()
        candidates = _sessions_in(data, rex_block)
        if agent:
            if agent not in data["sessions"] and agent not in candidates:
                return None, candidates
            # Explicit cross-pane `--agent` still resolves, but only a session in this pane
            # belongs in `picks[rex_block]` (unqualified resolves only honor picks in `candidates`).
            if agent in candidates:
                data["picks"][rex_block] = agent
                save(data)
            return agent, candidates
    pick = data["picks"].get(rex_block)
    if pick in candidates:
        return pick, candidates
    return (candidates[0], candidates) if len(candidates) == 1 else (None, candidates)




def held_files_for(session_id: str, rex_block: str | None) -> list[str]:
    """Files this session should pick up held requests for: bound to it, or unbound
    files last touched by a session in its own pane."""
    data = load()
    mine = [p for p, s in data["files"].items() if s == session_id]
    if rex_block:
        siblings = {sid for sid in sessions_in(rex_block)}
        mine += [p for p, s in data["files"].items() if s in siblings and p not in mine]
    return mine
