#!/usr/bin/env python3
"""av - agent view: markdown docs, HTML pages and running web apps that talk back to a running agent session.

Each opens in av's own page, the shell, under a signed page id that is a capability for one
thread. A rendered doc is in its shell; an agent-written HTML page, or an app running on a loopback
port, is in a frame on another origin, so only the shell can file a request. An app's thread belongs
to the project it was opened from, and is named by the app's URL. The API origin takes a bearer token.
See .agent-local/plan/av.md for the design and what was deliberately left out of ah.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, NoReturn

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import runtime  # noqa: E402
from avlib import core, deliver, diff, harness, pages, passkey, proxy, render, tasks, threads, transport, views  # noqa: E402
from avlib import rex_api as rex  # noqa: E402
from avlib.board import inputs, live, paths, repos  # noqa: E402


def die(msg: str) -> NoReturn:
    print(f"av: {msg}", file=sys.stderr)
    raise SystemExit(1)


def _read(e: urllib.error.HTTPError) -> dict:
    """The refusal an error status carries, {done: false, said}, read as the answer. Any other error status
    (a 500, a 401) is raised again with its body, for main or `av tb` to tell, so no command takes it for
    an answer and succeeds."""
    raw = e.read()
    try:
        answer = json.loads(raw)
    except ValueError:
        answer = None
    if isinstance(answer, dict) and answer.get("done") is False:
        return answer
    raise urllib.error.HTTPError(e.url, e.code, e.reason, e.headers, io.BytesIO(raw)) from None


def api_get(path: str) -> dict:
    req = urllib.request.Request(
        f"http://{core.HOST}:{core.api_port()}{path}", headers={"Authorization": f"Bearer {core.token()}"}
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        # A refusal answers 4xx in the one shape, {done: false, said}: read it as the answer.
        return _read(e)


def api_post(path: str, body: dict, timeout: float = 5) -> dict:
    req = urllib.request.Request(
        f"http://{core.HOST}:{core.api_port()}{path}",
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {core.token()}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return _read(e)


def checked(result: dict) -> dict:
    """The API's answer, or die with the sentence its refusal, in the one shape, said."""
    if result.get("done") is False:
        die(result.get("said") or "the server refused")
    return result


def healthy() -> bool:
    req = urllib.request.Request(
        f"http://{core.HOST}:{core.api_port()}/health", headers={"Authorization": f"Bearer {core.token()}"}
    )
    try:
        with urllib.request.urlopen(req, timeout=1.5) as r:
            return r.status == 200
    except OSError:
        return False


def running_version() -> str | None:
    """The version the serving server answers, or None when nothing answers."""
    req = urllib.request.Request(
        f"http://{core.HOST}:{core.api_port()}/health", headers={"Authorization": f"Bearer {core.token()}"}
    )
    try:
        with urllib.request.urlopen(req, timeout=1.5) as r:
            return json.loads(r.read()).get("version")
    except (OSError, ValueError):
        return None


def ensure() -> None:
    """Start the server when it isn't answering; hooks and CLI both call this. launchd starts it where it
    supervises this machine's server, and a detached process otherwise: one starter either way."""
    if healthy():
        return
    if os.environ.get("CODEX_SANDBOX") or os.environ.get("CODEX_SANDBOX_NETWORK_DISABLED"):
        # Codex's sandbox blocks loopback and writes outside the workspace, so a running server
        # looks stopped and starting one fails with a line about a log the agent cannot read.
        raise RuntimeError("Codex's sandbox blocks the loopback port av talks to; run av outside the sandbox "
                           '(sandbox_permissions "require_escalated", prefix_rule ["av"] so the user is asked once)')
    log = core.state_dir() / "server.log"
    if runtime.supervised():
        why = runtime.kickstart()
        if why:
            raise RuntimeError(f"av server did not start: {why}; see {log}")
        await_health(log)
    else:
        # Only the spawn path needs the server module: importing it here keeps every CLI
        # command that ensures nothing from loading the listeners and their routes.
        from avlib import server

        with server.starting() as waited:
            if waited and healthy():
                return
            # On av's runtime venv when it is there: the server checks a merge's passkey with
            # cryptography, which the interpreter running this command (a hook's, maybe Apple's 3.9)
            # need not have.
            with log.open("a") as out:
                subprocess.Popen(
                    [runtime.interpreter(), str(HERE / "av.py"), "server", "run"],
                    stdout=out,
                    stderr=out,
                    stdin=subprocess.DEVNULL,
                    start_new_session=True,
                    env=core.scrub_session_env(dict(os.environ)),
                )
            # Waited for inside the start lock: a second ensure() then finds it answering, not stopped.
            await_health(log)


def await_health(log: Path) -> None:
    """Wait for the server to answer, or say where its start was logged."""
    for _ in range(30):
        if healthy():
            return
        time.sleep(0.1)
    raise RuntimeError(f"av server did not start; see {log}")


def _warn_venv() -> None:
    """Say on stderr what the server's venv lacks. A board run is where the server starts, and it runs on
    that interpreter only when it is there (a merge's passkey needs its cryptography)."""
    gap = runtime.venv_gap()
    if gap:
        print(f"av: {gap}: run dt up av-runtime", file=sys.stderr)


def _pid() -> int | None:
    try:
        return int(os.environ["CLAUDE_PID"])
    except (KeyError, ValueError):
        return None


def session_env() -> dict:
    """The agent session this command runs in. Claude, Codex and opencode export a session id to
    the commands they spawn; Freebuff and omp export none, so the harness process above this one
    stands in: its template or extension reported that pid with the session."""
    found = {"harness": None, "session_id": None, "rex_block": rex.block(), "pid": _pid()}
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        # A launcher's profile: the server has no other way to learn where this session's inbox is.
        found["config_dir"] = os.environ["CLAUDE_CONFIG_DIR"]
    for name, var in (("claude", "CLAUDE_CODE_SESSION_ID"), ("opencode", "OPENCODE_SESSION_ID")):
        if os.environ.get(var):
            return {**found, "harness": name, "session_id": os.environ[var]}
    if os.environ.get("CODEX_THREAD_ID"):
        # The thread's queue is in its own CODEX_HOME; a Claude profile in the environment says nothing of it.
        found.pop("config_dir", None)
        if os.environ.get("CODEX_HOME"):
            found["config_dir"] = os.environ["CODEX_HOME"]
        return {**found, "harness": "codex", "session_id": os.environ["CODEX_THREAD_ID"]}
    process = harness_process()
    if not process:
        return found
    name, pid = process
    # The id its own hook reports, so opening a page binds the session the hook will deliver to.
    return {**found, "harness": name, "session_id": harness.session_id(name, pid, None), "pid": pid}


