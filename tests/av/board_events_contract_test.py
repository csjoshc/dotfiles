"""The board's event names, held equal on the server and in the client: `views.EVENTS`, the names the
client's stream listens for (av/web/src/live.js), the actions its reducer answers, and what
`deliver.publish` takes. Each is a literal on its own side, and a rename on one side alone
fails in silence in the browser. Behavioral: live.js is executed in node against a fake
EventSource, each fixture event is fired through the registered listener into the real
reducer, and the dispatch and the state change are observed - no client source is read."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from avlib import deliver, views
from avlib.board import repos
from avlib.routes import board_stream
from board_support import _issue, _shape

SRC = Path(__file__).resolve().parents[2] / "av/web/src"
OWN = {"open", "error"}  # the stream's own events, which no server names
NODE = shutil.which("node")

# The board live harness: stub the browser globals live.js and api.js read at import
# (`location`, `window`, `EventSource`), register its listeners, then fire one fixture
# payload per server event through them into the real reducer. Answers, as JSON on stdout:
# the listened names, and per event the action types dispatched and whether state changed.
LIVE_HARNESS = r"""
globalThis.location = { pathname: "/p/test" };
globalThis.window = { addEventListener() {}, removeEventListener() {} };
const sources = [];
class FakeEventSource {
  constructor(url) { this.url = url; this.listeners = new Map(); sources.push(this); }
  addEventListener(name, fn) { this.listeners.set(name, fn); }
  close() {}
}
globalThis.EventSource = FakeEventSource;

const [liveUrl, storeUrl] = process.argv.slice(2);
const { listen } = await import(liveUrl);
const store = await import(storeUrl);

const task = (uid, over = {}) => ({
  uid, repo: "r1", id: uid.split("/")[1], short: uid.split("/")[1], title: `Task ${uid}`,
  state: "ready", column: "todo", label: "Ready", request: null, epic: null,
  priority: 2, blocked: 0, created: "2026-11-01T00:00:00Z", updated: "2026-11-01T00:00:00Z",
  needs: [], dependents: [], ...over,
});
const REPO = { key: "r1", name: "north", error: "", findings: [] };
// One fixture payload per server event, in an order each builds on the last: snapshot
// seeds the board the task/agent/permission/removed events then move.
const PAYLOADS = {
  snapshot: { repos: [REPO], tasks: [task("r1/a")], epics: [], revision: 1 },
  task: { task: task("r1/b"), revision: 2 },
  agent: { task: task("r1/b", { title: "Agent moved it", state: "working", column: "working" }), revision: 3 },
  permission: { task: task("r1/b", { title: "Asking", request: { id: 99 } }), revision: 4 },
  activity: { uid: "r1/a", entry: { id: "e1", kind: "agent", text: "running" }, revision: 5 },
  epics: { epics: [{ key: "tour", title: "Tour", repos: ["r1"], done: 0, total: 1 }], revision: 6 },
  repo: { repo: { key: "r2", name: "east", error: "", findings: [] }, revision: 7 },
  removed: { uid: "r1/b", revision: 8 },
  restart: { restart: { state: "serving", version: "2", reason: "" }, serving: ["v2"] },
};

let state = store.initialState();
const dispatched = [];
const close = listen(
  (action) => { dispatched.push(action); state = store.reducer(state, action); },
  () => {},
);
const source = sources[0];
const results = {};
for (const [name, payload] of Object.entries(PAYLOADS)) {
  const before = state;
  const mark = dispatched.length;
  const handler = source.listeners.get(name);
  if (handler) handler({ data: JSON.stringify(payload) });
  results[name] = {
    actionTypes: dispatched.slice(mark).map((action) => action.type),
    changed: state !== before,
  };
}
console.log(JSON.stringify({ listened: [...source.listeners.keys()], results }));
close();
"""


@pytest.mark.pure
def test_new_epic_labelled_without_reload(tmp_path, monkeypatch):
    """A task's new epic lands on an open board: the epics event carries the lane, so the client draws
    it without a reload."""
    north = tmp_path / "north"
    north.mkdir()
    monkeypatch.setattr(repos, "registered", lambda: {north: "north"})
    monkeypatch.setattr(board_stream, "_LAST", {})
    monkeypatch.setattr(board_stream, "_EPICS", [])
    monkeypatch.setattr(board_stream, "_signed", lambda: "signed")
    sent: list[tuple[str, dict]] = []
    monkeypatch.setattr(deliver, "publish", lambda signed, event, payload: sent.append((event, payload)))
    board_stream.looked(north, _shape([_issue("nn-1")]), lambda project: None)
    sent.clear()
    epic = _issue("nn-epic", title="Onboarding tour", issue_type="epic")
    child = _issue("nn-1", deps=[("nn-epic", "parent-child")])
    board_stream.looked(north, _shape([epic, child]), lambda project: None)

    [payload] = [payload for event, payload in sent if event == "epics"]
    assert [lane["title"] for lane in payload["epics"]] == ["Onboarding tour"]
    assert payload["revision"] > 0
    # Every event of that look carries its sequence, so a client can order what it hears.
    assert all(payload["revision"] for _, payload in sent)


@pytest.mark.slow  # executes the client in node: a process start the pure tier must not pay
@pytest.mark.skipif(not NODE, reason="missing: node")
def test_the_client_hears_every_board_event_and_no_other(tmp_path):
    assert NODE
    script = tmp_path / "live_harness.mjs"
    script.write_text(LIVE_HARNESS)
    done = subprocess.run(
        [NODE, str(script), (SRC / "live.js").as_uri(), (SRC / "state/store.js").as_uri()],
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    heard = json.loads(done.stdout)

    # Both directions, executed: the stream listens for exactly the server's events
    # (beside its own open/error), so a rename or addition on either side fails here.
    assert set(heard["listened"]) - OWN == set(views.EVENTS)
    # And each listened event is handled: firing its fixture dispatched an action of
    # its own name and the reducer answered with a new state.
    for name in views.EVENTS:
        assert name in heard["results"], f"no fixture event fires {name}: add its payload to LIVE_HARNESS"
        result = heard["results"][name]
        assert result["actionTypes"] == [name], (name, result)
        assert result["changed"], f"the reducer does not handle {name}"

    # Registered explicitly: import alone registers nothing, and this test must not lean on an
    # earlier test's publish.
    deliver.register_board_events(views.EVENTS)
    for name in views.EVENTS:
        deliver.publish("a page nobody has open", name, {})
    with pytest.raises(ValueError, match="no page listens for renamed"):
        deliver.publish("a page nobody has open", "renamed", {})


def test_board_events_are_registered_at_the_publishing_entries_not_at_import():
    """Importing board_stream alone does not register board events with deliver; its
    publishing entries register them, at the entry, before they publish."""
    av = Path(__file__).resolve().parents[2] / "av"
    code = (
        f"import sys; sys.path.insert(0, r{str(av)!r})\n"
        "from avlib import deliver\n"
        "def accepted(event):\n"
        "    try:\n"
        "        deliver.publish('page', event, {})\n"
        "    except ValueError:\n"
        "        return False\n"
        "    return True\n"
        "print('before', accepted('restart'))\n"
        "from avlib.routes import board_stream\n"
        "print('after-import', accepted('restart'))\n"
        "board_stream.visibility({'state': 'idle', 'version': '', 'reason': ''}, [])\n"
        "print('after-visibility', accepted('restart'))\n"
    )
    # boundary reason: only a fresh interpreter proves what its imports registered
    done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == ["before False", "after-import False", "after-visibility True"]
