#!/usr/bin/env python3
"""tmux status job that keeps each tab's repo@branch label where the tab formats read it.

  bar.py labels SOCKET SESSION_ID

Everything the bar draws is a plain tmux format (the @bar_ options in tmux.conf); this job prints
nothing. tmux reruns it, async, on the tick and on any redraw in a later second than its last run,
so a tab action or a cd still relabels within a few seconds.
Ported from wezterm/lib/agent_status.lua (format-tab-title), which the native setup still uses.
"""
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "wsl"))
from project_label import clean, repo_label  # noqa: E402

SEP = "\x1f"
# One budget for the whole run: a slow path (a network mount, a git fallback) must not hold up the
# rest, and a tab whose label missed it keeps the one it has.
LABEL_BUDGET = 1


def tmux(socket, *args):
    return subprocess.run(["tmux", "-S", socket, *args], capture_output=True, text=True,
                          timeout=2, check=True).stdout


LABEL_ROW = SEP.join(["#{window_active}", "#{pane_id}", "#{pane_current_path}", "#{@bar_label_path}",
                      "#{@bar_label}", "#{@bar_session_path}", "#{@bar_session_label}"])


def label_updates(rows, label_of):
    """tmux set-option commands for every label a tab shows wrong; none when all are current.

    label_of returns None for a path it ran out of time on; those tabs are left as they are.
    Only changes are written: a write redraws the bar, which can rerun this job."""
    # A directory name with a newline splits its row; that tab keeps the plain folder name.
    tabs = [fields for fields in (row.split(SEP) for row in rows.splitlines())
            if len(fields) == 7 and fields[2]]
    current = {fields[2] for fields in tabs if fields[0] == "1"}
    found = {}
    for path in sorted({fields[2] for fields in tabs}, key=lambda path: path not in current):
        label = label_of(path)
        if label is not None:
            found[path] = clean(label)
    commands = []
    session = next(((fields[5], fields[6]) for fields in tabs), ("", ""))
    for active, pane, path, _, _, session_path, session_label in tabs:
        if active == "1" and path in found and (session_path, session_label) != (path, found[path]):
            session = (path, found[path])
            commands += [["set-option", "-t", pane, "@bar_session_label", found[path]],
                         ["set-option", "-t", pane, "@bar_session_path", path]]
    for _, pane, path, pane_path, pane_label, _, _ in tabs:
        if path not in found:
            continue
        # What the tab format shows: the pane's own label, else the session's, for this path.
        shown = pane_label if pane_path == path else session[1] if session[0] == path else None
        if shown != found[path]:
            commands += [["set-option", "-p", "-t", pane, "@bar_label", found[path]],
                         ["set-option", "-p", "-t", pane, "@bar_label_path", path]]
    return commands


def labels(socket, session):
    deadline = time.monotonic() + LABEL_BUDGET

    def label_of(path):
        try:
            return repo_label(path, deadline)
        except subprocess.TimeoutExpired:
            return None

    try:
        # One call each: tmux splits an argv word ending in ";", and a path can end in one.
        for command in label_updates(tmux(socket, "list-windows", "-t", session, "-F", LABEL_ROW), label_of):
            tmux(socket, *command)
    except subprocess.CalledProcessError:
        pass  # a tab closed mid-run; the next run relabels


def main():
    if sys.argv[1] == "labels":
        labels(sys.argv[2], sys.argv[3])


if __name__ == "__main__":
    try:
        main()
    except (OSError, IndexError, ValueError, subprocess.SubprocessError) as error:
        # A broken job must say why rather than fail silently.
        print(f"bar: {error}"[:60], end="")
