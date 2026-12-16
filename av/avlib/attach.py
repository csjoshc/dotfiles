"""The av-attach link: how the board says "open this task's conversation in a terminal" to the machine the
browser is on.

The av-attach helper on the browser's machine reads it (`parse`) and builds what its terminal runs
(`command`): a directory-bound command on the server's own machine, or the same command through `ssh -t` on
any other.

    av-attach://open?v=1&machine=<id>&host=<name>&user=<login>&cwd=<path>&harness=<row>&session=<id>[&prompt=continue]

A link is a verb, never a command. It names a harness row and a session, and the helper takes the words to
run from its own tables (harnesses.HARNESSES, PROMPTS). Any web page can open an av-attach link, so the most one
can do is resume a known harness's session in some folder. `parse` is that boundary, and `link` writes only
what `parse` accepts back. A link that starts a harness is refused: no av writes one, and each verb a link
may name is one more a page can ask for.
"""

from __future__ import annotations

import getpass
import os
import re
import secrets
import shlex
import sys
import time
import unicodedata
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from avlib import atomic
from avlib.acp import harnesses

LIB = Path(__file__).resolve().parents[2] / "lib"  # the repo's shared code, beside av/
NAME_CACHE = 60.0  # seconds the Tailscale name is kept: asking for it starts a process
MAX_LINK_BYTES = 8192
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
# A link as version 1 is written: `name=value` pairs, every character of a value that is not plain percent-encoded.
_PAIR = r"[a-z]{1,16}=(?:[A-Za-z0-9._~/-]|%[0-9A-Fa-f]{2})*"
_WRITTEN = re.compile(rf"av-attach://open\?{_PAIR}(?:&{_PAIR})*")
# An alias of an ssh config that ssh reads as one host: no pattern, and no option.
_ALIAS = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_LOCAL_RUN = (
    "import os,sys; exec(\"path,device,inode,*words=sys.argv[1:]\\n"
    "fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)\\n"
    "held=os.fstat(fd)\\n"
    "if (held.st_dev,held.st_ino)!=(int(device),int(inode)):\\n"
    " raise SystemExit('the approved folder changed before launch')\\n"
    "os.fchdir(fd)\\n"
    "os.execvp(words[0],words)\")"
)
# The characters no folder of a link holds, each by the name a refusal gives its kind. `_quoted` makes any
# folder one word of a POSIX shell, but the ssh form of a command runs under the server's login shell, and
# fish reads a backslash before a quote differently: a folder named for that could run commands there. So
# no shell is handed such a folder, and the quoting is the second guard. PowerShell reads the curly quotes
# U+2018 to U+201B as a single quote and U+201C to U+201E as a double quote, so one of them would end the
# quoted folder there: each is a quote here too.
_MISREAD = {"'": "a quote", '"': "a quote", "\\": "a backslash", "$": "a dollar sign", "`": "a backtick",
            **dict.fromkeys("\u2018\u2019\u201a\u201b" + "\u201c\u201d\u201e", "a quote")}
_EVERY = ("v", "machine", "host", "user", "cwd", "harness", "session")  # the parameters every link has
_OPTIONAL = ("prompt",)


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
    session: str  # the session to resume
    prompt: str = ""  # a key of PROMPTS, or ""


@dataclass(frozen=True)
class Refusal:
    """Why a link is not acted on, or not written, in av's own words: a log or a notice can show both as they
    are. No value a link brought is repeated in them, and a parameter it made up is at most 16 lowercase letters."""

    field: str  # the part at fault: a parameter's name, `scheme`, or `link` for how the link is written
    said: str  # what is wrong with it


def machine_id() -> str:
    """This machine's id: 32 random lowercase hex characters in ~/.config/av/machine-id, made by the first
    read. The server writes it into its links and the helper compares it with its own, so the two agree on
    whether they share a machine by reading this one file."""
    path = Path.home() / ".config" / "av" / "machine-id"
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    return atomic.create(path, lambda: secrets.token_hex(16) + "\n", lambda held: bool(_MACHINE.fullmatch(held)))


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


