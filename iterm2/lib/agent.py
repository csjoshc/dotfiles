# Pure helpers for the iTerm2 AutoLaunch daemon and tests.
# No iterm2 import: AutoLaunch has the API, tests do not.

import re
import shlex
import sys

# Orange needs you, red crashed or failed, green finished. Same values as wezterm/lib/agent_status.lua
# (tab fills) and lib/notify-wezterm.sh (pane tints).
KIND_BG = {"waiting": "#f5a142", "error": "#f38ba8", "done": "#a6e3a1"}
KIND_TINT = {"waiting": "#4a3524", "error": "#4a2430", "done": "#24392a"}
KIND_TINT_LIGHT = {"waiting": "#f8e0c8", "error": "#f6d3dc", "done": "#d6eed3"}
KIND_LABEL = {"waiting": "Waiting", "error": "Failed", "done": "Done"}
# Most urgent first: jump order and the tab-wide summary follow it.
KINDS = ("waiting", "error", "done")
NOTIFY = {"waiting": "Agent is waiting", "error": "Agent failed", "done": "Agent finished"}
NOTIFY_MAX_AGE_SECONDS = 30
FAN_MIN_COLS = 75
FAN_MIN_ROWS = 22
FAN_MAX_ROWS = 2
FAN_MAX_PANES = 8
TREEHOUSE = "/opt/homebrew/bin/treehouse"
SOCK_NAME = "agent-notify.sock"

def hex_rgb(value):
    h = value.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def parse_status(value):
    if not value or not isinstance(value, str):
        return None
    kind, sep, rest = value.partition(":")
    if kind not in KINDS or not sep:
        return None
    try:
        return kind, int(rest)
    except ValueError:
        return None


def unseen(status, session_id, focused_id, seen):
    parsed = parse_status(status)
    if not parsed:
        return None
    if session_id == focused_id or seen.get(session_id) == status:
        return None
    return parsed


def pick_next_agent(rows, focused_id):
    # rows: iterable of {id, status, seen}
    best = None
    for row in rows:
        parsed = unseen(row.get("status"), row["id"], focused_id, row.get("seen") or {})
        if not parsed:
            continue
        kind, ts = parsed
        rank = KINDS.index(kind)
        if best is None or rank < best[0] or (rank == best[0] and ts < best[1]):
            best = (rank, ts, row["id"])
    return None if best is None else best[2]


def fan_grid(cols, viewport_rows):
    c = max(1, cols // FAN_MIN_COLS)
    r = max(1, min(FAN_MAX_ROWS, viewport_rows // FAN_MIN_ROWS))
    while c * r > FAN_MAX_PANES and c > 1:
        c -= 1
    return c, r


def session_id_from_env(value):
    if not value:
        return None
    if ":" in value:
        return value.split(":", 1)[1] or value
    return value


def encode_event(verb, session, ts):
    return {"verb": verb, "session": session, "ts": int(ts)}


def decode_event(payload):
    if not isinstance(payload, dict):
        return None
    verb = payload.get("verb")
    session = payload.get("session")
    if verb not in KINDS + ("clear",) or not session:
        return None
    try:
        ts = int(payload.get("ts") or 0)
    except (TypeError, ValueError):
        ts = 0
    return encode_event(verb, session, ts)


def status_osc(kind):
    if kind in KIND_BG:
        return f"\033]21337;status={KIND_LABEL[kind]};indicator={KIND_BG[kind]};status-color={KIND_BG[kind]}\a"
    return "\033]21337;status=;indicator=;status-color=\a"


def tint_osc(kind, mode="dark"):
    tints = KIND_TINT_LIGHT if mode == "light" else KIND_TINT
    if kind in tints:
        return f"\033]11;{tints[kind]}\a"
    return "\033]111\a"


def attention_osc(kind):
    # Finished work can wait; a prompt or a failure bounces the dock icon once.
    if kind in ("waiting", "error"):
        return "\033]1337;RequestAttention=once\a"
    if kind == "clear":
        return "\033]1337;RequestAttention=no\a"
    return ""


def export_dir(cwd, home, git_root):
    if git_root:
        return git_root.rstrip("/") + "/.agent-local/handoff"
    return home.rstrip("/") + "/.agent-local/handoff"


SHELLS = {"zsh", "bash", "sh", "fish", "dash", "ksh", "tcsh", "csh", "login"}


def relaunch_argv(argv):
    # argv of the program to start again in a clone, or None for a bare shell.
    if not argv:
        return None
    program = argv[0].rsplit("/", 1)[-1].lstrip("-")
    if program in SHELLS:
        return None
    return list(argv)


def parse_procargs2(buf):
    # sysctl KERN_PROCARGS2 layout: int argc, exec path, NUL padding, argv strings, environment.
    if len(buf) < 4:
        return None
    argc = int.from_bytes(buf[:4], sys.byteorder, signed=True)
    rest = buf[4:]
    end = rest.find(b"\0")
    if argc <= 0 or end < 0:
        return None
    rest = rest[end:].lstrip(b"\0")
    parts = rest.split(b"\0")
    if len(parts) <= argc:
        return None
    return [p.decode("utf-8", "replace") for p in parts[:argc]]


def clone_script(path, argv, notice, shell="zsh"):
    # zsh, not iTerm2's command parser, reads this, so any argv survives quoting exactly.
    lines = ["rm -f -- " + shlex.quote(path)]
    if notice:
        lines.append("printf '%s\\n' " + shlex.quote("bootstrap: " + notice))
    if argv:
        lines.append(shlex.join(argv))
    lines.append("exec " + shell)
    return "\n".join(lines) + "\n"


_SAFE_PATH = re.compile(r"^[A-Za-z0-9_./-]+$")


def split_command(script_path):
    # iTerm2 splits Command with its own quote and backslash rules; keep it to safe characters.
    if not _SAFE_PATH.match(script_path):
        raise ValueError(f"unsafe script path: {script_path!r}")
    return f"/bin/zsh -ic 'source {script_path}'"


def tab_summary(rows):
    # rows: (agent_status, agent_seen) per session; the tab shows its most urgent unseen status.
    kinds = set()
    for status, seen in rows:
        parsed = parse_status(status)
        if parsed and status != seen:
            kinds.add(parsed[0])
    return next((kind for kind in KINDS if kind in kinds), None)