def harness_process() -> tuple[str, int] | None:
    """The Freebuff or omp process this command belongs to, as (harness, pid). omp's is the nearest one
    above it. Freebuff's is the outermost before a different harness: every command it runs is a
    freebuff process of its own, and only the process the session started lasts from turn to turn, so
    the nearest one would name a different session at every call."""
    try:
        ps = subprocess.run(["ps", "-Ao", "pid=,ppid=,comm="], capture_output=True, text=True, errors="replace", timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    table = {}
    for line in ps.stdout.splitlines():
        parts = line.split(None, 2)
        if len(parts) != 3:  # a line ps cut short is no process of the table
            continue
        child, parent, comm = parts
        table[int(child)] = (int(parent), os.path.basename(comm))
    pid = os.getppid()
    outermost = None
    while pid in table:
        above, name = table[pid]
        if name == "omp":
            return outermost or (name, pid)
        if name == "freebuff":
            outermost = ("freebuff", pid)
        pid = above
    return outermost


# Windows' own opener, on a WSL PATH. It exits 1 even when it opened the page, so its status says nothing.
EXPLORER = "explorer.exe"


def on_wsl() -> bool:
    """Whether this is WSL, read from the kernel release as lib/host_platform.py reads it."""
    if sys.platform != "linux":
        return False
    release = os.uname().release.casefold()
    return "microsoft" in release or "wsl" in release


def browser() -> list[str] | None:
    """The command that hands a URL to this machine's browser, or None where there is none. WSL goes
    through wslview, or explorer.exe where wslu is not installed, so the page lands in the Windows
    browser rather than in a window WSL cannot show."""
    if sys.platform == "darwin":
        return ["open"] if sys.stdin.isatty() else ["open", "-g"]
    found = shutil.which("wslview") or (shutil.which(EXPLORER) if on_wsl() else None)
    if found:
        return [found]
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        return ["xdg-open"]
    return None


def open_url(url: str) -> bool:
    """Foreground for a person at a shell, background for an agent's spawn. A machine with no browser
    keeps its one job: stdout carried the URL already, so say on stderr why nothing opened."""
    command = browser()
    if command is None:
        print(f"av: no browser on this machine; open {url} yourself", file=sys.stderr)
        return False
    try:
        result = subprocess.run([*command, url], check=False)
    except OSError as e:
        print(f"av: no browser on this machine; open {url} yourself ({e.strerror or e})", file=sys.stderr)
        return False
    failed = result.returncode != 0 and Path(command[0]).name != EXPLORER
    if failed:
        print(f"av: browser opener exited {result.returncode}; open the URL yourself", file=sys.stderr)
    return not failed


def pick_agent(block: str) -> str:
    data = checked(api_get(f"/api/agents?block={urllib.parse.quote(block)}"))
    sessions = data["sessions"]
    if not sys.stdin.isatty():
        ids = ", ".join(s["id"] for s in sessions)
        die(f"several agents in this pane ({ids}); pass --agent <id>")
    for i, s in enumerate(sessions, 1):
        print(f"{i}. {s['id']}  {s.get('cwd') or ''}")
    try:
        choice = input("agent # ")
    except EOFError:  # the terminal closed its input: no choice, not a traceback
        die("no such choice")
    try:
        n = int(choice)
    except ValueError:
        die("no such choice")
    if not 1 <= n <= len(sessions):
        die("no such choice")
    return sessions[n - 1]["id"]


def show(path: Path, agent: str | None) -> dict:
    return bind({"path": str(path)}, agent)


def bind(named: dict[str, str], agent: str | None) -> dict:
    """Open a page for what `named` names as the API takes it, a file or an app, bound to this session:
    what the API answers."""
    body = {**named, **session_env(), "agent": agent}
    result = api_post("/api/show", body)
    if result.get("error") == "ambiguous" and body.get("rex_block"):
        body["agent"] = pick_agent(body["rex_block"])
        result = api_post("/api/show", body)
    if result.get("done") is False or result.get("error"):
        die(result.get("said") or str(result["error"]))
    return result


# What `--in` takes. `tab` is the browser page; the other three opened reading panes, which are
# gone. They still parse, so an old command line fails with one line that says what to run
# rather than with argparse's usage text.
PLACES = ["tab", "split", "float", "here"]


def refuse_pane(place: str) -> None:
    if place != "tab":
        die(f"--in {place} was removed; --in tab (or no flag) opens the browser page")


def open_surface(path: Path, args: argparse.Namespace) -> None:
    """Bind the file to this session, print its page URL, then open it in the browser."""
    ensure()
    open_shell(show(path, args.agent), args)


def tunnel_command() -> str | None:
    """The exact command the browser machine runs to reach both page ports: the same two the
    board's pages load from, and no third. None when av runs on that machine."""
    who = core.remote_host()
    if who is None:
        return None
    forwards = " ".join(f"-L {core.HOST}:{port}:{core.HOST}:{port}" for port in (core.page_port(), core.content_port()))
    # ExitOnForwardFailure: a busy local port fails the tunnel instead of leaving it half open.
    return f"ssh -N -o ExitOnForwardFailure=yes {forwards} {shlex.quote(who)}"


def open_shell(shown: dict, args: argparse.Namespace, fragment: str = "") -> None:
    """Print the URL of a page the API opened, then open it in the browser. `fragment` rides at the
    end of the URL: the page's own filters are read from it."""
    url = shown["url"]
    if not args.chat:
        # An app's URL already says where its frame opens.
        url += ("&" if "?" in url else "?") + "chat=off"
    url += fragment
    # stdout is the URL and nothing else, flushed so a reader has it before the browser starts.
    print(url, flush=True)
    tunnel = tunnel_command()
    if tunnel:
        print(f"av: from the browser machine, run: {tunnel}", file=sys.stderr)
    if not open_url(url) and not tunnel:
        print("av: for remote access, use an SSH tunnel on the browser machine before opening this URL",
              file=sys.stderr)


def git_top() -> str | None:
    """The top level of the git checkout the caller's directory is in, if it is in one."""
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return top.stdout.strip() if top.returncode == 0 else None


def app_named(url: str) -> dict[str, str]:
    """An app as the API takes it: its URL, and the project the caller is in. The project is the git
    top level of the caller's directory, or else that directory; the server starts no git."""
    return {"url": url, "project": git_top() or os.getcwd()}


# Why a URL the admission rule refuses (proxy.upstream_origin) opens without comments.
NOT_AN_APP = "comments need http:// on localhost, 127.x.x.x or [::1], at a port that is not av's own"


def open_app(url: str, args: argparse.Namespace) -> None:
    """`av page <url>`: an app av can show opens in the shell, with comments. Any other URL opens as the
    browser shows it, with one line that says why."""
    # The admission rule reads the URL and contacts nothing; only an app it admits is asked for its page.
    upstream = proxy.upstream_origin(url, core.ports())
    why = transport.probe(url, upstream) if upstream else NOT_AN_APP
    if why:
        print(url, flush=True)
        print(f"av: {url} opens without comments: {why}", file=sys.stderr)
        open_url(url)
        return
    ensure()
    open_shell(bind(app_named(url), args.agent), args)


def cmd_doc(args: argparse.Namespace) -> None:
    refuse_pane(args.place)
    path = Path(args.file).resolve()
    if not path.is_file():
        die(f"no such file: {path}")
    open_surface(path, args)


def cmd_page(args: argparse.Namespace) -> None:
    refuse_pane(args.place)
    target = args.file
    if target.startswith(("http://", "https://")):
        return open_app(target, args)
    path = Path(target).resolve()
    if not path.is_file():
        die(f"no such file: {path}")
    if render.kind_of(path) != "page":
        die(f"{path} isn't HTML; use av doc")
    open_surface(path, args)


def cmd_diff(args: argparse.Namespace) -> None:
    """`git diff <args>` from this directory, written as a page under the repo's .agent-local/av/."""
    refuse_pane(args.place)
    root = Path(git_top() or die("not inside a git repository"))
    shown = " ".join(args.git_args)
    branch = subprocess.run(["git", "branch", "--show-current"], capture_output=True, text=True).stdout.strip()
    # Untracked files are the working tree's, so a diff of the index (--staged) does not show them.
    before_dash = args.git_args[: args.git_args.index("--")] if "--" in args.git_args else args.git_args
    staged = any(a in ("--staged", "--cached") for a in before_dash)
    request = diff.Request(
        worktree=Path.cwd(),
        root=root,
        page=diff.page_path(root, args.git_args),
        title=f"git diff {shown}".rstrip(),
        subject=f"{root.name} on {branch or 'a detached HEAD'}",
        git_args=tuple(args.git_args),
        untracked=not staged,
    )
    try:
        made = diff.build(request)
    except diff.Error as e:
        die(str(e))
    if not made.files:
        die(f"no changes for git diff {shown}".rstrip())
    # The file, for `av message respond`; stdout stays the page URL alone.
    print(f"av: diff page {made.page}", file=sys.stderr)
    if args.open:
        open_surface(made.page, args)


def cmd_board(args: argparse.Namespace) -> None:
    """The repo's beads issues as a live page; a detached `--watch` loop keeps it current."""
    if args.watch:
        live.watch(Path(args.watch))
        return
    refuse_pane(args.place)
    if shutil.which("bd") is None:
        die("bd not found; brew install beads")
    if args.all:
        if args.action:
            die(f"board {args.action} is of one repo; run it without --all")
        return open_hub(args)
    root = Path(git_top() or die("not inside a git repository"))
    if args.action == "sweep":
        # A report on stdout: no page, no watcher, and no fix is run. All it makes is the directory an
        # export it hands over is written to (board.collect).
        got = inputs.collect(root) or die(f"no beads database under {root} (bd init)")
        found = got[1]["findings"]
        if args.json:
            print(json.dumps(found, indent=2))
        else:
            for f in found:
                print(f"{f['bead'] or '-'}\t{f['rule']}\t{f['command'] or '-'}")
        return
    path = live.refresh(root)
    if path is None:
        die(f"no beads database under {root} (bd init)")
    live.ensure_watcher(root)
    # The file, for `av message respond`; stdout stays the page URL alone.
    print(f"av: board page {path}", file=sys.stderr)
    _warn_venv()
    ensure()
    # The page id the board's page row is opened under is the repo's key on the one board: what
    # board.json, a post and a `#repo=` filter name it by.
    repo = show(path, args.agent)["id"].rpartition(".")[0]
    hub = paths.hub_path()
    if not hub.exists():
        # The hub's file is the one board's subject, a one-line record.
        repos.write_hub()
    # Its page too, for `av message respond`.
    print(f"av: hub page {hub}", file=sys.stderr)
    open_shell(show(hub, args.agent), args, f"#repo={repo}")


def open_hub(args: argparse.Namespace) -> None:
    """`av board --all`: the one board, whole, over every repo whose board is among av's pages. Its
    subject is the hub's file, a one-line record (`board.write_hub`); the client reads each repo from
    `board.json`. The page is kept at one address, so a link or a per-repo board's redirect lands on
    the same page."""
    if not repos.registered():
        die("no board is registered with av; run av board in a repo first")
    path = repos.write_hub()
    # The file, for `av message respond`; stdout stays the page URL alone.
    print(f"av: hub page {path}", file=sys.stderr)
    _warn_venv()
    ensure()
    open_shell(show(path, args.agent), args)


def cmd_send(args: argparse.Namespace) -> None:
    if args.text is not None:
        text = args.text
    elif args.text_file:
        text = Path(args.text_file).read_text()
    else:
        text = sys.stdin.read()
    if not text.strip():
        die("empty message")
    ensure()
    body = {"text": text, "agent": args.agent}
    if args.file:
        body["file"] = str(Path(args.file).resolve())
        if args.selection:
            body["selection"] = args.selection
        if args.lines:
            body["lines"] = args.lines
    else:
        body["block"] = rex.block() or die("no --file and not running in Rex")
    if not checked(api_post("/api/send", body)).get("agentConnected"):
        print("av: no reachable agent; the request is held", file=sys.stderr)


def thread_named(target: str) -> dict[str, str]:
    """The thread `respond` and `pending` name, as the API takes it: an app's by a URL, for the project
    the caller is in, or else a file's by its path."""
    return app_named(target) if target.startswith("http://") else {"path": str(Path(target).resolve())}


def cmd_respond(args: argparse.Namespace) -> None:
    text = args.text if args.text is not None else (Path(args.text_file).read_text() if args.text_file else None)
    ensure()
    checked(api_post("/api/respond", {**thread_named(args.file), "phase": args.phase, "ids": args.ids, "text": text}))


def cmd_pending(args: argparse.Namespace) -> None:
    ensure()
    for req in checked(api_get(f"/api/pending?{urllib.parse.urlencode(thread_named(args.file))}"))["requests"]:
        print(json.dumps(req))


def thought_answer(source: str, svg: str | None, lines: str | None = None, prefix: str | None = None) -> dict:
    """The answer `av thought` posts: the JSON object in the file `source`, or on standard input for `-`.
    The text of the file `svg` becomes its sketch, a drawing; an answer has one sketch, so one that has
    its own is the caller's mistake. `lines` and `prefix` place its quote, when given: the lines a block
    names, and the text that stood before it."""
    try:
        answer = json.loads(sys.stdin.read() if source == "-" else Path(source).read_text())
        drawing = None if svg is None else Path(svg).read_text()
    except (OSError, ValueError) as e:
        die(f"the answer cannot be read: {e}")
    if not isinstance(answer, dict):
        die("the answer must be a JSON object")
    if drawing is not None:
        if "sketch" in answer:
            die("the answer has a sketch already, and --svg would be a second one")
        answer["sketch"] = {"kind": "drawing", "svg": drawing}
    if lines is not None:
        answer["lines"] = lines
    if prefix is not None:
        answer["prefix"] = prefix
    return answer


def said_result(number: int, result: dict, check: bool) -> bool:
    """One line of a batch's answer: what became of it. False when it was refused."""
    if result.get("ok"):
        print(f"{number}: {'would store in' if check else 'stored in'} thought {result.get('thought')}")
        return True
    print(f"{number}: av: {result.get('said')}", file=sys.stderr)
    return False


def cmd_thought(args: argparse.Namespace) -> None:
    """`av thought`: one act on a riddle note's thoughts, posted to the server, which alone writes them.
    With `--check` on say, the answer is validated and rendered, and nothing is filed."""
    body: dict = {"path": str(Path(args.note).resolve()), "act": args.act}
    if args.act in ("reply", "resolve"):
        body["thought"] = args.thought
    if args.act in ("say", "reply"):
        body["answer"] = thought_answer(args.answer, args.svg, getattr(args, "lines", None), getattr(args, "prefix", None))
    if getattr(args, "request", None) is not None:
        body["request"] = args.request
    if getattr(args, "check", False):
        # The answer is checked as it would be sent, with the request a say names beside it.
        body = {"path": body["path"], "act": "check", "answers": [body["answer"]], **({"request": body["request"]} if "request" in body else {})}
    ensure()
    answered = checked(api_post("/api/thought", body))
    if not answered.get("ok"):
        die(answered["said"])  # a refusal: nothing was written, and its sentence says why
    if args.act == "show":
        print(json.dumps(answered))
    elif body["act"] == "check":
        if not said_result(1, answered["results"][0], check=True):
            raise SystemExit(1)
    elif answered.get("already"):
        print("already stored")
    else:
        stored = f"stored in thought {answered.get('thought')}"
        line = {"say": stored, "reply": "stored", "none": "noted", "resolve": "resolved"}[args.act]
        if answered.get("resolved"):
            line += f"; resolved {', '.join(map(str, answered['resolved']))}"
        print(line)


def answer_line(number: int, line: str) -> tuple[int, dict | None, str]:
    """One JSONL line as (its number, the answer, why not). A batch holds answer objects, so a
    scalar line is no answer, as one that is no JSON is none."""
    try:
        answer = json.loads(line)
    except (ValueError, RecursionError) as e:
        return number, None, f"the answer is not JSON: {e}"
    if not isinstance(answer, dict):
        return number, None, "the answer must be a JSON object"
    return number, answer, ""


def cmd_thought_many(args: argparse.Namespace) -> None:
    """`av thought say-many`: a batch of answers, one JSONL line each, filed in one call.

    Lines that are not JSON are answered here, one by one; the rest are sent together, and each is
    answered with what became of it. `--check` validates and renders them instead of filing them.
    """
    try:
        text = sys.stdin.read() if args.answers == "-" else Path(args.answers).read_text()
    except (OSError, ValueError) as e:
        die(f"the answers cannot be read: {e}")
    entries: list[tuple[int, dict | None, str]] = []
    for number, line in enumerate(text.splitlines(), 1):
        if line.strip():
            entries.append(answer_line(number, line))
    sent = [answer for _, answer, wrong in entries if not wrong]
    if not sent:
        for number, _, wrong in entries:
            print(f"{number}: av: {wrong}", file=sys.stderr)
        raise SystemExit(1)
    ensure()
    act = "check" if args.check else "say-many"
    answered = checked(api_post("/api/thought", {"path": str(Path(args.note).resolve()), "act": act, "answers": sent}, timeout=60))
    results = iter(answered.get("results") or [])
    ok = True
    for number, _, wrong in entries:
        if wrong:
            print(f"{number}: av: {wrong}", file=sys.stderr)
            ok = False
        else:
            ok = said_result(number, next(results, {"ok": False, "said": "no answer came for this line"}), args.check) and ok
    if not ok:
        raise SystemExit(1)


def cmd_threads(args: argparse.Namespace) -> None:
    if getattr(args, "action", None) == "revoke":
        if not getattr(args, "page", None):
            die("revoke names the page: av threads revoke <url|id>")
        try:
            print(f"revoked {core.revoke(args.page)}")
        except (core.Refused, OSError) as refused:
            die(str(refused))
        return
    ensure()
    answer = checked(api_get("/api/threads"))
    rows = answer["threads"]
    serving = answer.get("serving", [])
    if len(serving) > 1:
        # A handover left two versions serving: a page of one and its data from the other can disagree.
        print(f"pages are served by {len(serving)} versions ({', '.join(serving)}); reload them before acting")
    if not rows:
        return
    width = max(len(r["subject"]) for r in rows)
    print(f"{'subject':{width}}  agent              pane    held  open  done  last")
    for r in sorted(rows, key=lambda r: r["last"] or "", reverse=True):
        req = r["requests"]
        open_ = req.get("waiting", 0) + req.get("working", 0) + req.get("needs-reply", 0)
        done_ = sum(req.get(status, 0) for status in threads.DONE)
        agent = r["agent"] or "-"
        if r["agent"] and not r["reachable"]:
            agent += " (dead)"
        last = r["last"][5:16].replace("T", " ") if r["last"] else "-"
        print(f"{r['subject']:{width}}  {agent:18}  {r['pane'] or '-':7}  {req.get('held', 0):>4}  {open_:>4}  {done_:>4}  {last}")


def _tb_end(args: argparse.Namespace, code: int, answer: dict) -> NoReturn:
    """End an `av tb` call: under --json the one object on stdout is the server's answer, whatever it
    said — a failure keeping the one shape {"ok", "kind", "said"}, its reason under `said` whatever
    key the server worded it under; otherwise stderr carries the error."""
    if code == 1:
        answer = {"ok": False, "kind": "failure",
                  "said": answer.get("said") or answer.get("error") or "failed"}
    if args.json:
        print(json.dumps(answer))
    else:
        print(f"av: {answer.get('said') or answer.get('error') or 'failed'}", file=sys.stderr)
    raise SystemExit(code)


def _tb_down(e: Exception) -> dict:
    """The failure object an `av tb` call prints when the request failed: the server unreachable, did
    not start, timed out or dropped the connection, an error status whose body is the reason it gave,
    or an answer that is not JSON."""
    if isinstance(e, urllib.error.HTTPError):
        said = e.read().decode(errors="replace").strip() or str(e)
    elif isinstance(e, urllib.error.URLError):
        said = f"server unreachable: {e}"
    else:
        said = str(e)
    return {"ok": False, "kind": "failure", "said": said}


def _tb_projects() -> list[Path]:
    """The checkouts `av tb` reads: the caller's repository, else every repository whose board is
    registered with av."""
    top = git_top()
    return [Path(top)] if top else sorted(repos.registered())


def _tb_agent(agent: dict | None) -> str:
    if not agent:
        return "-"
    who = f"{agent['harness']} {str(agent.get('session') or '')[:8]}".rstrip()
    return f"{who} ({agent['where']})"


def cmd_tb(args: argparse.Namespace) -> None:
    """`av tb` lists the live tasks; `av tb take <id>` binds this session to one."""
    if args.action == "take":
        return _tb_take(args)
    try:
        ensure()
        projects = _tb_projects()
        tasks = []
        for project in projects:
            answer = api_get("/api/tb?" + urllib.parse.urlencode({"project": str(project)}))
            if not answer.get("ok"):
                _tb_end(args, 1, answer)
            tasks += [{**t, "project": str(project)} if len(projects) > 1 else t for t in answer["tasks"]]
    except (OSError, ValueError, RuntimeError) as e:
        _tb_end(args, 1, _tb_down(e))
    if args.json:
        print(json.dumps({"ok": True, "tasks": tasks}))
        return
    for t in tasks:
        print(f"{t['id']}\t{t['state']}\t{_tb_agent(t['agent'])}\t{t['title']}")


def _tb_attach(args: argparse.Namespace) -> None:
    import fcntl

    from avlib.act.handoff import pasted_command, still_handed

    project = Path(args.project).resolve()
    try:
        ready = pasted_command(project, args.id, args.ticket)
        if not ready:
            die("Handoff unavailable. Check the board and retry Copy attach command.")
        worktree, command = ready
        # Be visible to Resume before the final check. Hold the lock throughout the terminal.
        lock = os.open(worktree, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            os.fchdir(lock)
            agents = api_get("/api/tasks?" + urllib.parse.urlencode({"project": str(project)}))
            if args.id in agents or not still_handed(project, args.id, args.ticket):
                die("The session changed. Check the board before attaching.")
            raise SystemExit(subprocess.call(["/bin/sh", "-c", command]))
        finally:
            os.close(lock)
    except (OSError, ValueError, RuntimeError) as error:
        die(f"Cannot attach. Check the board and retry Copy attach command ({error}).")


def _tb_take(args: argparse.Namespace) -> None:
    env = session_env()
    if not env.get("harness") or not env.get("session_id"):
        _tb_end(args, 3, {"ok": False, "kind": "refused", "agent": None,
                          "error": "av tb take binds the agent session it runs in, and this command is not in one"})
    try:
        ensure()
        answer: dict = {"ok": False, "kind": "missing", "error": f"no live task {args.id} is held", "agent": None}
        for project in _tb_projects():
            # This process's own pid, not the session's: its ancestors are the session's whole tree,
            # so the server's worktree check leaves out the shell it runs under, and itself.
            # The 60 s: a take may restore a worktree, whose fetch may take 30.
            answer = api_post("/api/tb/take", {"project": str(project), "bead": args.id, "harness": env["harness"],
                                               "session": env["session_id"], "pid": os.getpid()}, timeout=60)
            if answer.get("kind") != "missing":
                break
    except (OSError, ValueError, RuntimeError) as e:
        _tb_end(args, 1, _tb_down(e))
    if not answer.get("ok"):
        _tb_end(args, {"missing": 4, "refused": 3}.get(str(answer.get("kind")), 1), answer)
    if args.json:
        print(json.dumps(answer))
    else:
        print(answer["worktree"])


def cmd_hook(args: argparse.Namespace) -> None:
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return
    event = payload.get("hook_event_name", "")
    freebuff = args.harness == "freebuff"
    process = harness_process() if freebuff else None
    if freebuff and (process is None or process[0] != "freebuff"):
        # Its root template runs this. With no freebuff process above it there is no session to name, so
        # say so: a held request must not look like a turn with nothing to do.
        print("av: no freebuff process above this hook; requests stay held until one runs it", file=sys.stderr)
        return
    try:
        ensure()
        result = api_post(
            "/api/hook",
            {
                "event": event,
                "harness": args.harness,
                # Freebuff has no session id to give: one process is one session (harness.session_id).
                "session_id": harness.session_id(args.harness, process and process[1], payload.get("session_id")),
                "cwd": payload.get("cwd"),
                "pid": payload.get("pid") or _pid() or (process and process[1]),
                "rex_block": rex.block(),
                "socket": payload.get("socket"),
                "config_dir": os.environ.get("CLAUDE_CONFIG_DIR"),
            },
        )
        text = "\n".join(result.get("notices") or [])
        if text and freebuff:
            # Read by the template's step handler, which has no hook protocol to answer in.
            print(text)
        elif text and event == "Stop":
            # A blocked stop is how a harness with no inbox reads requests filed mid-turn.
            print(json.dumps({"decision": "block", "reason": text}))
        elif text:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}))
    except Exception as e:  # a hook never breaks the session, but one that fails silently cannot be fixed
        print(f"av: hook {args.harness} {event or 'event'} failed: {e!r}", file=sys.stderr)


