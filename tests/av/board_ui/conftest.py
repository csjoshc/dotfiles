"""The fixtures every board browser test asks for by name: `seeded`, the seeded board of board_seed.py
served by the test's listeners; `board_at`, which opens the board page in the test's agent-browser
and answers the page command and the seed; and `gh` / `posts` for in-memory PR views and route spies.
`web_dist`, the built client, is tests/av/conftest.py's.
This file has this one writer; a test that needs another seed passes its arguments to `board_at`."""

import json
import shutil
import socket
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from avlib import core, deliver, pulls, registry, views
from avlib.board import paths, repos
from avlib.routes import shell

HERE = Path(__file__).resolve().parent
for folder in (str(HERE.parent), str(HERE)):  # tests/av and tests/av/board_ui for shared helpers
    if folder not in sys.path:
        sys.path.insert(0, folder)

import board_seed  # noqa: E402
from board_ui_support import HEAD  # noqa: E402
from browser_support import AGENT_BROWSER  # noqa: E402
from opened import open_page  # noqa: E402
from server_support import own_host  # noqa: E402


def pytest_collection_modifyitems(items):
    """Every test in this folder drives a browser: it is `e2e`, and skips without agent-browser. Set here
    so a new file cannot forget it; the hook sees the whole session's items, so it keeps to this folder."""
    for item in items:
        if HERE in item.path.parents:
            item.add_marker(pytest.mark.e2e)
            item.add_marker(pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser"))


@pytest.fixture()
def publish_board():
    """Synthetic events bypass the registration a real board publisher performs."""
    def publish(event, payload):
        hub = repos.hub_page()
        assert hub is not None
        deliver.register_board_events(views.EVENTS)
        deliver.publish(core.sign(hub), event, payload)

    return publish


@pytest.fixture()
def streams(monkeypatch):
    """`streams()` cuts every event stream the test's server has open, as the server's process
    ending does. The listeners answer in this process and keep a stream's connection for as long as
    its page holds it, so a stream ends here only when its connection is cut."""
    opened: list[socket.socket] = []
    real = shell.Page._sse

    def sse(handler, *args, **kwargs):
        opened.append(handler.connection)
        real(handler, *args, **kwargs)

    monkeypatch.setattr(shell.Page, "_sse", sse)

    def cut() -> None:
        for connection in opened:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # its page closed it first
        opened.clear()
        # No page is subscribed any more; each stream's own loop leaves at its next write.
        with deliver.LOCK:
            deliver.SUBSCRIBERS.clear()

    return cut


@pytest.fixture()
def held_task_json():
    """Hold task.json answers until released; `release()` lets the detail through."""
    release = threading.Event()
    answer = shell._BOARD_GETS["task.json"]

    def slow(handler, signed, row, rest):
        release.wait(30)
        answer(handler, signed, row, rest)

    # A straight swap with its own restore: monkeypatch's undo would undo the seed's patches too.
    shell._BOARD_GETS["task.json"] = slow
    try:
        yield release.set
    finally:
        shell._BOARD_GETS["task.json"] = answer


@pytest.fixture(autouse=True)
def _end_agents(monkeypatch, request):
    """The seeded board's agents run on threads the test's fakes leave behind when it returns."""
    _ = monkeypatch  # tear down before monkeypatch unwinds so background threads join under fakes
    yield
    if "read_only_seeded" not in request.fixturenames:
        board_seed.close_all(0.5)


@pytest.fixture()
def seeded(listeners, web_dist, tmp_path, monkeypatch):
    """The seeded board served for this test, built once — with the arguments the first ask gives it
    — by `board_seed.build`, on the held ports and the temporary AV_STATE, the three listeners
    answering in this process and `web_dist` (tests/av/conftest.py) served at the board's /web/ route. Its attributes are
    the Seed's (`seeded.task("ready")`); called, it builds with those arguments (`seeded(tasks=1000)`)
    and answers the Seed, to the test and to `board_at` alike. What the server kept of a board is
    dropped before this test's board is seeded and again after the test, so a test's stream opens
    with its own board alone."""
    monkeypatch.setenv("AV_WEB_DIST", str(web_dist))
    board_seed.drop_kept_boards()
    start, _ = listeners
    built: list = []

    class Seeded:
        def __call__(self, **kwargs):
            if not built:
                start()
                built.append(board_seed.build(tmp_path, monkeypatch, **kwargs))
            return built[0]

        def __getattr__(self, name):
            return getattr(self(), name)

    try:
        yield Seeded()
    finally:
        try:
            for seed in built:
                seed.close()
        finally:
            board_seed.drop_kept_boards()


@pytest.fixture(scope="module")
def _shared_board(module_listeners, web_dist, tmp_path_factory):
    """An unchanged default seed with one live listener set per test module and worker."""
    folder = tmp_path_factory.mktemp("read-only-board")
    state = folder / "state"
    start, stop = module_listeners
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("AV_STATE", str(state))
        patch.setenv("AV_WEB_DIST", str(web_dist))
        board_seed.drop_kept_boards()
        start()
        try:
            yield state, board_seed.build(folder, patch, starting=False)
        finally:
            try:
                board_seed.close_all()
            finally:
                stop()
                board_seed.drop_kept_boards()


def _reset_shared_board(state: Path, seed) -> None:
    """Reset the shared board's state between tests: what the server kept of a board in memory, and
    the artefacts a test's posts can leave in AV_STATE. `registry.load`/`load_pages` (registry.py),
    `threads.Thread` (threads.py) and `passkey._credentials` (passkey.py) each read their file on
    every call and treat a missing one as empty, and board's `_rows` cache keys on the pages file's
    stat, so deleting them while the module's listeners run is safe. The seed repos' board pages are
    registered again, as `board_seed.build` registered them: `board_at.signed` re-registers the hub
    on each test, but nothing re-registers a repo. Token and link key stay."""
    board_seed.drop_kept_boards()
    for name in ("registry.json", "pages.json", "passkeys.json"):
        (state / name).unlink(missing_ok=True)
    shutil.rmtree(state / "threads", ignore_errors=True)
    for repo in seed.repos:
        registry.save_page(repo.key, str(paths.page_path(repo.project)))


@pytest.fixture()
def read_only_seeded(_shared_board, av_state, monkeypatch):
    """Restore the module's AV_STATE after the per-test state fixture, reset the shared board for
    this test, and answer the module's one unchanged default seed. Called with seed arguments it
    refuses: silently serving the default board for `seeded(repos=…)` or `board_at(tasks=…)` would
    run the wrong board while looking right. A test that needs its own seed stays on `seeded`."""
    state, seed = _shared_board
    monkeypatch.setenv("AV_STATE", str(state))
    _reset_shared_board(state, seed)

    class ReadOnlySeeded:
        def __call__(self, **kwargs):
            if kwargs:
                names = ", ".join(sorted(kwargs))
                raise TypeError(
                    f"the read-only seed takes no arguments ({names} given): it is the one default "
                    "board shared by this module; use the per-test `seeded`/`board_at` for a custom seed"
                )
            return seed

        def __getattr__(self, name):
            return getattr(seed, name)

    try:
        yield ReadOnlySeeded()
    finally:
        _reset_shared_board(state, seed)


def _make_board_at(page, seeded):
    """The `board_at` callable over `seeded`: `seeded(**seed)` builds (or answers) the seed, so the
    per-test `seeded` takes `board_seed.build` arguments and the read-only one refuses them."""
    # A headless browser's default width can fold the header tools into More.
    page("set", "viewport", "1600", "900")
    shown: list = []

    def signed() -> str:
        if not shown:
            hub = paths.hub_path()
            hub.parent.mkdir(parents=True, exist_ok=True)
            hub.write_text("<html><body><p>The one board.</p></body></html>")
            shown.append(open_page(hub))
        return shown[0]

    def at(fragment: str = "", first_visit: bool = False, **seed):
        built = seeded(**seed)
        signed_id = signed()
        host = own_host(signed_id)
        params = [part for part in fragment.split("&") if part]
        if not first_visit and all(part.split("=", 1)[0] != "group" for part in params):
            params.insert(0, "group=none")
        params += ["test=1", board_seed.PAGE_NOW]
        if first_visit:
            # A route of the board's origin that loads no script of the page: the clearing runs
            # there, before the board's own address and its scripts.
            page("open", f"http://{host}/p/{signed_id}/web/none")
            page("eval", "localStorage.clear()")
        page("open", f"http://{host}/p/{signed_id}/#{'&'.join(params)}")
        return page, built

    return at


@pytest.fixture()
def board_at(page, seeded):
    """`board_at(fragment="", first_visit=False, **seed)` opens the board page in this test's browser
    at that address fragment, with `test` added so the frame's test hook is there and `now` so the page
    reads the seed's time, and answers the
    page command and the seed. The other arguments go to `board_seed.build` (`tasks=1000`).

    A fragment that names no grouping gets `group=none`, so a test sees the plain columns its rows
    were written for, whatever a first visit shows. `first_visit=True` adds no grouping and empties
    the board origin's localStorage before the page's scripts run: it is the plain address in a
    browser that keeps nothing of the board."""
    return _make_board_at(page, seeded)


@pytest.fixture()
def board_at_readonly(page, read_only_seeded):
    """`board_at` over the shared read-only seed: for the tests of a mixed file that only read the
    default board, while their neighbours mutate a seed of their own. Seed arguments refuse, as
    `read_only_seeded` refuses them."""
    return _make_board_at(page, read_only_seeded)


@pytest.fixture()
def posts():
    """What the page posts to the routes a dialog uses: `made(route)` is each body in order.
    `hold(route)` keeps that route's answers back until `release()`, and `refuse(route, said)` has
    the route refuse in those words until `allow(route)`."""
    seen: list[tuple[str, dict]] = []
    held: set[str] = set()
    refused: dict[str, str] = {}
    gate = threading.Event()
    routes = {route: shell._POSTS[route] for route in ("/act", "/merge", "/cancel-plan", "/pull", "/register")}

    def recorded(route):
        def answer(row, body):
            seen.append((route, body))
            if route in held:
                gate.wait(30)
            if route in refused:
                raise core.Refused(refused[route])
            return routes[route](row, body)

        return answer

    # A straight swap with its own restore: monkeypatch's undo would undo the seed's patches too.
    shell._POSTS.update({route: recorded(route) for route in routes})
    try:
        yield SimpleNamespace(
            made=lambda route: [body for at, body in seen if at == route],
            hold=held.add,
            release=gate.set,
            refuse=refused.__setitem__,
            allow=refused.pop,
        )
    finally:
        gate.set()
        shell._POSTS.update(routes)


@pytest.fixture()
def gh(seeded, monkeypatch):
    """gh's view of one pull request, answered from the seed's host in memory: open and mergeable at
    HEAD, with markup in its title. `gh["mergeable"]` is gh's word for it, which a test changes."""
    seed = seeded()
    said = {"mergeable": "MERGEABLE"}

    def view(project, number):
        [pull] = [pull for pull in seed.host.pulls if pull["number"] == number]
        shown = pull | {"title": "Draw <b>the</b> page", "baseRefName": "main", "headRefOid": HEAD}
        return json.dumps(shown | said)

    monkeypatch.setattr(pulls, "_view", view)
    return said
