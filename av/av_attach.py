#!/usr/bin/env python3
"""av-attach: run what an av-attach link stands for, on the machine with the browser.

    av-attach [--window] <link>

A link handler starts it with --window and the link the board opened (attachlib's mac.py, wsl.py and
linux.py); a person starts it by pasting what Copy attach command copied, `av-attach '<link>'`. Either way
avlib.attach.parse is the one check of what the link may ask for, and avlib.attach.command gives the
command: the harness's own words in the link's folder, through `ssh -t` when the av server is another machine.

With --window, or when the helper's output is no terminal, the command runs in a new window of this
machine's terminal: the one `terminal` names in ~/.config/av/attach.json when it is installed, else
attachlib.launchers' choice. Otherwise it runs in the terminal it was pasted in, in the helper's place.

Ask unless known. Any web page can open an av-attach link, so a link is untrusted input, and its command
runs at once only when the link is known (`known`). Any other link is asked about: its folder or host and
the exact command are shown, and only a `y` runs it, typed in this terminal or in the window that opened to
ask (ASK), which closes on any other answer. The helper asks, never the page: a page controls the link, not
the terminal. The folder of a link for this machine is resolved once, and that one path is the folder
judged, shown and entered (`_judged`); a path the parser would refuse in a link is refused there too.

Every run adds one line to ~/.local/state/av/attach.log, its fields separated by a tab: the time; `local`,
`remote <host>` or `refused`; the launcher that opened a window, `here` for a run in place, `-` when
nothing ran, `declined` after any answer but `y`; then the harness and the first 8 characters of the
session, or for a refusal its field and its sentence.

Exit status: 0 once the command runs or its window opened, 2 for a link that is refused, 1 when nothing
ran for another reason. It loads the link's module and attachlib only: no server, and no venv.
"""

from __future__ import annotations

import dataclasses
import json
import os
import shlex
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from attachlib import launchers, machine
from avlib import attach

STAMP = "%Y-%m-%dT%H:%M:%S%z"  # the time of a log line, as strftime and `date` both write it
PROMPT = "Type y and Enter to run it, anything else to leave it: "
# What a window runs for a link that is not known: it shows the question, and only a `y` runs the command.
# The script is the same for every link. What a link brought reaches it as arguments and is only ever read
# as "$1" to "$@", so no word of a link is text a shell reads. $1 to $3 are the lines shown and $4 the
# prompt; $5 is STAMP, $6 to $9 the four fields that follow the time on the line attach.log gets after any
# other answer, ${10} that log; the command is every argument after those. The tabs between the fields are
# printf's, written here as a backslash and a t, and the script is one line: a launcher that types its
# command (attachlib's mac.py) types no tab, which is the completion key, and no line break.
ASK = (
    r'''print_line() { printf '%s\n' "$1" | fold -s -w "${COLUMNS:-80}"; }; '''
    r'''print_line "$1"; print_line "$2"; print_line "$3"; printf '%s' "$4"; read -r answer; '''
    r'''if [ "$answer" = y ]; then shift 10; exec "$@"; fi; '''
    r'''printf '%s\t%s\t%s\t%s\t%s\n' "$(date "+$5")" "$6" "$7" "$8" "$9" >>"${10}"'''
)
USAGE = attach.Refusal("link", "av-attach takes one link, with --window before it for a new window")
# What shows one line to a person with no terminal in front of them, on each kind of machine. The line is
# the argument that follows these: an argument of the script, never text of it.
NOTIFY: dict[str, tuple[str, ...]] = {
    "linux": ("notify-send", "av-attach"),
    "mac": ("osascript", "-e", "on run argv", "-e", 'display notification (item 1 of argv) with title "av-attach"',
            "-e", "end run"),
    "wsl": ("notify-send", "av-attach"),
}


@dataclasses.dataclass(frozen=True)
class Run:
    """What an accepted link comes to on this machine."""

    command: list[str]  # the argv avlib.attach.command built
    where: str  # `local` or `remote <host>`, as attach.log says it
    harness: str
    session: str  # the first 8 characters of the session: the log never holds a whole id
    question: tuple[str, str, str] | None  # the lines shown before a link that is not known runs; None for a known one

    def log(self, how: str) -> None:
        _log(self.where, how, self.harness, self.session)