def _is_av_server(pid: int) -> bool:
    """Whether `pid` is a running `av server run` process, verified via `ps` before signaling it."""
    if pid <= 0:
        return False
    # -ww: without it ps cuts a long path at the terminal's width, so a server started from one is not found.
    ps = subprocess.run(["ps", "-ww", "-o", "args=", "-p", str(pid)], capture_output=True, text=True,
                        errors="replace", timeout=5)
    if ps.returncode != 0:
        return False
    argv = ps.stdout.split()
    if not argv:
        return False
    program, start = os.path.basename(argv[0]), 0
    if program.lower().startswith("python") and len(argv) > 1:  # `python /repo/av/av.py server run`
        program, start = os.path.basename(argv[1]), 1
    # launchd's job runs the server's own entry point (runtime.plist_text): `python -m avlib.server`.
    if program == "-m":
        return argv[start + 1 : start + 2] == ["avlib.server"]
    # The words follow the program itself, never a later argument that merely spells them.
    return program in ("av", "av.py") and argv[start + 1 : start + 3] == ["server", "run"]


def _unlink_pidfile(pidfile: Path, pid: int) -> None:
    """Remove `pidfile` only when it still names `pid`, so a handover peer's pidfile is preserved."""
    try:
        if pidfile.read_text().strip() != str(pid):
            return
    except OSError:
        return
    pidfile.unlink(missing_ok=True)


