"""The table routes_matrix_test.py runs through: the server's routes, read from its own tables and
dispatchers (`routes`, with the methods each listener takes and the body fields the routes read), and how the
matrix asks each one (`SPECS`): the page a valid request is asked of, its smallest body, and what the route
answers where it must refuse. A value that starts with `@` names an attribute of routes_matrix_support.World.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import pkgutil
import re
import sys
import textwrap
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from avlib import content
from avlib import routes as routes_package
from avlib.routes import api, board_api, frame, shell  # link-ok: the test reads each dispatcher

# --- the routes, as the server's own code names them ---------------------------------------------------


@dataclass(frozen=True)
class Route:
    """One route: its listener (`api`, `shell`, the passkey `window` under localhost on the shell port, or
    `content`), its method, and its path as the dispatcher names it. A path that ends in a slash is a prefix:
    a file's name follows it."""

    listener: str
    method: str
    path: str

    def __str__(self) -> str:
        return f"{self.listener} {self.method} {self.path}"


def _named(function: Callable[..., Any], variable: str) -> list[str]:
    """The strings a dispatcher compares `variable` with, or asks whether it starts or ends with: the routes
    it names. A route matched by its end is asked at that end alone, which it matches too. A name of its module
    (content.PREFIX) is read there; a table local to the function is `routes`' to read."""
    scope = vars(sys.modules[function.__module__])
    found: set[str] = set()
    for node in ast.walk(ast.parse(textwrap.dedent(inspect.getsource(function)))):
        if isinstance(node, ast.Compare) and ast.unparse(node.left) == variable:
            values = node.comparators
        elif isinstance(node, ast.Call) and ast.unparse(node.func) in (f"{variable}.startswith", f"{variable}.endswith"):
            values = node.args
        else:
            continue
        for value in values:
            try:
                got = eval(ast.unparse(value), scope)  # a literal, a tuple of them, or a module's constant
            except NameError:
                continue
            found.update([got] if isinstance(got, str) else got)
    return sorted(found)


def _table(function: Callable[..., Any], name: str) -> list[str]:
    """The string keys of a dict a dispatcher builds as `name` and looks its path up in: routes no
    comparison names."""
    for node in ast.walk(ast.parse(textwrap.dedent(inspect.getsource(function)))):
        if isinstance(node, ast.Assign) and [ast.unparse(t) for t in node.targets] == [name] and isinstance(node.value, ast.Dict):
            return sorted(key.value for key in node.value.keys if isinstance(key, ast.Constant) and isinstance(key.value, str))
    return []


def dispatchers() -> dict[str, set[str]]:
    """The methods each listener's handler takes: its own `do_<METHOD>` functions."""
    handlers = {"api": api.Api, "shell": shell.Page, "content": frame.Content}
    return {name: {f for f in vars(handler) if f.startswith("do_")} for name, handler in handlers.items()}


def fields_read() -> set[str]:
    """Every field of a body the routes modules read, by its name in their source."""
    names = [module.name for module in pkgutil.iter_modules(routes_package.__path__)]
    source = "".join(inspect.getsource(importlib.import_module(f"{routes_package.__name__}.{name}")) for name in names)
    return {a or b or c for a, b, c in re.findall(r'body\.get\("(\w+)"|body\["(\w+)"\]|"(\w+)" in body', source)}


def routes() -> list[Route]:
    """Every route the three listeners dispatch, read now from the tables and the dispatchers themselves, so a
    route added to either is in the matrix: the API's paths, those it compares and those of its `calls` table,
    a page's GETs, its clients' folders (`_CLIENTS`) and the one board's GETs, what a page's shell posts (`_POSTS`, `board_api.POSTS`, a request), the passkey window, and the content port. The content
    port names one prefix; a file beside the page and an app's own routes are the two it tells by the page."""
    found = [Route("api", "GET", path) for path in _named(api.Api.do_GET, "parsed.path")]
    found += [Route("api", "POST", path) for path in [*_named(api.Api.do_POST, "parsed.path"), *_table(api.Api.do_POST, "calls")]]
    # "" and "/" are one route: the page itself. A client's files are under its kind's folder.
    gets = [path for path in _named(shell.Page.do_GET, "rest") if path] + [f"/{key}" for key in shell._BOARD_GETS]
    gets += [f"/{kind}/" for kind in shell._CLIENTS]
    posts = [*_named(shell.Page.do_POST, "rest"), *shell._POSTS, *board_api.POSTS]
    found += [Route("shell", "GET", path) for path in gets] + [Route("shell", "POST", path) for path in posts]
    for method in ("GET", "POST"):
        if "_passkey" in inspect.getsource(getattr(shell.Page, f"do_{method}")):
            found += [Route("window", method, path) for path in _named(shell.Page._passkey, "path")]
    found += [Route("content", "GET", path) for path in _named(frame.Content.do_GET, "path")]
    return [*found, Route("content", "GET", "/"), Route("content", "ANY", "app")]


