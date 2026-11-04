#!/usr/bin/env python3
"""tmux status bar drawn like the WezTerm tab bar: one pill per tab, agent badges on the right.

  bar.py tabs (ACTIVE FACTS...)...             every tab pill, one job for the whole bar
  bar.py right SOCKET SESSION_ID STAMP         badges, else the clock

The tabs job gets every fact of every window on its command line (each prefixed with x so an empty
one keeps its place), so it never calls back into tmux, and a changed fact is a new command that
redraws at once. One job, not one per tab: under load each spawn costs 50-300 ms, so a tab switch
that reran N jobs took half a second to settle.
STAMP is any text that changes with the state (tmux reruns a #() job when its command changes),
so a new agent status redraws at once instead of on the next status interval.
Ported from wezterm/lib/agent_status.lua (format-tab-title, status_summary), which the native
setup still uses; a change to the tab rules lands in both.
"""
import hashlib
import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "wsl"))
from project_label import project_label  # noqa: E402

BAR = "#181825"
ACTIVE = ("#89b4fa", "#11111b")
INACTIVE = ("#45475a", "#a6adc8")
KIND_BG = {"waiting": "#f5a142", "error": "#f38ba8", "done": "#a6e3a1"}
STATUS_FG = "#11111b"
CONTEXT_FG = "#6c7086"
KINDS = ("waiting", "error", "done")
ICON = {"waiting": "", "error": "", "done": ""}
BADGE = {"waiting": "waiting", "error": "failed", "done": "done"}
SIGNAL = ""
CAP_L, CAP_R = "", ""
MAX_WIDTH = 32
AGENT_LABEL = {"claude": "✻", "codex": "codex", "opencode": "opencode", "omp": "omp"}
SHELLS = {"zsh", "bash", "sh", "fish", "-zsh", "-bash"}
SEP = "\x1f"


def tmux(socket, *args):
    return subprocess.run(["tmux", "-S", socket, *args], capture_output=True, text=True,
                          timeout=2, check=True).stdout


def plain(title):
    i = 0
    while i < len(title) and (ord(title[i]) > 127 or title[i].isspace()):
        i += 1
    return title[i:]


def agent_name(command, title):
    if command in AGENT_LABEL:
        return command
    # Claude Code leads its title with a star, a braille spinner or a geometric state glyph.
    if title[:1] and (0x2700 <= ord(title[0]) <= 0x27BF or 0x2800 <= ord(title[0]) <= 0x28FF
                      or 0x25A0 <= ord(title[0]) <= 0x25FF) or "claude" in title.lower():
        return "claude"
    lower = title.lower()
    if lower.startswith("opencode") or lower.startswith("oc |"):
        return "opencode"
    if lower.startswith("omp"):
        return "omp"
    return None


def task_summary(title):
    text = plain(title)
    for prefix in ("oc |", "omp |"):
        if text.lower().startswith(prefix):
            text = text[len(prefix):].lstrip()
    return "" if text.lower() in {"claude code", "claude", "codex", "opencode"} else text


LABEL_TTL = 3


def cached_label(path):
    """project_label costs two git calls; tabs switched to within a few seconds reuse the answer.

    The cache lives in a private per-user directory; it is skipped if that is not ours."""
    try:
        root = os.path.join(tempfile.gettempdir(), f"bar-label-{os.getuid()}")
        os.makedirs(root, mode=0o700, exist_ok=True)
        info = os.lstat(root)
        if not os.path.isdir(root) or os.path.islink(root) or info.st_uid != os.getuid():
            return project_label(path, budget=0.3)
        entry = os.path.join(root, hashlib.sha1(path.encode()).hexdigest())
        try:
            if time.time() - os.stat(entry).st_mtime < LABEL_TTL:
                with open(entry, encoding="utf-8") as handle:
                    return handle.read()
        except OSError:
            pass
        found = project_label(path, budget=0.3)
        scratch = f"{entry}.{os.getpid()}"
        with open(scratch, "w", encoding="utf-8") as handle:
            handle.write(found)
        os.replace(scratch, entry)
        return found
    except OSError:
        return project_label(path, budget=0.3)


