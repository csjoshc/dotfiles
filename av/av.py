#!/usr/bin/env python3
"""av — agent view: markdown and HTML pages that talk back to a running agent session.

Rendered docs and agent-written pages are served on a local pages origin whose signed
page ids are capabilities for one thread each; the API origin takes a bearer token.
See .agent-local/plan/av.md for the design and what was deliberately left out of ah.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import shlex
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from hashlib import sha256
from pathlib import Path
from typing import NoReturn

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from avlib import (  # noqa: E402
    core,
    harness,
    render,
    server,
)
from avlib import rex_api as rex  # noqa: E402


def die(msg: str) -> NoReturn:
    print(f"av: {msg}", file=sys.stderr)
    raise SystemExit(1)


def api_get(path: str) -> dict:
    req = urllib.request.Request(
        f"http://{core.HOST}:{core.api_port()}{path}", headers={"Authorization": f"Bearer {core.token()}"}
    )
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def api_post(path: str, body: dict) -> dict:
    req = urllib.request.Request(
        f"http://{core.HOST}:{core.api_port()}{path}",
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {core.token()}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def _pid() -> int | None:
    try:
        return int(os.environ["CLAUDE_PID"])
    except (KeyError, ValueError):
        return None


def session_env() -> dict:
    """The agent session this command runs in. Claude and opencode export a session id to
    the commands they spawn; Devin and omp export none, so the harness process above this
    one stands in: its hook or extension reported that pid with the session."""
    found = {"harness": None, "session_id": None, "rex_block": rex.block(), "pid": _pid()}
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        # A launcher's profile: the server has no other way to learn where this session's inbox is.
        found["config_dir"] = os.environ["CLAUDE_CONFIG_DIR"]
    for name, var in (("claude", "CLAUDE_CODE_SESSION_ID"), ("opencode", "OPENCODE_SESSION_ID")):
        if os.environ.get(var):
            return {**found, "harness": name, "session_id": os.environ[var]}
    process = harness_process()
    return {**found, "harness": process[0], "pid": process[1]} if process else found


def harness_process() -> tuple[str, int] | None:
    """The nearest Devin or omp process above this command, as (harness, pid)."""
    ps = subprocess.run(["ps", "-Ao", "pid=,ppid=,comm="], capture_output=True, text=True)
    table = {}
    for line in ps.stdout.splitlines():
        child, parent, comm = line.split(None, 2)
        table[int(child)] = (int(parent), os.path.basename(comm))
    pid = os.getppid()
    while pid in table:
        above, name = table[pid]
        if name in ("devin", "omp"):
            return name, pid
        pid = above
    return None


def open_url(url: str) -> None:
    """Foreground for a person at a shell, background for an agent's spawn."""
    subprocess.run(["open", url] if sys.stdin.isatty() else ["open", "-g", url], check=False)


def pick_agent(block: str) -> str:
    data = api_get(f"/api/agents?block={urllib.parse.quote(block)}")
    sessions = data["sessions"]
    if not sys.stdin.isatty():
        ids = ", ".join(s["id"] for s in sessions)
        die(f"several agents in this pane ({ids}); pass --agent <id>")
    for i, s in enumerate(sessions, 1):
        print(f"{i}. {s['id']}  {s.get('cwd') or ''}")
    choice = input("agent # ")
    try:
        return sessions[int(choice) - 1]["id"]
    except (ValueError, IndexError):
        die("no such choice")


def show(path: Path, agent: str | None) -> dict:
    body = {"path": str(path), **session_env(), "agent": agent}
    result = api_post("/api/show", body)
    if result.get("error") == "ambiguous" and body.get("rex_block"):
        body["agent"] = pick_agent(body["rex_block"])
        result = api_post("/api/show", body)
    if result.get("error"):
        die(str(result["error"]))
    return result


def pane_lock(path: Path) -> Path:
    """The lock a file's reading pane holds while it is open: one per file, like a thread's journal."""
    locks = core.state_dir() / "panes"
    locks.mkdir(mode=0o700, exist_ok=True)
    return locks / (sha256(str(path).encode()).hexdigest() + ".lock")


def hold_pane(lock: Path) -> int:
    """Take the lock on an fd that survives exec. The kernel drops it when the process holding
    the fd ends, however it ends, so a closed pane never leaves an "open" behind."""
    fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_SH)
    os.set_inheritable(fd, True)
    return fd