# --- how the matrix asks each route --------------------------------------------------------------------


@dataclass(frozen=True)
class Spec:
    """How the matrix asks one route, and what it expects of it. `page` is the page a valid request is asked
    of, `rest` what its URL holds after the route (a file's name), `query` its query and `body` the smallest
    body the route takes; a value that starts with `@` is the World attribute of that name, called when it is
    a method. `writes` says whether the valid request changes anything. `others` are the pages of another
    kind, each with the status the route answers there. `said` names the body fields whose bad value the route
    answers in words, 200 with `done` or `ok` false, where any other field's is a 400; `free` the fields the
    route takes a body without. `also` holds the fields a body may carry besides: each dict is a set of them
    the route takes together with the smallest body, and a field given as None there is left out."""

    page: str = ""
    rest: str = ""
    query: dict[str, str] = field(default_factory=dict)
    # A World method run before the valid request: the state it needs first (a refused thoughts file).
    before: str = ""
    body: dict[str, Any] | None = None
    writes: bool = False
    others: dict[str, int] = field(default_factory=dict)
    said: tuple[str, ...] = ()
    free: tuple[str, ...] = ()
    also: tuple[dict[str, Any], ...] = ()


# Only the one board serves its GETs and accepts its POSTs.
_NOT_A_BOARD = {"doc": 400, "report": 400, "app": 400, "repo": 400}
_NOT_THE_BOARD = {"doc": 404, "report": 404, "app": 404, "repo": 404}


def _board(
    writes: bool = False, said: tuple[str, ...] = (), free: tuple[str, ...] = (), also: tuple[dict[str, Any], ...] = (), **body: Any
) -> Spec:
    """A post of the one board: its body names the repo by its key."""
    return Spec("hub", body={"repo": "@key", **body}, writes=writes, others=_NOT_A_BOARD, said=said, free=free, also=also)


# A doc's routes read the page's own file: no page but a markdown doc's has them.
_NOT_A_DOC = {"report": 400, "app": 400, "repo": 400, "hub": 400}
# A call of a note's turn, under an id as the page makes one for its draft.
_CALL = {"id": "0123456789abcdef01234567", "call": "chat", "text": "Anything else?"}

# The session a command or a hook names, as `av` reads it from the agent's environment.
_SESSION = {"harness": "claude", "session_id": "s-9", "pid": 4242, "config_dir": "@claude_dir"}
_ANSWER = {"args": {}, "replyTo": "@filed"}