def _stop_server() -> None:
    """Stop the running av server named in server.pid after verifying the PID belongs to av. Under
    launchd the job goes first, so it does not start the server again the moment it stops."""
    pidfile = core.state_dir() / "server.pid"
    try:
        pid = int(pidfile.read_text().strip())
    except (OSError, ValueError) as e:
        die(f"stop: {e}")
    try:
        running = _is_av_server(pid)
    except (OSError, subprocess.TimeoutExpired) as e:
        die(f"stop: could not verify pid {pid}: {e}")
    if not running:
        _unlink_pidfile(pidfile, pid)
        die(f"stop: pid {pid} is not an av server")
    if runtime.supervised():
        why = runtime.bootout()
        if why:
            die(f"stop: {why}")
    try:
        os.kill(pid, 15)
    except ProcessLookupError:  # the supervisor ended it already
        pass
    except OSError as e:
        die(f"stop: {e}")
    _unlink_pidfile(pidfile, pid)
    print("stopped")


def server_status() -> dict:
    """What `av server status --json` reports: who supervises the server, which process serves, and where
    it keeps what it answers with. Each fact is a field of its own."""
    supervised = runtime.supervised()
    pid = core.read_pid()
    serving = pid if pid is not None and core.pid_alive(pid) else None
    return {
        "supervisor_pid": runtime.job_pid() if supervised else None,
        "serving_pid": serving,
        "owner": "launchd" if supervised else ("spawn" if serving else "none"),
        "version": running_version(),
        "runtime": {"venv": str(runtime.venv()), "missing": runtime.venv_gap()},
        "ports": {"api": core.api_port(), "page": core.page_port(), "content": core.content_port()},
        "state_dir": str(core.state_dir()),
        "log": str(core.state_dir() / "server.log"),
    }