def pane_open(lock: Path) -> bool:
    # Panes share the lock, so taking it exclusively fails while any of them is alive.
    try:
        fd = os.open(lock, os.O_RDWR)
    except FileNotFoundError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(fd)
    return False


def open_surface(path: Path, args: argparse.Namespace, program: str, target: str | None = None) -> None:
    """Bind the file to this session, print its page URL, and show it: in a pane beside this
    one, or in the browser for `--in tab` and when no pane can be opened. The pane is for
    reading; comments go through the page, which `--in tab` opens. `target` is what the
    pane's program is given, the page URL when omitted. A file whose pane is still open
    gets no second one."""
    server.ensure()
    result = show(path, args.agent)
    url = result["url"] + ("?chat=off" if not args.chat else "")
    # stdout is the URL and nothing else: flushed before the pane starts, and side-pane's
    # own status line goes to stderr, or a redirected stdout gets it first.
    print(url, flush=True)
    if args.place == "split":
        lock = pane_lock(path)
        if pane_open(lock):
            print(f"av: {path.name} is already open in a pane", file=sys.stderr)
            return
        if not shutil.which(program.split()[0]):
            print(f"av: {program.split()[0]} is not installed; opening the page in the browser", file=sys.stderr)
        else:
            side_pane = HERE.parent / "skills" / "shared" / "scripts" / "side-pane.sh"
            # `exec` makes the renderer the pane's process: quitting it closes the pane rather
            # than leaving the shell side-pane would otherwise hold open. A terminal browser
            # can't run the page's comment script, so it gets the page without the chat panel.
            # `av pane` goes first: it takes the file's pane lock, then becomes the renderer.
            shown = shlex.quote(target or result["url"] + "?chat=off")
            held = f"{shlex.quote(str(HERE / 'av.py'))} pane {shlex.quote(str(lock))}"
            pane = subprocess.run([str(side_pane), "run", f"exec {held} {program} {shown}"], stdout=sys.stderr)
            if pane.returncode == 0:
                return
            print("av: no pane could be opened here; opening the page in the browser", file=sys.stderr)
    open_url(url)


def cmd_doc(args: argparse.Namespace) -> None:
    path = Path(args.file).resolve()
    if not path.is_file():
        die(f"no such file: {path}")
    place = args.place
    if place == "here":
        os.execvp("glow", ["glow", "--tui", str(path)])
    if place == "float":
        blk = rex.block() or die("--in float: not running in Rex")
        sess = rex.session() or die("--in float: not running in Rex")
        rex.float_over(sess, blk, path.name, ["glow", "--tui", str(path)])
        return
    open_surface(path, args, "glow --tui", str(path))


def cmd_page(args: argparse.Namespace) -> None:
    target = args.file
    if target.startswith(("http://", "https://")):
        print(target)
        open_url(target)
        return
    path = Path(target).resolve()
    if not path.is_file():
        die(f"no such file: {path}")
    if render.kind_of(path) != "page":
        die(f"{path} isn't HTML; use av doc")
    open_surface(path, args, "cha")


def cmd_pane(args: argparse.Namespace) -> None:
    """What a reading pane runs: mark the file's pane open, then become its renderer."""
    if not args.program:
        die("pane: no program to run")
    hold_pane(Path(args.lock))
    os.execvp(args.program[0], args.program)


def cmd_send(args: argparse.Namespace) -> None:
    if args.text is not None:
        text = args.text
    elif args.text_file:
        text = Path(args.text_file).read_text()
    else:
        text = sys.stdin.read()
    if not text.strip():
        die("empty message")
    server.ensure()
    body = {"text": text, "agent": args.agent}
    if args.file:
        body["file"] = str(Path(args.file).resolve())
        if args.selection:
            body["selection"] = args.selection
        if args.lines:
            body["lines"] = args.lines
    else:
        body["block"] = rex.block() or die("no --file and not running in Rex")
    result = api_post("/api/send", body)
    if not result.get("agentConnected"):
        print("av: no reachable agent; the request is held", file=sys.stderr)


def cmd_respond(args: argparse.Namespace) -> None:
    text = args.text if args.text is not None else (Path(args.text_file).read_text() if args.text_file else None)
    path = str(Path(args.file).resolve())
    server.ensure()
    api_post("/api/respond", {"path": path, "phase": args.phase, "ids": args.ids, "text": text})


def cmd_pending(args: argparse.Namespace) -> None:
    path = str(Path(args.file).resolve())
    server.ensure()
    for req in api_get(f"/api/pending?path={urllib.parse.quote(path)}")["requests"]:
        print(json.dumps(req))