SPECS: dict[str, Spec] = {
    "api GET /health": Spec(),
    # An agent's answer on a note's thoughts: it names the note by its path, and the server is the one writer.
    "api POST /api/thought": Spec(
        body={"path": "@noted", "act": "resolve", "thought": 1}, writes=True, said=("answer",),
        also=(
            {"act": "say", "thought": None, "answer": {"text": "At the tail."}},
            {"act": "say-many", "thought": None, "answers": [{"text": "At the tail."}]},
            {"act": "check", "thought": None, "answers": [{"text": "At the tail."}]},
        ),
    ),
    "api GET /api/agents": Spec(query={"block": "b1"}, free=("block",)),
    "api GET /api/pending": Spec(query={"path": "@plan"}),
    "api GET /api/tasks": Spec(query={"project": "@project"}),
    "api GET /api/tb": Spec(query={"project": "@project"}),
    "api GET /api/threads": Spec(),
    # A hook of a harness that reports no session id sends null for it, and is taken.
    "api POST /api/hook": Spec(
        body={"event": "SessionStart", "harness": "claude", "session_id": "s-9"}, writes=True, free=("event", "session_id"),
        also=({"rex_block": "b1", "cwd": "@project", "pid": 4242, "socket": "/tmp/av-9.sock", "config_dir": "@claude_dir"},),
    ),
    "api POST /api/request": Spec(body={"path": "@plan", "kind": "chat", "text": "Tighten it."}, writes=True, also=(_ANSWER,)),
    "api POST /api/respond": Spec(
        body={"path": "@plan", "phase": "progress", "ids": ["@filed"]}, writes=True, free=("ids",), also=({"text": "On it."},)
    ),
    # A send that names no file is a message to the agent of a pane.
    "api POST /api/send": Spec(
        body={"text": "Read the plan.", "file": "@plan"}, writes=True, free=("file",),
        also=({"selection": "the intro", "lines": "3-4"}, {"file": None, "block": "b1", "agent": "s-9"}),
    ),
    "api POST /api/show": Spec(
        body={"path": "@plan"}, writes=True,
        also=(_SESSION, {"rex_block": "b1", "agent": "s-9"}, {"url": "@origin", "project": "@shop"}),
    ),
    "api POST /api/tb/take": Spec(
        body={"project": "@project", "bead": "@stopped", "harness": "codex", "session": "s-9", "pid": 0},
        writes=True, said=("project", "bead"), free=("pid",),
    ),
    "shell GET /": Spec("doc"),
    "shell GET /events": Spec("doc", writes=True),  # connecting queues the doc+thoughts replay publish
    "shell GET /asset/": Spec("report", rest="pic.svg", others={"app": 404}),
    "shell GET /client/": Spec("doc", rest="shell.js"),
    "shell GET /board.json": Spec("hub", others=_NOT_THE_BOARD),
    "shell GET /task.json": Spec("hub", query={"repo": "@key", "bead": "@ready"}, others=_NOT_THE_BOARD),
    # The files of the built client a page loads, whichever page it is: the board's on the one board,
    # the riddle layout's on a note's page.
    "shell GET /web": Spec("doc", rest="/assets/main.js"),
    "shell GET /web/": Spec("doc", rest="assets/riddle.js"),
    "shell GET /source": Spec("doc", others={page: 404 for page in _NOT_A_DOC}),
    "shell POST /save": Spec(
        "doc", body={"lines": "1", "was": "# Plan", "text": "# The plan", "rev": "@rev"}, writes=True,
        others=_NOT_A_DOC, also=({"restore": "@copy"},),
    ),
    # A block save of the front matter: with no key it gives a plain note a riddle block, and with
    # one it sets that key, which only a note that has a block takes (@riddled gives it one first).
    "shell POST /setup": Spec(
        "doc", body={"rev": "@rev"}, writes=True, others=_NOT_A_DOC,
        also=({"rev": "@riddled", "key": "goal", "value": "Decide by Friday"},),
    ),
    "shell POST /thought": Spec("note", body={"id": 1, "act": "resolve"}, writes=True, said=("id", "act"), others=_NOT_A_DOC),
    "shell POST /turn": Spec("note", body={"calls": [_CALL]}, writes=True, others=_NOT_A_DOC),
    # The file is refused first: a start-fresh of one that can be read is refused by design.
    "shell POST /start-fresh": Spec("note", before="refused_note", writes=True, others=_NOT_A_DOC),
    "shell POST /request": Spec(
        "doc", body={"kind": "chat", "text": "Tighten it."}, writes=True,
        also=(_ANSWER, {"requests": [{"kind": "chat", "text": "One of a turn."}]}),
    ),
    "shell POST /theme": Spec("doc", body={"theme": "dark"}, writes=True),
    "shell POST /hand-off-prepare": _board(bead="@running"),
    "shell POST /hand-off-confirm": _board(bead="@running", token="@handoff_token", writes=True),
    "shell POST /act": _board(
        verb="start", bead="@ready", writes=True, said=("harness",), also=({"harness": "codex", "folder": "@shop"},)
    ),
    "shell POST /cancel-plan": _board(bead="@ready"),
    "shell POST /start-plan": _board(bead="@ready"),
    "shell POST /create": _board(
        title="Rename the parser", details="Call it parse_tree.", harness="", parent="", writes=True,
        free=("details", "harness", "parent"),
    ),
    "shell POST /create-plan": _board(),
    "shell POST /diff": _board(bead="@edited", writes=True),
    "shell POST /reply": _board(bead="@running", text="Delete the build folder.", writes=True),
    "shell POST /pull": _board(bead="@pull"),
    "shell POST /merge": _board(bead="@pull", number=7, ticket="@confirmed", writes=True, said=("ticket",)),
    "shell POST /register": _board(ticket="@registration", writes=True, said=("ticket",)),
    "shell POST /task": _board(
        bead="@ready", verb="edit", title="Rename the parser", writes=True,
        also=({"verb": "dep_add", "other": "@ticketed"}, {"verb": "bulk", "items": []}),
    ),
    "shell POST /ticket": _board(bead="@ticketed", writes=True),
    "window GET /passkey/": Spec(rest="@challenge"),
    # Whatever object the window posts is its answer: the panel's post that waits on it checks it.
    "window POST /passkey/": Spec(rest="@challenge", body={"error": "NotAllowedError"}, free=("error",)),
    f"content GET {content.PREFIX}": Spec("report", rest="bridge.js"),
    "content GET /": Spec("report", rest="report.html"),
    "content ANY app": Spec("app", rest="/", writes=True),
}


def spec_of(route: Route) -> Spec:
    """A route's Spec. A route the table does not hold yet is asked of the doc, or of the HTML page's frame,
    with an empty body: the matrix's first test names it, and until it has a Spec its guards, which are the
    listener's, are held to the rows that need to know no more of it."""
    unknown = Spec({"shell": "doc", "content": "report"}.get(route.listener, ""))
    return SPECS.get(str(route), unknown)