def cmd_server(args: argparse.Namespace) -> None:
    if args.action == "run":
        # Only server run needs the server stack; other commands skip listeners/routes.
        from avlib import server

        # --listening and --ready are what a server that restarts itself gives the next one
        # (avlib/restart.py): its listening sockets, and the pipe it hears on whether this one serves.
        server.serve_command(args.listening, args.ready, supervised=runtime.supervised())
        return
    if args.action == "status":
        if args.json:
            print(json.dumps(server_status()))
        else:
            print("running" if healthy() else "stopped")
        return
    if args.action == "stop":
        _stop_server()
        return
    die("server: action must be run, status, or stop")


def _task_end(code: int, answer: dict, as_json: bool) -> NoReturn:
    """End an `av task` call: under --json the one object on stdout, else the reason on stderr."""
    if as_json:
        print(json.dumps(answer))
    else:
        print(f"av: {answer.get('said') or answer.get('error') or 'failed'}", file=sys.stderr)
    raise SystemExit(code)


def _epic_match(tasks: list[dict], wanted: str) -> tuple[set[str], set[str]]:
    """Resolve `--epic <wanted>` over the whole snapshot: the title keys it names (wanted normalized
    as views builds its epic keys, and the title key of the task with that id) and the ids the filter
    itself takes. An epic's own view names no epic, so its id and its listed title must each take the
    epic as well as its children, whose epic is that title key."""
    keys = {views._key_of(wanted)}
    itself = set()
    for t in tasks:
        if t["id"] == wanted:
            keys.add(views._key_of(t["title"]))
            itself.add(t["id"])
    for t in tasks:
        if t["is_epic"] and views._key_of(t["title"]) in keys:
            itself.add(t["id"])
    return keys, itself


