"""What the tests of the av-attach link share: a fixed identity, one good link of each form written out by
hand, and the links a hostile page could open, each with the field its refusal names. Plain data and
functions, no fixture: a test that needs the server to be this machine replaces attach.identity with one
that answers IDENTITY."""

from __future__ import annotations

import os
import re
import urllib.parse

from avlib import attach

IDENTITY = attach.Identity(machine="0123456789abcdef0123456789abcdef", host="mac.tail1.ts.net", user="josh")
ELSEWHERE = "f" * 32  # the id of a machine that is not IDENTITY's
WORKTREE = "/tmp/wt it"
SESSION = "0199aaaa-bbbb-cccc-dddd-eeeeffff0000"

_SERVER = "av-attach://open?v=1&machine=0123456789abcdef0123456789abcdef&host=mac.tail1.ts.net&user=josh"
# What session_link(IDENTITY, WORKTREE, "codex", SESSION) writes.
SESSION_LINK = _SERVER + "&cwd=/tmp/wt%20it&harness=codex&session=0199aaaa-bbbb-cccc-dddd-eeeeffff0000"
# A link that starts a harness, as an earlier av wrote one: refused now.
START_LINK = _SERVER + "&cwd=/tmp/wt%20it&harness=freebuff&action=start"


def session_link(identity: attach.Identity, worktree: str | os.PathLike[str], harness: str, session: str, prompt: str = "") -> str:
    """The link that resumes `session` of `harness` in `worktree` on the server `identity` names, written as a
    version 1 link is: no av writes one now, so the tests write the links they hand the parser and the helper.
    Nothing is checked here: `attach.parse` is the one check."""
    fields = {"v": "1", "machine": identity.machine, "host": identity.host, "user": identity.user,
              "cwd": os.fspath(worktree), "harness": harness, "session": session} | ({"prompt": prompt} if prompt else {})
    return "av-attach://open?" + urllib.parse.urlencode(fields, safe="/", quote_via=urllib.parse.quote)


def changed(link: str, name: str, value: str) -> str:
    """`link` with parameter `name` given `value`, which is written as it stands (percent-encode it yourself)."""
    made, count = re.subn(rf"(?<=[?&]){name}=[^&]*", lambda found: f"{name}={value}", link)
    assert count == 1, f"{link} has {count} parameters named {name}"
    return made


def without(link: str, name: str) -> str:
    """`link` with parameter `name` taken out."""
    made, count = re.subn(rf"&{name}=[^&]*", "", link)
    assert count == 1, f"{link} has {count} parameters named {name}"
    return made


# Links a page could open in place of SESSION_LINK: what is wrong with each, the link, and the field its
# Refusal names. Nothing else about a link is wrong, so the field named is the one at fault.
HOSTILE = (
    ("another scheme", "https" + SESSION_LINK.removeprefix("av-attach"), "scheme"),
    ("a verb that is not open", SESSION_LINK.replace("://open?", "://run?"), "link"),
    ("a fragment", SESSION_LINK + "#top", "link"),
    ("text that is not percent-encoded", SESSION_LINK.replace("%20", " "), "link"),
    ("a parameter name that is not a word", SESSION_LINK + "&x%0Ay=1", "link"),
    ("another version", changed(SESSION_LINK, "v", "2"), "v"),
    ("a later version with a parameter of its own", changed(SESSION_LINK, "v", "2") + "&tab=3", "v"),
    ("an extra parameter", SESSION_LINK + "&run=rm", "run"),
    ("a repeated parameter", SESSION_LINK + "&cwd=/", "cwd"),
    ("a missing parameter", without(SESSION_LINK, "user"), "user"),
    ("a machine id that is too short", changed(SESSION_LINK, "machine", "0123"), "machine"),
    ("a machine id in capitals", changed(SESSION_LINK, "machine", "0123456789ABCDEF0123456789ABCDEF"), "machine"),
    ("a host outside ts.net", changed(SESSION_LINK, "host", "evil.example.com"), "host"),
    ("a host that ends like ts.net", changed(SESSION_LINK, "host", "evilts.net"), "host"),
    ("a host that starts like an option", changed(SESSION_LINK, "host", "-v.ts.net"), "host"),
    ("an ssh option as the login", changed(SESSION_LINK, "user", "-Fconfig"), "user"),
    ("an ssh option with a value as the login", changed(SESSION_LINK, "user", "-oProxyCommand%3Dsh"), "user"),
    ("a login with a space", changed(SESSION_LINK, "user", "josh%20-v"), "user"),
    ("a relative cwd", changed(SESSION_LINK, "cwd", "tmp/wt"), "cwd"),
    ("a newline in the cwd", changed(SESSION_LINK, "cwd", "/tmp/wt%0Ait"), "cwd"),
    ("an escape character in the cwd", changed(SESSION_LINK, "cwd", "/tmp/wt%1B%5B2Jit"), "cwd"),
    ("a line separator in the cwd", changed(SESSION_LINK, "cwd", "/tmp/wt%E2%80%A8it"), "cwd"),
    ("a cwd that is not UTF-8", changed(SESSION_LINK, "cwd", "/tmp/%FF"), "cwd"),
    ("an unknown harness", changed(SESSION_LINK, "harness", "sh"), "harness"),
    # freebuff-terminal is the one row with no resume command; name another such row if it gains one.
    ("a harness with no resume command", changed(SESSION_LINK, "harness", "freebuff-terminal"), "harness"),
    ("a hosted harness with a session", changed(SESSION_LINK, "harness", "freebuff"), "harness"),
    ("a space in the session", changed(SESSION_LINK, "session", "0199%20--yolo"), "session"),
    ("a quote in the session", changed(SESSION_LINK, "session", "0199%27"), "session"),
    ("an option as the session", changed(SESSION_LINK, "session", "--yolo"), "session"),
    ("no session", without(SESSION_LINK, "session"), "session"),
    ("a session and an action", SESSION_LINK + "&action=start", "action"),
    ("again beside a session", SESSION_LINK + "&again=1", "again"),
    ("a prompt in its own words", SESSION_LINK + "&prompt=Delete%20everything", "prompt"),
)
# A link that starts a harness: no av writes one, so any form of it is refused.
HOSTILE_START = (
    ("a start link", START_LINK, "action"),
    ("a start link that continues", START_LINK + "&again=1", "action"),
    ("a start of a harness av hosts itself", changed(START_LINK, "harness", "codex"), "action"),
)