def cmd_hook(args: argparse.Namespace) -> None:
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return
    devin = bool(os.environ.get("DEVIN_PROJECT_DIR"))
    # Devin can load Claude's hooks from ~/.claude/settings.json; its own entry reports it.
    if devin and args.harness == "claude":
        return
    event = payload.get("hook_event_name", "")
    process = harness_process() if devin else None
    try:
        server.ensure()
        result = api_post(
            "/api/hook",
            {
                "event": event,
                "harness": args.harness,
                "session_id": payload.get("session_id", ""),
                # Devin's payload names neither: its project dir and process stand in.
                "cwd": payload.get("cwd") or os.environ.get("DEVIN_PROJECT_DIR"),
                "pid": payload.get("pid") or _pid() or (process and process[1]),
                "rex_block": rex.block(),
                "socket": payload.get("socket"),
                "config_dir": os.environ.get("CLAUDE_CONFIG_DIR"),
            },
        )
        text = "\n".join(result.get("notices") or [])
        if text and event == "Stop":
            # A blocked stop is how a harness with no inbox reads requests filed mid-turn.
            print(json.dumps({"decision": "block", "reason": text}))
        elif text:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}))
    except Exception:
        pass  # a hook never breaks the session


def cmd_server(args: argparse.Namespace) -> None:
    if args.action == "run":
        (core.state_dir() / "server.pid").write_text(str(os.getpid()))
        server.serve()
        return
    if args.action == "status":
        print("running" if server.healthy() else "stopped")
        return
    if args.action == "stop":
        pidfile = core.state_dir() / "server.pid"
        try:
            os.kill(int(pidfile.read_text().strip()), 15)
            pidfile.unlink(missing_ok=True)
            print("stopped")
        except (OSError, ValueError) as e:
            die(f"stop: {e}")
        return
    die("server: action must be run, status, or stop")


def main() -> None:
    parser = argparse.ArgumentParser(prog="av", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    doc = sub.add_parser("doc", help="render a markdown file")
    doc.add_argument("file")
    doc.add_argument("--in", dest="place", choices=["tab", "split", "float", "here"], default="split")
    doc.add_argument("--no-chat", dest="chat", action="store_false")
    doc.add_argument("--agent")
    doc.set_defaults(fn=cmd_doc)

    page = sub.add_parser("page", help="open an HTML file or URL")
    page.add_argument("file")
    page.add_argument("--in", dest="place", choices=["tab", "split"], default="split")
    page.add_argument("--no-chat", dest="chat", action="store_false")
    page.add_argument("--agent")
    page.set_defaults(fn=cmd_page)

    pane = sub.add_parser("pane", help="what a reading pane runs (started by doc and page)")
    pane.add_argument("lock")
    pane.add_argument("program", nargs=argparse.REMAINDER)
    pane.set_defaults(fn=cmd_pane)

    msg = sub.add_parser("message")
    msub = msg.add_subparsers(dest="action", required=True)
    send = msub.add_parser("send")
    send.add_argument("--file")
    send.add_argument("--text")
    send.add_argument("--text-file")
    send.add_argument("--lines")
    send.add_argument("--selection")
    send.add_argument("--agent")
    send.set_defaults(fn=cmd_send)
    resp = msub.add_parser("respond")
    resp.add_argument("file")
    resp.add_argument("phase", choices=["start", "progress", "reply", "done", "needs-reply", "error"])
    resp.add_argument("ids", nargs="*")
    resp.add_argument("--text")
    resp.add_argument("--text-file")
    resp.set_defaults(fn=cmd_respond)
    pend = msub.add_parser("pending")
    pend.add_argument("file")
    pend.set_defaults(fn=cmd_pending)

    hook = sub.add_parser("hook")
    hsub = hook.add_subparsers(dest="kind", required=True)
    agent = hsub.add_parser("agent")
    # The default keeps the hook line already in Claude's settings valid: argparse exits 2
    # on a bad flag, and exit 2 from a prompt hook blocks the prompt.
    agent.add_argument("--harness", choices=harness.NAMES, default="claude")
    agent.set_defaults(fn=cmd_hook)

    srv = sub.add_parser("server")
    srv.add_argument("action", choices=["run", "status", "stop"])
    srv.set_defaults(fn=cmd_server)

    args = parser.parse_args()
    try:
        args.fn(args)
    except urllib.error.URLError as e:
        die(f"server unreachable: {e}")
    except RuntimeError as e:
        die(str(e))


if __name__ == "__main__":
    main()
