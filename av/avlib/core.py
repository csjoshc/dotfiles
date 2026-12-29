"""State paths, the API token, and page-id signatures.

Three loopback listeners: the API (port AV_PORT) requires the bearer token on every request;
the shell port (AV_PORT+1) serves pages under signed ids that are capabilities for that page's
thread only; the content port (AV_PORT+2) serves what a frame loads under that page's own hostname
(avlib/content.py): an HTML page's directory, or a running app (avlib/transport.py). Fixes ah's open
control plane: any local process could drive it.
"""

from __future__ import annotations

import fcntl
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import subprocess
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from avlib import atomic

HOST = "127.0.0.1"
# The board server's address, which users bookmark (BOM.md). A test or a per-run server sets AV_PORT
# instead, so several can run on one host; nothing else reads this default.
DEFAULT_PORT = 7530


@cache
def _profile() -> dict[str, Any]:
    """The machine this checkout serves av on, when it is not the browser's own (remote-host.json)."""
    return json.loads(Path(__file__).resolve().parents[1].joinpath("remote-host.json").read_text())


@cache
def _remote_port(hostname: str) -> int | None:
    profile = _profile()
    return int(profile["port"]) if _alias(hostname) == _alias(profile["host"]) else None


def _alias(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.partition(".")[0].lower())


def api_port() -> int:
    override = os.environ.get("AV_PORT")
    return int(override) if override is not None else _remote_port(socket.gethostname()) or DEFAULT_PORT


def page_port() -> int:
    return api_port() + 1


def content_port() -> int:
    return api_port() + 2


def ports() -> tuple[int, int, int]:
    """av's own ports: the API's, the shell's and the content's. The one list of them: the listeners
    bind these, and the admission rule (proxy.upstream_origin) refuses each as an app's address."""
    return api_port(), page_port(), content_port()


def remote_host() -> str | None:
    """The login@host a browser on another machine reaches this AV service at, or None when av runs
    on the browser's own machine, where a tunnel is one nobody else has to run."""
    profile = _profile()
    if _alias(socket.gethostname()) != _alias(profile["host"]):
        return None
    # A profile from before `user` was kept still names a reachable host.
    user = profile.get("user")
    return f"{user}@{profile['host']}" if user else profile["host"]


def _state() -> Path:
    override = os.environ.get("AV_STATE")
    if override is not None:
        return Path(override)
    # An old listener on the Pi must keep its own PID, signing key and page registry.
    name = "av-remote" if api_port() == _remote_port(socket.gethostname()) else "av"
    return Path.home() / ".local" / "state" / name


# Env vars a process inherits from the agent session or pane that spawned it. The server
# scrubs them from children it starts so they never claim a session they are not in.
SESSION_ENV = (
    "CLAUDE_CODE_SESSION_ID",
    "CLAUDE_CODE_MESSAGING_SOCKET",
    "CLAUDE_CODE_MESSAGING_TOKEN",
    "CLAUDE_PID",
    "CODEX_THREAD_ID",
    "OPENCODE_SESSION_ID",
    "REX_BLOCK",
    "REX_SESSION",
)


def state_dir() -> Path:
    state = _state()
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    return state


# Every secret here (the API token, the page-link key): 32 random bytes, as hex.
_TOKEN = re.compile(r"[0-9a-f]{64}")


def _secret(name: str) -> str:
    """The secret `name` is kept as: created under the state directory at 0o600 on its first ask. A
    file that holds no secret (an empty one a crash left, say) counts as none and is made again: an
    empty key would admit `Bearer ` and sign with a key anyone can compute."""
    path = state_dir() / name
    value = atomic.create(path, lambda: secrets.token_hex(32) + "\n", lambda held: bool(_TOKEN.fullmatch(held)))
    if not value:
        raise RuntimeError(f"av: no secret in {path}")
    return value


def token() -> str:
    """The API's bearer token, which signs no page link."""
    return _secret("token")


def link_key() -> str:
    """The secret page links are signed with, beside the token: it answers no bearer."""
    return _secret("link-key")


def check_bearer(header: str | None) -> bool:
    if not header or not header.startswith("Bearer "):
        return False
    key = token()
    # As bytes: compare_digest raises on text that is not ASCII, and a header can hold any.
    return bool(key) and hmac.compare_digest(header[7:].strip().encode(), key.encode())


def _sig(page_id: str) -> str:
    key = link_key()
    if not key:  # an empty key signs with one anyone can compute
        raise RuntimeError(f"av: no page-link key in {state_dir() / 'link-key'}")
    return hmac.new(key.encode(), page_id.encode(), hashlib.sha256).hexdigest()[:24]


def sign(page_id: str) -> str:
    return f"{page_id}.{_sig(page_id)}"


def verify(signed: str) -> str | None:
    page_id, _, sig = signed.rpartition(".")
    if not page_id or not sig:
        return None
    if not hmac.compare_digest(sig.encode(), _sig(page_id).encode()):
        return None
    return None if revoked(page_id) else page_id


# --- revoked page ids --------------------------------------------------------------------------------

# One revoke at a time in this process; the flock orders processes too.
_REVOKING = threading.Lock()


def revoked_path() -> Path:
    """The file of revoked page ids, one per line: a page's signed URL is a capability, and a line takes it back."""
    return state_dir() / "revoked"