def _terminal() -> bool:
    """Whether the helper's output is a terminal. What tests replace."""
    return sys.stdout.isatty()


def _replace(command: list[str]) -> None:
    """Run `command` in the helper's place, in this terminal: nothing follows a call that worked. What
    tests replace."""
    sys.stdout.flush()
    os.execvp(command[0], command)


def _logged() -> Path:
    return Path.home() / ".local" / "state" / "av" / "attach.log"


def _log(*fields: str) -> None:
    """Add one line to attach.log: the time, then `fields`. A log that cannot be written stops no run."""
    path = _logged()
    try:
        # The av server keeps its token and keys in this folder and makes it the same way (core.state_dir):
        # whichever of the two makes it, it is the owner's alone.
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with path.open("a") as out:
            out.write("\t".join((time.strftime(STAMP), *fields)) + "\n")
    except OSError:
        pass


def _say(text: str) -> None:
    """Tell the person one line: on stderr when the output is a terminal. A run a link handler started shows
    its output to no one, so there it is a notification, and stderr where none could be shown."""
    notify = () if _terminal() else NOTIFY.get(machine.kind(), ())
    if not notify or launchers._run([*notify, text], launchers.TIMEOUT)[0]:
        print(f"av-attach: {text}", file=sys.stderr)


def _refused(refusal: attach.Refusal) -> int:
    _say(f"the link is refused ({refusal.field}): {refusal.said}")
    _log("refused", "-", refusal.field, refusal.said)
    return 2


def _nothing(run: Run, why: str) -> int:
    """Say why nothing ran for a link that was accepted, and log that nothing did."""
    _say(why)
    run.log("-")
    return 1


def _override() -> str:
    """The terminal ~/.config/av/attach.json names, or "". A file and not an environment variable: a link
    handler the browser starts inherits no shell environment. No file, or one that holds no such word, is
    no override."""
    try:
        held = json.loads((Path.home() / ".config" / "av" / "attach.json").read_text())
    except (OSError, ValueError):
        return ""
    named = held.get("terminal") if isinstance(held, dict) else None
    return named if isinstance(named, str) else ""


def known(asked: attach.Attach, local: bool, alias: str | None = None) -> bool:
    """Whether a link's command may run with no question. On this machine, when its folder is a task's
    worktree: the folder is directly under `.worktrees` and contains a linked-worktree `.git` file.
    `asked` is the
    link as `_judged` hands it over, its folder already resolved: nothing is resolved here, so the path
    judged is the path the command enters. From another
    machine, when its host is one dt remote set up: the alias avlib.attach.command runs ssh under."""
    if not local:
        return bool(attach._alias(asked.host) if alias is None else alias)
    folder = Path(asked.cwd)
    marker = folder / ".git"
    try:
        return folder.parent.name == ".worktrees" and marker.is_file() and marker.read_text().startswith("gitdir:")
    except OSError:
        return False


def _judged(
    asked: attach.Attach, local: bool, alias: str | None = None
) -> tuple[attach.Attach, bool, tuple[int, int] | None] | attach.Refusal:
    """The link as it runs, and whether it is known. On this machine its folder is resolved here, once:
    every symlink and `..` followed, so the path that comes back holds neither, and that path is the one
    `known` judges, the command enters and the question shows. A shell's `cd` cancels `name/..` in the text
    before it follows a symlink, so a folder left as the link spelled it could be judged in one place and
    entered in another. A folder that does not resolve, is not a directory or cannot be opened is
    refused. The folder of a link for another machine is on the server and is not resolved here.

    The resolved target is checked under the link's folder rules too. The command then passes that path as an
    argv word, so it cannot be reinterpreted by a shell between judgment and launch."""
    if not local:
        return asked, known(asked, local, alias), None
    try:
        there = dataclasses.replace(asked, cwd=os.path.realpath(asked.cwd, strict=True))
    except OSError:
        return attach.Refusal("cwd", "it could not be inspected")
    if misread := attach._misread(there.cwd):
        return attach.Refusal("cwd", misread)
    try:
        there.cwd.encode("utf-8", errors="strict")
    except UnicodeEncodeError:
        return attach.Refusal("cwd", "it is not UTF-8")
    try:
        before = os.stat(there.cwd)
        fd = os.open(there.cwd, os.O_RDONLY | os.O_DIRECTORY)
        try:
            held = os.fstat(fd)
        finally:
            os.close(fd)
    except OSError:
        return attach.Refusal("cwd", "it could not be inspected")
    if (before.st_dev, before.st_ino) != (held.st_dev, held.st_ino):
        return attach.Refusal("cwd", "it changed while being inspected")
    identity = (held.st_dev, held.st_ino)
    return there, known(there, local, alias), identity


