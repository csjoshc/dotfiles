"""The av-attach link: how the board says "open this task's conversation in a terminal" to the machine the
browser is on.

The av server writes the link (`link`, `link_start`) and the text Copy attach command copies (`snippet`).
The av-attach helper on the browser's machine reads it (`parse`) and builds what its terminal runs
(`command`): the command itself on the server's own machine, the same command through `ssh -t` on any other.

    av-attach://open?v=1&machine=<id>&host=<name>&user=<login>&cwd=<path>&harness=<row>&session=<id>[&prompt=continue]
    av-attach://open?v=1&machine=<id>&host=<name>&user=<login>&cwd=<path>&harness=<row>&action=start[&again=1]

A link is a verb, never a command. It names a harness row and a session, or a terminal-hosted row to start,
and the helper takes the words to run from its own tables (acp.HARNESSES, STARTS, PROMPTS). Any web page can
open an av-attach link, so the most one can do is resume a known harness's session, or start a hosted
harness, in some folder. `parse` is that boundary.
"""

from __future__ import annotations

import getpass
import os
import re
import secrets
import shlex
import sys
import tempfile
import time
import unicodedata
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from avlib import acp

LIB = Path(__file__).resolve().parents[2] / "lib"  # the repo's shared code, beside av/
NAME_CACHE = 60.0  # seconds the Tailscale name is kept: asking for it starts a process
# A terminal-hosted harness: the words that start it in a task's worktree, then the words that continue its
# last conversation there (a Resume).
STARTS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "freebuff": (("freebuff-worktree",), ("freebuff-worktree", "--continue")),
}
# The words a link may carry as `prompt`, each with the sentence it stands for where a row's resume words
# say `{prompt}`. A link never carries the sentence.
PROMPTS = {
    "continue": "Continue where you left off.",
}

_MACHINE = re.compile(r"[0-9a-f]{32}")
# A Tailscale MagicDNS name, by the rule dt remote holds its own host to.
_HOST = re.compile(r"[a-z0-9][a-z0-9.-]*\.ts\.net")
# A POSIX login: the portable characters, the first no hyphen, so ssh never reads one as an option.
_LOGIN = re.compile(r"[A-Za-z0-9._][A-Za-z0-9._-]*")
# A session id a command may name: the ids the harnesses give (UUIDs, `thread-...`), never a word a shell reads.
_SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]*")
# A link as `_link` writes one: `name=value` pairs, every character of a value that is not plain percent-encoded.
_PAIR = r"[a-z]{1,16}=(?:[A-Za-z0-9._~/-]|%[0-9A-Fa-f]{2})*"
_WRITTEN = re.compile(rf"av-attach://open\?{_PAIR}(?:&{_PAIR})*")
# An alias of an ssh config that ssh reads as one host: no pattern, and no option.
_ALIAS = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
# The characters no folder of a link holds, each by the name a refusal gives its kind. `_quoted` makes any
# folder one word of a POSIX shell, but the ssh form of a command runs under the server's login shell, and
# fish reads a backslash before a quote differently: a folder named for that could run commands there. So
# no shell is handed such a folder, and the quoting is the second guard. PowerShell reads the curly quotes
# U+2018 to U+201B as a single quote and U+201C to U+201E as a double quote, so one of them would end the
# quoted folder there: each is a quote here too.
_MISREAD = {"'": "a quote", '"': "a quote", "\\": "a backslash", "$": "a dollar sign", "`": "a backtick",
            **dict.fromkeys("\u2018\u2019\u201a\u201b" + "\u201c\u201d\u201e", "a quote")}
_EVERY = ("v", "machine", "host", "user", "cwd", "harness")  # the parameters every link has
_EITHER = ("session", "action", "prompt", "again")  # the ones only a session link or only a start link has


@dataclass(frozen=True)
class Identity:
    """The machine an av server runs on, as its links name it."""

    machine: str  # machine_id()
    host: str  # its Tailscale name, "" when it has none
    user: str  # the login the server runs as, which ssh needs: it may differ from the browser machine's


@dataclass(frozen=True)
class Attach:
    """A link `parse` accepted: every field is one the link's version allows."""

    machine: str
    host: str
    user: str
    cwd: str
    harness: str
    session: str = ""  # the session to resume, "" in a start link
    action: str = ""  # "start" in a start link, "" in a session link
    prompt: str = ""  # a key of PROMPTS, or ""
    again: bool = False  # a start link that continues the row's last conversation


@dataclass(frozen=True)
class Refusal:
    """Why a link is not acted on, or not written, in av's own words: a log or a notice can show both as they
    are. No value a link brought is repeated in them, and a parameter it made up is at most 16 lowercase letters."""

    field: str  # the part at fault: a parameter's name, `scheme`, or `link` for how the link is written
    said: str  # what is wrong with it


def _kept(path: Path) -> str:
    """The machine id `path` holds, or "" when it holds none."""
    try:
        held = path.read_text().strip()
    except (OSError, ValueError):
        return ""
    return held if _MACHINE.fullmatch(held) else ""