def label(command, path, title):
    """`<agent> · repo@branch · task`, like the WezTerm tab label."""
    agent = agent_name(command, title)
    repo = cached_label(path) if path else ""
    is_repo = "@" in repo
    shown = plain(title)
    parts = []
    if agent:
        parts.append(AGENT_LABEL[agent])
    elif shown and shown not in SHELLS and shown != os.uname().nodename and shown != command:
        parts.append(shown)
    if is_repo:
        parts.append(repo)
    elif agent and path:
        parts.append(os.path.basename(path.rstrip("/")) or path)
    if agent:
        summary = task_summary(title)
        if summary:
            parts.append(summary)
    if not parts:
        return os.path.basename(path.rstrip("/")) or command
    return " · ".join(parts)


def counts(statuses):
    return {kind: sum(1 for s in statuses if s == kind) for kind in KINDS}


def top(found):
    return next((kind for kind in KINDS if found[kind]), None)


def esc(text):
    return text.replace("#", "##")


def tab(active, index, name, automatic, synced, panes, command, path, title, statuses):
    """Facts arrive x-prefixed from window-status-format; statuses is one `status.` word per pane."""
    states = statuses[1:].split(".")[:-1] or [""]
    # Only the active pane's command, path and title matter, so they ride on the first row.
    rows = [["1" if i == 0 else "0", state, command[1:] if i == 0 else "", path[1:] if i == 0 else "",
             title[1:] if i == 0 else ""] for i, state in enumerate(states)]
    return render_tab([index[1:], name[1:], automatic[1:], synced[1:], panes[1:]], rows, active == "1")


TAB_WORDS = 10


def tabs(*words):
    """One pill per window: each is the ten words `tab` takes."""
    return "".join(tab(*words[i:i + TAB_WORDS]) for i in range(0, len(words) - TAB_WORDS + 1, TAB_WORDS))


def render_tab(info, rows, active, label_of=label):
    """One pill from tmux facts; pure, so the WezTerm tab rules can be tested without tmux."""
    index, name, automatic, synced, panes = info
    statuses, pane = [], None
    for is_active, status, command, path, title in rows:
        statuses.append(status)
        if is_active == "1":
            pane = (command, path, title)
    bg, fg = ACTIVE if active else INACTIVE
    flag = SIGNAL + " " if synced == "1" else ""
    found = counts(statuses)
    kind = top(found)
    if kind:
        n = found[kind]
        flag += ICON[kind] + (str(n) if n > 1 else "") + " "
        bg, fg = KIND_BG[kind], STATUS_FG
    # A name set with rename-window (Cmd+Shift+L) wins over the running program.
    title = name if automatic == "0" or not pane else label_of(*pane)
    count = f" \u00b7{panes}" if int(panes) > 1 else ""
    fixed = 4 + len(index + ": " + flag)
    if fixed + len(count) >= MAX_WIDTH:
        count = ""
    room = MAX_WIDTH - fixed - len(count)
    if len(title) > room:
        title = title[:max(0, room - 1)] + "\u2026"
    underline = ("#[underscore]", "#[nounderscore]") if active else ("", "")
    # The pills ride in status-left, so tmux sees one StatusLeft click target. A window range makes
    # the stock MouseDown1Status binding select the tab.
    return (f"#[range=window|{index}]#[bg={BAR},fg={bg}]{CAP_L}#[bg={bg},fg={fg}] {underline[0]}{index}{underline[1]}"
            f"{esc(': ' + flag + title + count)} #[bg={BAR},fg={bg}]{CAP_R}#[default]#[norange]")


def right(socket, session):
    rows = tmux(socket, "list-panes", "-s", "-t", session, "-F", "#{@bootstrap_agent}")
    synced = tmux(socket, "display-message", "-p", "-t", session, "#{synchronize-panes}").strip()
    return render_right(rows.split(), synced == "1", time.strftime("%H:%M"))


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
    mode = sys.argv[1]
    if mode == "tabs":
        print(tabs(*sys.argv[2:]), end="")
    elif mode == "right":
        print(right(sys.argv[2], sys.argv[3]), end="")


if __name__ == "__main__":
    try:
        main()
    except (OSError, IndexError, ValueError, subprocess.SubprocessError) as error:
        # A broken bar must say why rather than go blank.
        print(f"bar: {error}"[:60], end="")