def _task_matches(task: dict, args: argparse.Namespace, epic_keys: set[str], epic_itself: set[str]) -> bool:
    """Whether one task view is in the requested state, epic and search, over the fields the board
    shows: id, title, epic, harness and state."""
    if args.state and task["state"] != args.state:
        return False
    if args.epic and task["epic"] not in epic_keys and task["id"] not in epic_itself:
        return False
    if args.search:
        wanted = args.search.casefold()
        fields = (task["id"], task["title"], task["epic"] or "", task["harness"], task["state"])
        return any(wanted in field.casefold() for field in fields)
    return True


def cmd_task(args: argparse.Namespace) -> None:
    """`av task list` and `av task show <id>`: the board's shaped tasks. The shape is the board's own
    (`views.snapshot` of what `board.collect` read), so the CLI restates no rule. The write verbs are
    `_task_write`, run by avlib.tasks."""
    if args.action in _TASK_WRITES:
        _task_write(args)
        return
    top = args.repo or git_top()
    if not top:
        _task_end(1, {"ok": False, "kind": "failure", "said": "not in a repository, and --repo names none"}, args.json)
    project = Path(top)
    try:
        got = inputs.collect(project)
        if got is None:
            _task_end(1, {"ok": False, "kind": "failure", "said": f"the tracker of {project} gave no answer"}, args.json)
        # A repo's board key is its page id, which a task's repo, uid and dependency refs carry; an
        # unregistered repo has no page, so its directory name stands in.
        key = repos.key_of(project)
        # The held count on a handed task's delivery, filled where the thread journals are read.
        deliver.fill_delivery(got[1])
        snap = views.snapshot([(key or project.name, project.name, got[1])])
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        _task_end(1, {"ok": False, "kind": "failure", "said": f"the board of {project} could not be read: {e}"}, args.json)
    if args.action == "show":
        task = next((t for t in snap["tasks"] if t["id"] == args.id), None)
        if task is None:
            _task_end(4, {"ok": False, "kind": "missing", "said": f"no task {args.id} in {project}"}, args.json)
        if args.json:
            print(json.dumps({"ok": True, "task": task}))
        else:
            print(f"{task['id']}  {task['state']}  {task['title']}")
        return
    epic_keys, epic_itself = _epic_match(snap["tasks"], args.epic) if args.epic else (set(), set())
    tasks = [t for t in snap["tasks"] if _task_matches(t, args, epic_keys, epic_itself)]
    filters = {"state": args.state or "", "epic": args.epic or "", "search": args.search or ""}
    if args.json:
        print(json.dumps({"ok": True, "tasks": tasks, "filters": filters}))
        return
    for task in tasks:
        print(f"{task['id']}  {task['state']}  {task['title']}")


class _PasskeyWindow(BaseHTTPRequestHandler):
    """The window `av passkey register` serves: one page, one answer, and only its own requests, as the
    board's window answers only its own (routes/shell.py). A subclass holds one registration's `page`,
    `answer` and `port`; a page that rebinds a name to loopback sends that name as Host, another origin's
    post has another Origin, and a form or beacon is not JSON from the page's own origin."""

    page = b""
    answer: dict = {}
    port = 0
    # Seconds one request may take: the accept timeout alone would let a silent client block
    # handle_request past the TTL deadline.
    timeout = 1

    def log_message(self, format: str, *args: object) -> None:
        pass  # one page and one answer: a browser's requests are not a person's to read

    def _ours(self) -> bool:
        """Whether this request is the window's own: under its Host and path, and a post's as JSON
        from its own origin, with the headers only a browser sets (routes/common.py, from_its_shell)."""
        host = self.headers.get("Host", "")
        if host != f"localhost:{self.port}" or self.path.split("?")[0] != "/":
            return False
        if self.command == "GET":
            return True
        return (self.headers.get_content_type() == "application/json"
                and self.headers.get("Origin") == f"http://{host}"
                and self.headers.get("Sec-Fetch-Site") == "same-origin")

    def _refuse(self, why: str) -> None:
        self.send_response(403)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(why.encode())

    def do_GET(self) -> None:
        if not self._ours():
            return self._refuse("this is not the passkey window's own page")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(self.page)))
        self.end_headers()
        self.wfile.write(self.page)

    def do_POST(self) -> None:
        if not self._ours():
            return self._refuse("only the passkey window answers its challenge")
        held = int(self.headers.get("Content-Length") or 0)
        try:
            posted = json.loads(self.rfile.read(held) or b"{}")
        except ValueError:
            posted = {}
        if isinstance(posted, dict):
            self.answer.update(posted)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"done": true}')


def passkey_window(options: dict) -> tuple[dict, str]:
    """Open a registration's passkey window in the browser, served by this process on a loopback port,
    and answer (what it posted, the origin it was served from). The window answers only its own requests
    (`_PasskeyWindow`). The answer is {} when the window posted none before passkey.TTL ran out."""
    answer: dict = {}

    class Window(_PasskeyWindow):
        pass

    server = HTTPServer(("127.0.0.1", 0), Window)
    Window.page, Window.answer, Window.port = pages.passkey_page("register", None, options).encode(), answer, server.server_port
    origin = f"http://localhost:{server.server_port}"
    try:
        if not open_url(f"{origin}/"):
            print(f"av: open {origin}/ in a browser to register your passkey", file=sys.stderr)
        server.timeout = 1
        deadline = time.monotonic() + passkey.TTL
        while not answer and time.monotonic() < deadline:
            server.handle_request()
    finally:
        server.server_close()
    return answer, origin


def _passkey_register() -> None:
    """Register one passkey: the browser's ceremony in a window this process serves, then the checks."""
    options = passkey.challenge("register")
    answer, origin = passkey_window(options)
    if not answer:
        die(f"no passkey answered within {passkey.TTL:g} seconds")
    refused = passkey.register(answer.get("credential"), origin, answer.get("assertion"),
                               waited=options["publicKey"]["challenge"])
    if refused:
        die(f"no passkey was registered: {refused}")
    print("Passkey registered.")


def _passkey_list() -> None:
    rows = passkey.listed()
    if rows is None:
        die(passkey.UNREADABLE)
    if not rows:
        print("No passkey is registered.")
    for row in rows:
        print(f"{row['id']}  {row['added'] or 'added unknown'}  signatures {row['signCount']}")


def _passkey_remove(args: argparse.Namespace) -> None:
    if not args.all and not args.id:
        die("remove needs a passkey id, or --all")
    rows = passkey.listed()
    if rows is None:
        die(passkey.UNREADABLE)
    if args.all and not rows:
        print("No passkey is registered.")  # removing nothing is what was asked
        return
    refused = passkey.remove(None if args.all else args.id)
    if refused:
        die(refused)
    left = passkey.listed() or []
    if left:
        print(f"Removed. {len(left)} passkey(s) still registered.")
    else:
        print("Every passkey was removed: Start is blocked until one is registered again.")


