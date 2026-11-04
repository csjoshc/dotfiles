#!/usr/bin/env python3
"""tmux status bar right side drawn like the WezTerm tab bar: agent badges, else the clock.

  bar.py right SOCKET SESSION_ID STAMP         badges, else the clock; refreshes tab labels

The tab pills are plain tmux formats (the @bar_ options in tmux.conf), so drawing a tab waits on
nothing. This job stores each tab's repo@branch label where those formats read it; tmux reruns it,
async, on the tick and on any redraw a second after its last run, so a tab action still spawns it.
STAMP is any text that changes with the state (tmux reruns a #() job when its command changes),
so a new agent status redraws at once instead of on the next status interval.
Ported from wezterm/lib/agent_status.lua (status_summary), which the native setup still uses.
"""
import hashlib
import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "wsl"))
from project_label import clean, project_label  # noqa: E402

KIND_BG = {"waiting": "#f5a142", "error": "#f38ba8", "done": "#a6e3a1"}
STATUS_FG = "#11111b"
CONTEXT_FG = "#6c7086"
KINDS = ("waiting", "error", "done")
BADGE = {"waiting": "waiting", "error": "failed", "done": "done"}
SEP = "\x1f"


def tmux(socket, *args):
    return subprocess.run(["tmux", "-S", socket, *args], capture_output=True, text=True,
                          timeout=2, check=True).stdout


# Just under status-interval: each tick refreshes, reruns from tab actions between ticks reuse it.
LABEL_TTL = 4
# Seconds for both git calls; this job is off the tab path, so a loaded machine can take its time.
LABEL_BUDGET = 1


def cached_label(path):
    """project_label costs two git calls; tabs switched to within a few seconds reuse the answer.

    The cache lives in a private per-user directory; it is skipped if that is not ours."""
    try:
        root = os.path.join(tempfile.gettempdir(), f"bar-label-{os.getuid()}")
        os.makedirs(root, mode=0o700, exist_ok=True)
        info = os.lstat(root)
        if not os.path.isdir(root) or os.path.islink(root) or info.st_uid != os.getuid():
            return project_label(path, budget=LABEL_BUDGET)
        entry = os.path.join(root, hashlib.sha1(path.encode()).hexdigest())
        try:
            if time.time() - os.stat(entry).st_mtime < LABEL_TTL:
                with open(entry, encoding="utf-8") as handle:
                    return handle.read()
        except OSError:
            pass
        found = project_label(path, budget=LABEL_BUDGET)
        scratch = f"{entry}.{os.getpid()}"
        with open(scratch, "w", encoding="utf-8") as handle:
            handle.write(found)
        os.replace(scratch, entry)
        return found
    except OSError:
        return project_label(path, budget=LABEL_BUDGET)


LABEL_ROW = SEP.join(["#{window_active}", "#{pane_id}", "#{pane_current_path}", "#{@bar_label_path}",
                      "#{@bar_label}", "#{@bar_session_path}", "#{@bar_session_label}"])


def label_updates(rows, label_of=cached_label):
    """tmux set-option commands for every label a tab shows wrong; none when all are current.

    Only changes are written: a write redraws the bar, which can rerun this job."""
    # A directory name with a newline splits its row; that tab keeps the plain folder name.
    tabs = [fields for fields in (row.split(SEP) for row in rows.splitlines())
            if len(fields) == 7 and fields[2]]
    found = {path: clean(label_of(path)) for path in {fields[2] for fields in tabs}}
    commands = []
    session = next(((fields[5], fields[6]) for fields in tabs), ("", ""))
    for active, pane, path, _, _, session_path, session_label in tabs:
        if active == "1" and (session_path, session_label) != (path, found[path]):
            session = (path, found[path])
            commands += [["set-option", "-t", pane, "@bar_session_label", found[path]],
                         ["set-option", "-t", pane, "@bar_session_path", path]]
    for _, pane, path, pane_path, pane_label, _, _ in tabs:
        # What the tab format shows: the pane's own label, else the session's, for this path.
        shown = pane_label if pane_path == path else session[1] if session[0] == path else None
        if shown != found[path]:
            commands += [["set-option", "-p", "-t", pane, "@bar_label", found[path]],
                         ["set-option", "-p", "-t", pane, "@bar_label_path", path]]
    return commands


def refresh_labels(socket, session):
    # One call each: tmux splits an argv word ending in ";", and a path can end in one.
    for command in label_updates(tmux(socket, "list-windows", "-t", session, "-F", LABEL_ROW)):
        tmux(socket, *command)


def right(socket, session):
    try:
        refresh_labels(socket, session)
    except subprocess.CalledProcessError:
        pass  # a tab closed while git ran; the badges still draw and the next run relabels
    rows = tmux(socket, "list-panes", "-s", "-t", session, "-F", "#{@bootstrap_agent}")
    synced = tmux(socket, "display-message", "-p", "-t", session, "#{synchronize-panes}").strip()
    return render_right(rows.split(), synced == "1", time.strftime("%H:%M"))


def counts(statuses):
    return {kind: sum(1 for s in statuses if s == kind) for kind in KINDS}


def top(found):
    return next((kind for kind in KINDS if found[kind]), None)


def render_right(statuses, synced, clock):
    """Broadcast badge, then one badge per kind (status_summary); the clock only when calm."""
    found = counts(statuses)
    out = ""
    if synced:
        out += f"#[bg={KIND_BG['error']},fg={STATUS_FG},bold] \u25cf BROADCAST #[default] "
    for kind in KINDS:
        if found[kind]:
            out += f"#[bg={KIND_BG[kind]},fg={STATUS_FG},bold] {found[kind]} {BADGE[kind]} #[default] "
    if not top(found):
        out += f"#[fg={CONTEXT_FG}]{clock} "
    return out


def main():
    if sys.argv[1] == "right":
        print(right(sys.argv[2], sys.argv[3]), end="")


if __name__ == "__main__":
    try:
        main()
    except (OSError, IndexError, ValueError, subprocess.SubprocessError) as error:
        # A broken bar must say why rather than go blank.
        print(f"bar: {error}"[:60], end="")