def machine_id() -> str:
    """This machine's id: 32 random lowercase hex characters in ~/.config/av/machine-id, made by the first
    read. The server writes it into its links and the helper compares it with its own, so the two agree on
    whether they share a machine by reading this one file."""
    path = Path.home() / ".config" / "av" / "machine-id"
    if not _kept(path):
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, part = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")  # the owner's alone, as the id is
        try:
            with os.fdopen(fd, "w") as out:
                out.write(secrets.token_hex(16) + "\n")
            # A link, not a rename: when the server and the helper both make the first id, the second finds
            # the name taken and reads the first one's.
            os.link(part, path)
        except FileExistsError:
            if not _kept(path):
                os.replace(part, path)  # the file there holds no id
        finally:
            Path(part).unlink(missing_ok=True)
    return _kept(path)


_NAMED: tuple[float, str] | None = None  # when the Tailscale name was asked for, and the answer


def _tailscale_name() -> str:
    """This machine's Tailscale name, asked of lib/tailscale.py and kept NAME_CACHE seconds. The module is
    imported here and not at the top, as av/runtime.py reads lib/python_runtime.py: only the server asks,
    and this file still loads where no lib/ is beside av/."""
    global _NAMED
    if _NAMED is None or time.monotonic() - _NAMED[0] >= NAME_CACHE:
        if str(LIB) not in sys.path:
            sys.path.insert(0, str(LIB))
        import tailscale

        _NAMED = (time.monotonic(), tailscale.self_name())
    return _NAMED[1]


def identity(name: Callable[[], str] = _tailscale_name) -> Identity:
    """The machine this server runs on: its id, its Tailscale name as `name` answers it, and its login. A
    lookup that raises, as in a checkout with no lib/tailscale.py, is no name: its links still open on this
    machine, and elsewhere they say why not."""
    try:
        host = name()
    except Exception:
        host = ""
    return Identity(machine_id(), host, getpass.getuser())


def _misread(cwd: str) -> str:
    """What is wrong with a folder that holds a character a shell could misread, or "" for one that holds
    none: a character of _MISREAD, a control character or a line break. The words name the kind of
    character and hold nothing of `cwd`."""
    for char in cwd:
        control = unicodedata.category(char) in ("Cc", "Zl", "Zp")
        if kind := _MISREAD.get(char, "a control character or a line break" if control else ""):
            return f"it holds {kind}, which a shell could misread"
    return ""


def _link(identity: Identity, worktree: str | os.PathLike[str], harness: str, rest: dict[str, str]) -> str | Refusal:
    cwd = os.fspath(worktree)
    if misread := _misread(cwd):
        return Refusal("cwd", misread)
    fields = {"v": "1", "machine": identity.machine, "host": identity.host, "user": identity.user,
              "cwd": cwd, "harness": harness, **rest}
    return "av-attach://open?" + urllib.parse.urlencode(fields, safe="/", quote_via=urllib.parse.quote)


def link(
    identity: Identity, worktree: str | os.PathLike[str], harness: str, session: str, prompt: str = ""
) -> str | Refusal:
    """The link that resumes `session` of `harness` in `worktree` on the server `identity` names. `prompt` is
    "" or a key of PROMPTS. A folder a shell could misread gets no link: the answer is the Refusal `parse`
    gives it (`_misread`). Nothing else is checked here: `parse` is the one check, for the server's links too."""
    return _link(identity, worktree, harness, {"session": session} | ({"prompt": prompt} if prompt else {}))


def link_start(
    identity: Identity, worktree: str | os.PathLike[str], harness: str, again: bool = False
) -> str | Refusal:
    """The link that starts a terminal-hosted `harness` (a row of STARTS) in `worktree`; `again` is a Resume.
    A folder a shell could misread gets the same Refusal as from `link`."""
    return _link(identity, worktree, harness, {"action": "start"} | ({"again": "1"} if again else {}))


def _parameters(url: str) -> dict[str, str] | Refusal:
    """A link's parameters by name, decoded, or what is wrong with how it is written."""
    if not url.startswith("av-attach:"):
        return Refusal("scheme", "this is not an av-attach link")
    if not _WRITTEN.fullmatch(url):
        return Refusal("link", "it is not written as av writes one: av-attach://open? and percent-encoded parameters")
    found: dict[str, str] = {}
    for pair in url.partition("?")[2].split("&"):
        name, _, raw = pair.partition("=")
        if name in found:
            return Refusal(name, "it is given twice")
        try:
            found[name] = urllib.parse.unquote(raw, errors="strict")
        except UnicodeDecodeError:
            return Refusal(name, "it is not UTF-8")
    return found