def cmd_passkey(args: argparse.Namespace) -> None:
    """`av passkey register|list|remove`: the owner's passkeys, over the store a merge checks. Registering
    is the browser's ceremony, and the one recovery path the board's prompt names."""
    if args.action == "register":
        _passkey_register()
    elif args.action == "list":
        _passkey_list()
    else:
        _passkey_remove(args)


# The `av task` verbs that write: each one is avlib.tasks', the same call the board's panel makes.
_TASK_WRITES = ("create", "edit", "dep-add", "dep-remove", "claim", "release", "close", "reopen", "note", "apply")


def _task_write(args: argparse.Namespace) -> None:
    """One `av task` write, run in this process: avlib.tasks is one bd call per verb, and a refusal it
    words is exit 3. Under --json one object, `{"ok", "bead", "said"}`, lands on stdout (for a bulk request,
    the object avlib.tasks.apply answers); a verb that did not run exits 0 done, 3 not done."""
    top = args.repo or git_top()
    if not top:
        _task_end(3, {"ok": False, "kind": "refused", "said": "not in a repository, and --repo names none"}, args.json)
    try:
        answer = _task_run(Path(top), args)
    except core.Refused as e:
        _task_end(3, {"ok": False, "kind": "refused", "said": str(e)}, args.json)
    if args.action == "apply":
        if args.json:
            print(json.dumps(answer))
        else:
            for item in answer["items"]:
                print(f"{item['bead'] or '-'}  {item['verb'] or '-'}  {'done' if item['ok'] else 'refused'}  {item['said']}")
        raise SystemExit(0 if answer["ok"] else 3)
    _task_end(0 if answer["ok"] else 3, {"ok": answer["ok"], "bead": answer["bead"], "said": answer["said"]}, args.json)


def _task_run(project: Path, args: argparse.Namespace) -> dict:
    """The one write `args` names, on the fields its flags carried: avlib.tasks' answer."""
    if args.action == "create":
        return tasks.create(project, args.title, args.details, args.harness, args.parent)
    if args.action == "edit":
        given = {field: getattr(args, field) for field in tasks.FIELDS if getattr(args, field) is not None}
        return tasks.edit(project, args.id, **given)
    if args.action in ("dep-add", "dep-remove"):
        return tasks.dep(project, args.id, args.other, args.action == "dep-add")
    if args.action in ("claim", "release", "reopen"):
        return {"claim": tasks.claim, "release": tasks.release, "reopen": tasks.reopen}[args.action](project, args.id)
    if args.action == "close":
        return tasks.close(project, args.id, args.reason)
    if args.action == "note":
        return tasks.note(project, args.id, args.text)
    return tasks.apply(project, _items(args.file))


def _items(path: str) -> list:
    """A bulk request's items: one JSON object per line of `path`, or of standard input for ``-``."""
    try:
        text = sys.stdin.read() if path == "-" else Path(path).read_text()
    except OSError as e:
        raise core.Refused(f"the request could not be read: {e.strerror or e}") from None
    items = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            items.append(json.loads(line))
        except ValueError:
            raise core.Refused(f"line {number} is not JSON: a bulk request is one object per line") from None
    return items


def cmd_override_blocker(args: argparse.Namespace) -> None:
    """`av override-blocker <bead> --pid N --confirm`: confirm the process at that pid may share the
    task's worktree, through the one service the board's override_blocker step runs
    (act.lifecycle.override_blocker), in this process: it reads the system's processes and writes the
    run's record, as `av task`'s writes do. A verb that did not run exits 3."""
    from avlib.act.lifecycle import override_blocker

    top = args.repo or git_top()
    if not top:
        _task_end(3, {"ok": False, "bead": args.bead, "said": "not in a repository, and --repo names none"}, args.json)
    try:
        answer = override_blocker(Path(top), args.bead, args.pid, args.confirm)
    except core.Refused as e:
        _task_end(3, {"ok": False, "bead": args.bead, "said": str(e)}, args.json)
    _task_end(0 if answer.done else 3, {"ok": answer.done, "bead": args.bead, "said": answer.said}, args.json)


def _task_parser(sub: Any) -> None:
    """`av task`: the two reads, then the writes avlib.tasks runs and one bulk request."""
    task = sub.add_parser("task", help="the board's tasks: list or show them, create and correct them")
    task.add_argument("--json", action="store_true", help="one JSON object on stdout")
    task.add_argument("--repo", help="the repository whose board to read or write; this checkout when not given")
    ksub = task.add_subparsers(dest="action", required=True)
    listing = ksub.add_parser("list", help="the tasks the board shapes, filtered")
    listing.add_argument("--state", help="exactly this state, as the board names it")
    listing.add_argument("--epic", help="the tasks under this epic, or the epic itself")
    listing.add_argument("--search", help="a word in an id, title, epic, harness or state")
    showing = ksub.add_parser("show", help="one task, as the board renders it")
    showing.add_argument("id")
    making = ksub.add_parser("create", help="create a task")
    making.add_argument("--title", required=True)
    making.add_argument("--details", default="")
    making.add_argument("--harness", help="the harness Start preselects")
    making.add_argument("--parent", help="the epic the task joins")
    editing = ksub.add_parser("edit", help="change a task's fields")
    editing.add_argument("id")
    for flag, field in (("--title", "title"), ("--details", "details"), ("--epic", "epic"),
                        ("--priority", "priority"), ("--spec-id", "spec_id"),
                        ("--external-ref", "external_ref"), ("--harness", "harness")):
        editing.add_argument(flag, dest=field, default=None)
    pairs = []
    for name in ("dep-add", "dep-remove"):
        paired = ksub.add_parser(name, help="make a task wait on another, or stop it")
        paired.add_argument("id")
        paired.add_argument("other")
        pairs.append(paired)
    singles = [ksub.add_parser(name, help=f"{name} a task") for name in ("claim", "release", "reopen")]
    for single in singles:
        single.add_argument("id")
    closing = ksub.add_parser("close", help="close a task")
    closing.add_argument("id")
    closing.add_argument("--reason", default="")
    noting = ksub.add_parser("note", help="leave a note on a task")
    noting.add_argument("id")
    noting.add_argument("text")
    bulk = ksub.add_parser("apply", help="run one bulk request, answering per item")
    bulk.add_argument("--file", default="-", help="JSON lines, one item per line; - for standard input")
    for one in (listing, showing, making, editing, closing, noting, bulk, *pairs, *singles):
        # SUPPRESS so `--json` and `--repo` before the action are not reset by the subparsers' defaults.
        one.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="one JSON object on stdout")
        one.add_argument("--repo", default=argparse.SUPPRESS,
                         help="the repository whose board to read or write; this checkout when not given")
        one.set_defaults(fn=cmd_task)


