"""av/avlib/attach.py, the folder of a link: one that holds a quote, a backslash, `$`, a backtick or a control
character is in no link the parser reads. The command puts the folder in a POSIX shell's single quotes, and
its ssh form runs under the server's login shell: fish reads a backslash before a quote differently, so a
folder named for that could run commands there. The grammar keeps those characters out; the quoting is the
second guard, and attach_test.py holds it to the same characters. No test here starts a process."""

import urllib.parse

import pytest
from attach_support import ELSEWHERE, IDENTITY, SESSION, SESSION_LINK, changed, session_link
from avlib import attach

# A character no folder of a link holds: what it is, the character, and the words a refusal names its kind by.
MISREAD = (
    ("a single quote", "'", "a quote"),
    ("a double quote", '"', "a quote"),
    ("a backslash", "\\", "a backslash"),
    ("a dollar sign", "$", "a dollar sign"),
    ("a backtick", "`", "a backtick"),
    ("a NUL", "\x00", "a control character"),
    ("a tab", "\t", "a control character"),
    ("a newline", "\n", "a control character"),
    ("a carriage return", "\r", "a control character"),
    ("an escape character", "\x1b", "a control character"),
    ("a delete character", "\x7f", "a control character"),
    ("a C1 control character", "\x85", "a control character"),
    ("a line separator", "\u2028", "a line break"),
    ("a paragraph separator", "\u2029", "a line break"),
)
ROWS = pytest.mark.parametrize(("char", "named"), [row[1:] for row in MISREAD[:1]], ids=[row[0] for row in MISREAD[:1]])
# The names in the folders below: no refusal says one.
NAMES = ("Okapi", "Quokka", "Zebu")


def carrying(good: str, folder: str) -> str:
    """`good` with `folder` as its cwd, percent-encoded as `link` writes one: what a page can open, since
    `link` writes no such link itself."""
    return changed(good, "cwd", urllib.parse.quote(folder))


@pytest.mark.pure
@ROWS
def test_a_folder_a_shell_could_misread_is_refused(char, named):
    # The character alone, inside a name and last.
    folders = (f"/{char}", f"/srv/Okapi{char}Quokka/Zebu", f"/srv/Okapi/Zebu{char}")
    answers = [attach.parse(carrying(SESSION_LINK, folder)) for folder in folders]
    for answer in answers:
        assert isinstance(answer, attach.Refusal), answer
        assert answer.field == "cwd" and named in answer.said, answer
        # None of the folder is in the words: not the character, not a name, nothing a log could not show.
        assert char not in answer.said and not any(name in answer.said for name in NAMES), answer
        assert answer.said.isascii() and answer.said.isprintable(), answer
    assert len(set(answers)) == 1, answers  # one answer for the kind of character, whatever else the folder holds


@pytest.mark.pure
@pytest.mark.parametrize("folder", [
    "/Users/josh/My Projects/dotfiles.wt/av-everywhere w-11",
    "/home/josé/café au lait/日本 語/tâche-2.b",
    # Every printable ASCII character the rule leaves alone: it refuses the five above and no other.
    "/" + "".join(chr(code) for code in range(0x20, 0x7F) if chr(code) not in "'\"\\$`"),
], ids=["spaces, dots and dashes", "letters outside ASCII", "all other printable ASCII"])
def test_ordinary_folder_names_still_parse(folder):
    # red-first: exempt preservation; these folders parsed before the rule, and the rule must not take them
    asked = attach.parse(session_link(IDENTITY, folder, "codex", SESSION))
    assert isinstance(asked, attach.Attach) and asked.cwd == folder, asked
    # No quote is in the folder, so the word a shell reads is the folder between two: the remote form
    # quotes it so, and the local form refuses until the folder has been inspected (attach.command).
    assert attach.command(asked, ELSEWHERE) == ["ssh", "-t", "josh@mac.tail1.ts.net", f"cd '{folder}' && codex resume {SESSION}"]
    refused = attach.command(asked, IDENTITY.machine)
    assert isinstance(refused, attach.Refusal) and refused.field == "cwd", refused