def _wrong(found: dict[str, str]) -> Refusal | None:
    """The first parameter that is not what version 1 of the link allows, or None. The version comes first:
    a later one may have parameters of its own, and the answer to it is its version."""
    if found.get("v") != "1":
        return Refusal("v", "it is not 1, the one version of the link this av reads")
    for name in found:
        if name not in _EVERY + _EITHER:
            return Refusal(name, "an av-attach link has no such parameter")
    for name in _EVERY:
        if name not in found:
            return Refusal(name, "it is missing")
    row = acp.HARNESSES.get(found["harness"])
    misread = _misread(found["cwd"])
    checks: list[tuple[str, object, str]] = [
        ("machine", _MACHINE.fullmatch(found["machine"]), "it is not a machine id: 32 lowercase hex characters"),
        ("host", not found["host"] or _HOST.fullmatch(found["host"]), "it is not a Tailscale name: one in .ts.net"),
        ("user", _LOGIN.fullmatch(found["user"]), "it is not a login name"),
        # The characters before the path: `link` asks only this of a folder, and answers this Refusal.
        ("cwd", not misread, misread),
        ("cwd", found["cwd"].startswith("/"), "it is not an absolute path"),
    ]
    if "session" in found:
        checks += [
            ("action", "action" not in found, "a link names a session or an action, not both"),
            ("again", "again" not in found, "it goes with action=start, not with a session"),
            ("harness", row is not None and row.resume is not None, "it is no harness with a resume command"),
            ("session", _SESSION_ID.fullmatch(found["session"]), "it is not a session id"),
            ("prompt", "prompt" not in found or found["prompt"] in PROMPTS, "it is not one of a link's fixed words"),
        ]
    else:
        checks += [
            ("session", "action" in found, "it is missing, and so is action: a link names one of them"),
            ("action", found.get("action") == "start", "the one action is start"),
            ("prompt", "prompt" not in found, "it goes with a session, not with action=start"),
            ("harness", found["harness"] in STARTS, "it is no harness that is started in a terminal"),
            ("again", "again" not in found or found["again"] == "1", "the one value it takes is 1"),
        ]
    return next((Refusal(field, said) for field, right, said in checks if not right), None)


def parse(url: str) -> Attach | Refusal:
    """What a link asks for, or the first thing wrong with it. The trust boundary: any web page can open an
    av-attach link, so whatever is not exactly a link `link` or `link_start` could have written is refused,
    and what is accepted names rows of av's own tables, never words to run."""
    found = _parameters(url)
    if isinstance(found, Refusal):
        return found
    return _wrong(found) or Attach(
        found["machine"], found["host"], found["user"], found["cwd"], found["harness"],
        session=found.get("session", ""), action=found.get("action", ""), prompt=found.get("prompt", ""),
        again="again" in found)


def _quoted(text: str) -> str:
    """`text` as one word of a POSIX shell, in single quotes whatever it holds."""
    return "'" + text.replace("'", "'\\''") + "'"


def _words(attach: Attach) -> list[str]:
    """The words a link stands for, from av's tables: a hosted row's start or continue words, or a row's
    resume words with the session and the prompt's sentence in their places. `{prompt}` is left out when
    the link carries none, and a row without that word keeps its words whatever the link carries."""
    if attach.action:
        start, again = STARTS[attach.harness]
        return list(again if attach.again else start)
    fills = {"{session}": attach.session, "{prompt}": PROMPTS.get(attach.prompt)}
    words = (fills.get(word, word) for word in acp.HARNESSES[attach.harness].resume or ())
    return [word for word in words if word is not None]


def _alias(host: str) -> str:
    """The alias dt remote's ssh config has for `host`, or "": under the alias ssh checks the host keys dt
    remote recorded. No file, or one that cannot be read, is no alias."""
    try:
        lines = (Path.home() / ".ssh" / "dt-remote" / "ssh_config").read_text().splitlines()
    except (OSError, ValueError):
        return ""
    alias = ""
    for line in lines:
        key, _, value = line.strip().partition(" ")
        if key.lower() == "host":
            alias = value.strip()
        elif key.lower() == "hostname" and value.strip() == host and _ALIAS.fullmatch(alias):
            return alias
    return ""


def command(attach: Attach, own_machine: str) -> list[str] | Refusal:
    """The argv a terminal runs for a link `parse` accepted, on the machine whose id is `own_machine`: the
    link's words in its folder under sh on the server's own machine, and that same line through `ssh -t`
    on any other, under dt remote's alias for the server where there is one. A server with no Tailscale
    name cannot be reached from another machine, and the answer says so."""
    line = "cd " + _quoted(attach.cwd) + " && " + shlex.join(_words(attach))
    if attach.machine == own_machine:
        return ["sh", "-c", line]
    if not attach.host:
        return Refusal("host", "the av server has no Tailscale name, so attach on the server's machine")
    return ["ssh", "-t", _alias(attach.host) or f"{attach.user}@{attach.host}", line]


def snippet(link: str) -> str:
    """What Copy attach command copies: one line for a POSIX shell that hands `link` to the av-attach helper
    of the machine it is pasted on, which decides between the command and ssh as for a click."""
    return "av-attach " + _quoted(link)