def _plain(text: str) -> str:
    """`text` with each character a terminal does not draw as itself written as its escape, so nothing in a
    folder's name can change how the question reads."""
    return "".join(char if char.isprintable() else char.encode("unicode_escape").decode() for char in text)


def _typed(command: list[str]) -> str:
    """`command` as one would type it: a word that needs quotes in double ones where they hold it as it is,
    else as shlex quotes it."""
    def word(text: str) -> str:
        if text == shlex.quote(text):
            return text
        return shlex.quote(text) if set(text) & set('"$`\\!') else f'"{text}"'

    return " ".join(word(text) for text in command)


def _question(asked: attach.Attach, command: list[str], local: bool) -> tuple[str, str, str]:
    """The lines shown before a link that is not known runs: why it is asked about, its folder or its host,
    and the exact command."""
    typed = "  command  " + _plain(_typed(command))
    if local:
        why = "av-attach: a link asks to run a command in a folder that is no worktree under a .worktrees directory."
        return why, "  folder   " + _plain(asked.cwd), typed
    why = "av-attach: a link asks to run a command on a host dt remote has not set up."
    return why, "  host     " + asked.host, typed


def _agreed(question: tuple[str, str, str]) -> bool:
    """Show the question on this terminal and read the answer: only `y` is a yes."""
    print(*question, sep="\n")
    try:
        return input(PROMPT).strip() == "y"
    except (EOFError, KeyboardInterrupt):
        return False


def _asking(run: Run, question: tuple[str, str, str]) -> list[str]:
    """What a window runs to ask first: ASK, with what it shows, what it logs and the command as its arguments.
    The fields of the `declined` line are four words, and ASK writes the tabs between them."""
    declined = (run.where, "declined", run.harness, run.session)
    return ["sh", "-c", ASK, "av-attach", *question, PROMPT, STAMP, *declined, str(_logged()), *run.command]


def _here(run: Run) -> int:
    """Run the command in this terminal, after a yes when the link is not known."""
    if run.question and not _agreed(run.question):
        run.log("declined")
        return 1
    run.log("here")  # before the command: nothing follows a replace that worked
    try:
        _replace(run.command)
    except OSError as e:
        _say(f"{run.command[0]} could not be started: {e.strerror or e}")
        return 1
    return 0


def _window(run: Run) -> int:
    """Open a new window of this machine's terminal on the command; for a link that is not known, on the
    script that asks first."""
    launcher, skipped = launchers.pick(machine.kind(), _override())
    if skipped:
        print(f"av-attach: {skipped}", file=sys.stderr)
    binary = launcher.found() if launcher else None
    if launcher is None or binary is None:
        return _nothing(run, "no terminal av-attach can open a window of is installed on this machine")
    why = launcher.open(binary, _asking(run, run.question) if run.question else run.command)
    if why:
        return _nothing(run, why)
    run.log(launcher.name)
    return 0


def main(argv: list[str]) -> int:
    window = argv[:1] == [machine.WINDOW]
    if len(argv) != 1 + window:
        return _refused(USAGE)
    asked = attach.parse(argv[-1])
    if isinstance(asked, attach.Refusal):
        return _refused(asked)
    try:
        own = attach.machine_id()
    except OSError as e:
        _say(f"this machine's id could not be read or made: {e}")
        return 1
    local = asked.machine == own
    alias = None if local else attach._alias(asked.host)
    judged = _judged(asked, local, alias)
    if isinstance(judged, attach.Refusal):
        return _refused(judged)
    asked, sure, folder_identity = judged  # every later step reads the folder that was judged
    command = attach.command(asked, own, alias, folder_identity)
    if isinstance(command, attach.Refusal):
        return _refused(command)
    where = "local" if local else f"remote {asked.host}"
    question = None if sure else _question(asked, command, local)
    run = Run(command, where, asked.harness, asked.session[:8], question)
    return _window(run) if window or not _terminal() else _here(run)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