def _revoked_ids(path: Path) -> set[str]:
    """What the denylist holds; none when there is no file. Raises for one that is there and cannot be read:
    a revoke must not write over it with less than it held, and a verify must refuse rather than resurrect."""
    try:
        held = path.read_text()
    except FileNotFoundError:
        return set()
    return {line.strip() for line in held.splitlines() if line.strip()}


def revoked(page_id: str) -> bool:
    """Whether `page_id` was revoked. A denylist that cannot be read counts as holding every page: a
    damaged file refuses a capability, it never brings one back."""
    try:
        return page_id in _revoked_ids(revoked_path())
    except (OSError, ValueError):
        return True


def _page_id_of(named: str) -> str:
    """The page id a name holds: a page URL (the signed id after /p/), a signed id, or a page id itself.
    Raises Refused for anything else."""
    if not isinstance(named, str) or not named.strip():
        raise Refused("a page is named by its URL or its id")
    name = named.strip()
    part = name.split("/p/", 1)[1] if "/p/" in name else name
    part = part.split("/", 1)[0].split("?", 1)[0]
    page_id = part.rpartition(".")[0] if "." in part else part
    if not page_id or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in page_id):
        raise Refused(f"{named!r} names no page: give its URL, its signed id or its id")
    return page_id


def revoke(named: str) -> str:
    """Take back the capability `named` holds - a page URL, a signed id or a page id - and answer the page id.
    The denylist is replaced whole, atomically, under a lock every process shares: a reader sees the old list
    or the new one, never part of one, so a torn write cannot resurrect a revoked URL. Revoking twice is one
    revoke."""
    page_id = _page_id_of(named)
    path = revoked_path()
    with _REVOKING:
        fd = os.open(path.with_name(path.name + ".lock"), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                held = _revoked_ids(path)
            except (OSError, ValueError) as error:
                raise Refused(f"{path} cannot be read: fix or remove it ({error})") from error
            atomic.write(path, "".join(f"{one}\n" for one in sorted(held | {page_id})), 0o600)
        finally:
            os.close(fd)
    return page_id


def scrub_session_env(env: dict[str, str]) -> dict[str, str]:
    return {k: v for k, v in env.items() if k not in SESSION_ENV}


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


# --- the server's ownership of its state: one pidfile, one lock held for the serving process's life ---

# server.pid names the process that serves, written whole; the lock beside it is held for that process's
# life and is what makes it the only server, however many starters race for it.
PIDFILE = "server.pid"
LOCKFILE = "server.lock"
_LOCKFD: int | None = None


def pidfile() -> Path:
    return state_dir() / PIDFILE


def read_pid() -> int | None:
    """The pid server.pid names, or None when it holds no number."""
    try:
        return int(pidfile().read_text().strip())
    except (OSError, ValueError):
        return None


def record_pid(pid: int) -> None:
    """Write `pid` to server.pid whole: a reader sees the old pid or the new one, never part of one."""
    atomic.write(pidfile(), f"{pid}\n")


@contextmanager
def claim_worktree(worktree: Path) -> Iterator[int]:
    """Exclude terminal pastes through agent registration, and agent starts while pasted."""
    fd = os.open(worktree, os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as busy:
            raise BlockingIOError("a terminal or agent is taking this worktree") from busy
        yield fd
    finally:
        os.close(fd)


def claim_server() -> bool:
    """Take the server lock for this process's life and record its pid. False when another server holds
    it: the lock is the one owner, so a second starter can never serve as well."""
    global _LOCKFD
    if _LOCKFD is not None:
        return True
    fd = os.open(state_dir() / LOCKFILE, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return False
    _LOCKFD = fd
    record_pid(os.getpid())
    return True


def release_server() -> None:
    """Give up the server lock: the next process may claim it. A process that exits releases it anyway."""
    global _LOCKFD
    if _LOCKFD is not None:
        os.close(_LOCKFD)
        _LOCKFD = None


def page_ids_path() -> Path:
    """page id -> subject file, so a signed id resolves to its file across restarts."""
    return state_dir() / "pages.json"


def run(argv: list[str], timeout: float, cwd: Path | None = None) -> tuple[int, str]:
    """Run one call: its exit status, and its stdout on success, else its stderr or stdout. The one
    process helper a module that is not runs, act or terminal goes through (`pickup` is the first);
    it takes no input, and bytes that are not text are replaced, never raised."""
    out = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
    printed = out.stdout if out.returncode == 0 else out.stderr or out.stdout
    return out.returncode, printed.decode(errors="replace")


@dataclass(frozen=True)
class Refusal:
    """Why nothing was done: the one refusal every module answers with, where runs, terminal and acp
    each defined a look-alike of their own. acp's is a subclass of this, adding `gone`."""

    said: str


class Refused(ValueError):
    """A request refused on purpose, raised with the sentence the user is told. Every listener answers
    it the same way: a 4xx {"done": false, "said": the sentence}, `status` choosing which 4xx and
    `extra` the body's further fields. Any other exception, a ValueError included, is av's own and
    answers the shared 500: a bug can no longer pose as a refusal, so a refusal may still be raised
    as the ValueError every caller it passed expected."""

    def __init__(self, said: str, status: int = 400, **extra: Any) -> None:
        super().__init__(said)
        self.status = status
        self.extra = extra