def _parameters(url: str) -> dict[str, str] | Refusal:
    """A link's parameters by name, decoded, or what is wrong with how it is written."""
    if not url.startswith("av-attach:"):
        return Refusal("scheme", "this is not an av-attach link")
    if len(url) > MAX_LINK_BYTES:
        return Refusal("link", "it exceeds the link size limit")
    try:
        if len(url.encode("utf-8", errors="strict")) > MAX_LINK_BYTES:
            return Refusal("link", "it exceeds the link size limit")
    except UnicodeEncodeError:
        return Refusal("link", "it is not UTF-8")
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
        if name not in _EVERY + _OPTIONAL:
            return Refusal(name, "an av-attach link has no such parameter")
    for name in _EVERY:
        if name not in found:
            return Refusal(name, "it is missing")
    row = harnesses.HARNESSES.get(found["harness"])
    misread = _misread(found["cwd"])
    checks: list[tuple[str, object, str]] = [
        ("machine", _MACHINE.fullmatch(found["machine"]), "it is not a machine id: 32 lowercase hex characters"),
        ("host", not found["host"] or _HOST.fullmatch(found["host"]), "it is not a Tailscale name: one in .ts.net"),
        ("user", _LOGIN.fullmatch(found["user"]), "it is not a login name"),
        ("cwd", not misread, misread),
        ("cwd", found["cwd"].startswith("/"), "it is not an absolute path"),
        ("harness", row is not None and row.resume is not None, "it is no harness with a resume command"),
        ("session", _SESSION_ID.fullmatch(found["session"]), "it is not a session id"),
        ("prompt", "prompt" not in found or found["prompt"] in PROMPTS, "it is not one of a link's fixed words"),
    ]
    return next((Refusal(field, said) for field, right, said in checks if not right), None)


def parse(url: str) -> Attach | Refusal:
    """What a link asks for, or the first thing wrong with it. The trust boundary: any web page can open an
    av-attach link, so whatever is not exactly a version 1 session link is refused, and what is accepted
    names rows of av's own tables, never words to run."""
    found = _parameters(url)
    if isinstance(found, Refusal):
        return found
    return _wrong(found) or Attach(
        found["machine"], found["host"], found["user"], found["cwd"], found["harness"], found["session"],
        prompt=found.get("prompt", ""))


def link(identity: Identity, cwd: str | Path, harness: str, session: str, prompt: str = "") -> str | Refusal:
    """The link a server writes to open `session` of `harness` in `cwd` on `identity`'s machine, or the
    Refusal `parse` gives it: only a link `parse` accepts is ever written, so a folder a shell could
    misread, a session that is not an id and a harness with no resume command answer why not, not a link."""
    fields = {"v": "1", "machine": identity.machine, "host": identity.host, "user": identity.user,
              "cwd": os.fspath(cwd), "harness": harness, "session": session}
    if prompt:
        fields["prompt"] = prompt
    written = "av-attach://open?" + urllib.parse.urlencode(fields, safe="/", quote_via=urllib.parse.quote)
    asked = parse(written)
    return written if isinstance(asked, Attach) else asked


def _quoted(text: str) -> str:
    """`text` as one word of a POSIX shell, in single quotes whatever it holds."""
    return "'" + text.replace("'", "'\\''") + "'"


def _words(attach: Attach) -> list[str]:
    """The words a link stands for, from av's tables: a row's resume words with the session and the prompt's
    sentence in their places. `{prompt}` is left out when the link carries none, and a row without that
    word keeps its words whatever the link carries."""
    fills = {"{session}": attach.session, "{prompt}": PROMPTS.get(attach.prompt)}
    words = (fills.get(word, word) for word in harnesses.HARNESSES[attach.harness].resume or ())
    return [word for word in words if word is not None]


def _alias(host: str) -> str:
    """One unambiguous alias for `host`, or "". Multiple HostName values make a stanza unknown."""
    try:
        lines = (Path.home() / ".ssh" / "dt-remote" / "ssh_config").read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return ""
    blocks: list[tuple[list[str], list[str]]] = []
    hosts: list[str] = []
    names: list[str] = []
    for line in lines:
        line = line.partition("#")[0].strip()
        key, _, value = line.partition(" ")
        if key.lower() == "host":
            if hosts:
                blocks.append((hosts, names))
            hosts, names = value.split(), []
        elif key.lower() == "hostname" and hosts:
            names.append(value.strip())
    if hosts:
        blocks.append((hosts, names))
    matches = [
        block_hosts[0]
        for block_hosts, block_names in blocks
        if len(block_hosts) == len(block_names) == 1
        and _ALIAS.fullmatch(block_hosts[0])
        and block_names[0] == host
    ]
    return matches[0] if len(matches) == 1 else ""


def command(
    attach: Attach,
    own_machine: str,
    alias: str | None = None,
    folder_identity: tuple[int, int] | None = None,
) -> list[str] | Refusal:
    """The argv a terminal runs for a link `parse` accepted. A local command requires the inspected folder's
    device and inode and refuses without them; a remote command runs through `ssh -t`, under dt remote's
    alias for the server where there is one. A server with no Tailscale name cannot be reached remotely."""
    if attach.machine == own_machine:
        if folder_identity is None:
            return Refusal("cwd", "the folder was not inspected")
        device, inode = folder_identity
        return [sys.executable, "-c", _LOCAL_RUN, attach.cwd, str(device), str(inode), *_words(attach)]
    line = "cd " + _quoted(attach.cwd) + " && " + shlex.join(_words(attach))
    if not attach.host:
        return Refusal("host", "the av server has no Tailscale name, so attach on the server's machine")
    target = (_alias(attach.host) if alias is None else alias) or f"{attach.user}@{attach.host}"
    return ["ssh", "-t", target, line]