def main() -> None:
    parser = argparse.ArgumentParser(prog="av", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    doc = sub.add_parser("doc", help="render a markdown file")
    doc.add_argument("file")
    doc.add_argument("--in", dest="place", choices=PLACES, default="tab")
    doc.add_argument("--no-chat", dest="chat", action="store_false")
    doc.add_argument("--agent")
    doc.set_defaults(fn=cmd_doc)

    page = sub.add_parser("page", help="open an HTML file, or a running app by its loopback http:// URL")
    page.add_argument("file", metavar="file|url")
    page.add_argument("--in", dest="place", choices=PLACES, default="tab")
    page.add_argument("--no-chat", dest="chat", action="store_false")
    page.add_argument("--agent")
    page.set_defaults(fn=cmd_page)

    dif = sub.add_parser("diff", help="open a git diff as a page")
    dif.add_argument("git_args", nargs="*", help="what git diff takes; put options after --, as in av diff -- --staged")
    dif.add_argument("--in", dest="place", choices=PLACES, default="tab")
    dif.add_argument("--no-chat", dest="chat", action="store_false")
    dif.add_argument("--no-open", dest="open", action="store_false",
                     help="rewrite the page only; a page already open re-renders")
    dif.add_argument("--agent")
    dif.set_defaults(fn=cmd_diff)

    brd = sub.add_parser("board", help="open the one board filtered to this repo's beads issues")
    brd.add_argument("action", nargs="?", choices=["sweep"],
                     help="sweep: print what needs attention as <bead>, <rule>, <bd command>, and open nothing")
    brd.add_argument("--json", action="store_true", help="with sweep: the findings as a JSON list")
    brd.add_argument("--all", action="store_true",
                     help="open the one board whole instead: every repo with a board registered with av")
    brd.add_argument("--in", dest="place", choices=PLACES, default="tab")
    brd.add_argument("--no-chat", dest="chat", action="store_false")
    brd.add_argument("--agent")
    brd.add_argument("--watch", metavar="DIR", help=argparse.SUPPRESS)
    brd.set_defaults(fn=cmd_board)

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
    resp.add_argument("file", metavar="file|url")
    resp.add_argument("phase", choices=threads.PHASES)
    resp.add_argument("ids", nargs="*")
    resp.add_argument("--text")
    resp.add_argument("--text-file")
    resp.set_defaults(fn=cmd_respond)
    pend = msub.add_parser("pending")
    pend.add_argument("file", metavar="file|url")
    pend.set_defaults(fn=cmd_pending)

    tho = sub.add_parser("thought", help="answer in the thoughts of a riddle note")
    tsub = tho.add_subparsers(dest="act", required=True)
    for act in ("say", "reply", "none", "resolve", "show"):
        one = tsub.add_parser(act)
        one.add_argument("note")
        if act in ("reply", "resolve"):
            one.add_argument("thought", metavar="N", type=int)
        if act in ("say", "reply"):
            one.add_argument("answer", metavar="answer.json", help="a file of the answer as JSON, or - for standard input")
            one.add_argument("--svg", metavar="file", help="a drawing, which becomes the answer's sketch")
            one.add_argument("--lines", metavar="N", help="the lines the quote is on, as 12 or 12-14")
            one.add_argument("--prefix", metavar="text", help="the text that stood before the quote")
        if act == "say":
            one.add_argument("--check", action="store_true", help="validate and render the answer without filing it")
        if act in ("say", "reply", "none"):
            one.add_argument("--request", metavar="id", required=act == "none")
        one.set_defaults(fn=cmd_thought)
    many = tsub.add_parser("say-many", help="file a batch of answers, one JSONL line each, in one call")
    many.add_argument("note")
    many.add_argument("answers", nargs="?", default="-", metavar="answers.jsonl", help="a file of answers as JSON lines, or - (default) for standard input")
    many.add_argument("--check", action="store_true", help="validate and render the answers without filing them")
    many.set_defaults(fn=cmd_thought_many)

    hook = sub.add_parser("hook")
    hsub = hook.add_subparsers(dest="kind", required=True)
    agent = hsub.add_parser("agent")
    # The default keeps the hook line already in Claude's settings valid: argparse exits 2
    # on a bad flag, and exit 2 from a prompt hook blocks the prompt.
    agent.add_argument("--harness", choices=harness.NAMES, default="claude")
    agent.set_defaults(fn=cmd_hook)

    srv = sub.add_parser("server")
    srv.add_argument("action", choices=["run", "status", "stop"])
    srv.add_argument("--json", action="store_true", help="with status: one JSON object on stdout")
    srv.add_argument("--listening", type=int, nargs=3, default=(), help=argparse.SUPPRESS)
    srv.add_argument("--ready", type=int, help=argparse.SUPPRESS)
    srv.set_defaults(fn=cmd_server)

    th = sub.add_parser("threads", help="list the threads; revoke takes back one page's URL")
    th.add_argument("action", nargs="?", choices=["revoke"])
    th.add_argument("page", nargs="?", metavar="page", help="with revoke: the page's URL, signed id or id")
    th.set_defaults(fn=cmd_threads)

    tb = sub.add_parser("tb", help="list the repo's live tasks; `av tb take <id>` binds this session to one")
    tb.add_argument("--json", action="store_true", help="one JSON object on stdout")
    tsub = tb.add_subparsers(dest="action")
    attach = tsub.add_parser("attach", help="run a confirmed board handoff")
    attach.add_argument("project")
    attach.add_argument("id")
    attach.add_argument("ticket")
    attach.set_defaults(fn=_tb_attach)
    take = tsub.add_parser("take", help="bind this session to a task, printing its worktree")
    take.add_argument("id")
    # SUPPRESS so `--json` before `take` (parsed on tb) is not reset by the subparser's default.
    take.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="one JSON object on stdout")
    tb.set_defaults(fn=cmd_tb)
    take.set_defaults(fn=cmd_tb)

    _task_parser(sub)

    ovr = sub.add_parser("override-blocker", help="confirm the process blocking a task's worktree may share it")
    ovr.add_argument("bead")
    ovr.add_argument("--pid", type=int, required=True, help="the pid the refusal named")
    ovr.add_argument("--confirm", action="store_true", help="confirm the process at that pid may share the worktree")
    ovr.add_argument("--repo", default=None, help="the repository whose task to override; this checkout when not given")
    ovr.add_argument("--json", action="store_true", help="one JSON object on stdout")
    ovr.set_defaults(fn=cmd_override_blocker)

    pk = sub.add_parser("passkey", help="register, list or remove the passkeys a merge checks")
    psub = pk.add_subparsers(dest="action", required=True)
    psub.add_parser("register", help="register a passkey in the browser; the first needs none").set_defaults(fn=cmd_passkey)
    psub.add_parser("list", help="the registered passkeys").set_defaults(fn=cmd_passkey)
    rem = psub.add_parser("remove", help="remove one passkey, or every one")
    rem.add_argument("id", nargs="?", help="the passkey id `list` shows")
    rem.add_argument("--all", action="store_true", help="remove every passkey")
    rem.set_defaults(fn=cmd_passkey)

    args = parser.parse_args()
    try:
        args.fn(args)
    except urllib.error.HTTPError as e:
        # The server answered and refused: the body of its answer is the reason. First of the two,
        # because an HTTPError is a URLError.
        die(e.read().decode(errors="replace").strip() or str(e))
    except urllib.error.URLError as e:
        die(f"server unreachable: {e}")
    except RuntimeError as e:
        die(str(e))


if __name__ == "__main__":
    main()
