#!/usr/bin/env python3
"""tmux status bar drawn like the WezTerm tab bar: one pill per tab, agent badges on the right.

  bar.py tab SOCKET WINDOW_ID ACTIVE STAMP     one tab pill
  bar.py right SOCKET SESSION_ID STAMP         badges, else the clock

STAMP is any text that changes with the state (tmux reruns a #() job when its command changes),
so a new agent status redraws at once instead of on the next status interval.
Ported from wezterm/lib/agent_status.lua (format-tab-title, status_summary), which the native
setup still uses; a change to the tab rules lands in both.
"""
import os
import subprocess
import sys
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


def label(command, path, title):
    """`<agent> · repo@branch · task`, like the WezTerm tab label."""
    agent = agent_name(command, title)
    repo = project_label(path, budget=0.3) if path else ""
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


def tab(socket, window, active):
    info = tmux(socket, "display-message", "-p", "-t", window, SEP.join(
        ["#{window_index}", "#{window_name}", "#{automatic-rename}", "#{synchronize-panes}", "#{window_panes}"]))
    rows = tmux(socket, "list-panes", "-t", window, "-F", SEP.join(
        ["#{pane_active}", "#{@bootstrap_agent}", "#{pane_current_command}", "#{pane_current_path}", "#{pane_title}"]))
    return render_tab(info.rstrip("\n").split(SEP), [row.split(SEP) for row in rows.splitlines()], active == "1")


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
    return (f"#[bg={BAR},fg={bg}]{CAP_L}#[bg={bg},fg={fg}] {underline[0]}{index}{underline[1]}"
            f"{esc(': ' + flag + title + count)} #[bg={BAR},fg={bg}]{CAP_R}#[default]")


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
    if mode == "tab":
        print(tab(sys.argv[2], sys.argv[3], sys.argv[4]), end="")
    elif mode == "right":
        print(right(sys.argv[2], sys.argv[3]), end="")


if __name__ == "__main__":
    try:
        main()
    except (OSError, IndexError, ValueError, subprocess.SubprocessError) as error:
        # A broken bar must say why rather than go blank.
        print(f"bar: {error}"[:60], end="")
