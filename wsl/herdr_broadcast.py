"""Typing broadcast for Herdr, which has no synchronize-panes: a popup reads raw keys and relays them.

Text goes to each pane as is, named keys through pane.send_keys and pastes through pane.send_input,
so Herdr encodes keys and bracketed paste for each target's own terminal modes.
"""
import codecs
import os
import re
import select
import termios
import tty

PASTE, PASTE_END = "\x1b[200~", "\x1b[201~"
PREFIX, QUIT = "\x02", "\x1d"
KEYS = {"\r": "Enter", "\t": "Tab", "\x7f": "Backspace", "\x00": "ctrl+space", "\x1b[Z": "shift+Tab",
        "\x1b[A": "Up", "\x1b[B": "Down", "\x1b[C": "Right", "\x1b[D": "Left"}
MODIFIERS = {"2": "shift+", "3": "alt+", "4": "alt+shift+", "5": "ctrl+", "6": "ctrl+shift+", "7": "ctrl+alt+",
             "8": "ctrl+alt+shift+"}
SEQUENCE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|O.|[^\[O])", re.S)
PARTIAL = re.compile(r"\x1b(?:\[[0-?]*[ -/]*|O)?\Z")


def token(data, i, final):
    """The key at data[i] as (raw, key name or None), or None while its escape sequence is incomplete."""
    char = data[i]
    if char != "\x1b":
        if char in KEYS:
            return char, KEYS[char]
        return char, "ctrl+" + chr(ord(char) + 96) if "\x01" <= char <= "\x1a" else None
    match = SEQUENCE.match(data, i)
    if not match:
        if not final:
            return None
        rest = data[i:]
        return rest, "Esc" if rest == "\x1b" else None
    raw = match.group()
    modified = re.fullmatch(r"\x1b\[1;([2-8])([ABCD])", raw)
    if modified:
        return raw, MODIFIERS[modified[1]] + KEYS["\x1b[" + modified[2]]
    return raw, KEYS.get(raw)


def parse(data, final=False):
    """Split tty input into events; the incomplete tail comes back to be read again with more input."""
    events, i = [], 0

    def add(kind, value):
        if events and events[-1][0] == kind and kind in {"text", "keys"}:
            events[-1] = (kind, events[-1][1] + value)
        else:
            events.append((kind, value))

    while i < len(data):
        if data.startswith(PASTE, i):
            end = data.find(PASTE_END, i)
            if end < 0:
                break
            add("paste", data[i + len(PASTE):end])
            i = end + len(PASTE_END)
        elif PASTE.startswith(data[i:]) and not final:
            break
        elif data[i] == QUIT:
            add("exit", None)
            return events, ""
        elif data[i] == PREFIX:
            # Herdr hands the prefix to an open popup, so the broadcast chord itself arrives here and ends it.
            if i + 1 == len(data):
                break
            if data[i + 1] == "B":
                add("exit", None)
                return events, ""
            if data[i + 1] == PREFIX:
                add("keys", ["ctrl+b"])
                i += 2
                continue
            chord = token(data, i + 1, final)
            if chord is None:
                break
            add("ignored", PREFIX + chord[0])
            i += 1 + len(chord[0])
        else:
            if PARTIAL.match(data, i) and not final:
                break
            raw, key = token(data, i, final)
            add("keys", [key]) if key else add("text", raw)
            i += len(raw)
    return events, data[i:]


def identity(pane):
    return pane["pane_id"], pane["terminal_id"], pane["tab_id"]


def pin(client):
    origin = client.current()
    tab = client.env.get("HERDR_ACTIVE_TAB_ID") or origin["tab_id"]
    if tab != origin["tab_id"]:
        raise ValueError("Herdr tab changed before broadcast started")
    return {pane["pane_id"]: identity(pane) for pane in client.call("pane.list")["panes"] if pane["tab_id"] == tab}


def forward(client, pinned, events):
    """Send events to every pinned pane still in place; return the panes that rejected some input."""
    live = {pane["pane_id"]: identity(pane) for pane in client.call("pane.list")["panes"]}
    for pane in [pane for pane, pinned_identity in pinned.items() if live.get(pane) != pinned_identity]:
        del pinned[pane]
    methods = {"text": ("pane.send_text", "text"), "keys": ("pane.send_keys", "keys"),
               "paste": ("pane.send_input", "text")}
    rejected = []
    for kind, value in events:
        if kind not in methods:
            continue
        method, field = methods[kind]
        for pane in list(pinned):
            try:
                client.call(method, pane_id=pane, **{field: value})
            except ValueError as error:
                if "pane_not_found" in str(error):
                    del pinned[pane]
                elif "pane_send_failed" in str(error):
                    rejected.append(pane)
                else:
                    raise
    return rejected


def echo(kind, value):
    if kind == "text":
        return "".join(char if char.isprintable() else "^" + chr((ord(char) + 64) % 128) for char in value)
    if kind == "keys":
        return "".join({"Enter": "\r\n", "Backspace": "\b \b"}.get(key, f"<{key}>") for key in value)
    if kind == "paste":
        return f"[pasted {len(value)} characters]"
    return "[prefix chord ignored while broadcasting]" if kind == "ignored" else ""


def broadcast(client, fd=0, write=None):
    write = write or (lambda data: os.write(1, data))
    pinned = pin(client)
    saved = termios.tcgetattr(fd)
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    try:
        tty.setraw(fd)
        tab = next(iter(pinned.values()))[2]
        write(f"\x1b[?2004hBroadcasting to {len(pinned)} panes in tab {tab}. "
              "Ctrl-] or the broadcast chord ends.\r\n".encode())
        buffer = ""
        while True:
            # A lone Esc only becomes the Esc key once no sequence follows; a paste or prefix waits.
            wait = .05 if buffer and not buffer.startswith((PREFIX, PASTE)) else None
            if select.select([fd], [], [], wait)[0]:
                try:
                    data = os.read(fd, 65536)
                except OSError:
                    return
                if not data:
                    return
                events, buffer = parse(buffer + decoder.decode(data))
            else:
                events, buffer = parse(buffer, final=True)
            count = len(pinned)
            rejected = forward(client, pinned, events)
            write("".join(echo(*event) for event in events).encode())
            for pane in rejected:
                write(f"\r\n[{pane} rejected that input]\r\n".encode())
            if not pinned:
                write(b"\r\nno panes left to broadcast to\r\n")
                return
            if len(pinned) != count:
                write(f"\r\n[now {len(pinned)} panes]\r\n".encode())
            if ("exit", None) in events:
                return
    finally:
        write(b"\x1b[?2004l")
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)
