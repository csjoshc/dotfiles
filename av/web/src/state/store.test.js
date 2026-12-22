// The board's reducer: what each server event and each press does to the state.
import { view as makeView } from "../test-views.js";
import * as store from "./store.js";

const { initialState, reducer, taskOf } = store;

const view = (uid, more = {}) => makeView(uid, { title: `Task ${uid}`, ...more });
const board = (...tasks) => ({
  version: 1,
  repos: [{ key: "r1", name: "dotfiles", error: "", findings: [] }],
  tasks: tasks.map((task) => (typeof task === "string" ? view(task) : task)),
  epics: [],
});
// The state the actions leave, applied in order to a fresh one.
const after = (...actions) => actions.reduce(reducer, initialState());
const uids = (state) => state.tasks.map((task) => task.uid);

describe("server events", () => {
  it("replaces one task and keeps the others", () => {
    const before = after(store.snapshot(board("r1/a", "r1/b", "r1/c")));
    const changed = view("r1/b", { title: "Renamed", column: "working" });

    const state = reducer(before, store.task({ task: changed }));

    expect(uids(state)).toEqual(["r1/a", "r1/b", "r1/c"]);
    expect(state.tasks[1]).toBe(changed);
    expect(state.tasks[1]).not.toBe(before.tasks[1]);
    expect(state.tasks[0]).toBe(before.tasks[0]);
    expect(state.tasks[2]).toBe(before.tasks[2]);
    // A new list, so a selector memoised on it runs again; the state before is as it was.
    expect(state.tasks).not.toBe(before.tasks);
    expect(before.tasks[1].title).toBe("Task r1/b");

    // An agent event is the same upsert, and a task the board has not seen goes last.
    const added = view("r1/d");
    const grown = reducer(state, store.agent({ task: added }));
    expect(uids(grown)).toEqual(["r1/a", "r1/b", "r1/c", "r1/d"]);
    expect(grown.tasks[1]).toBe(changed);
    expect(taskOf(grown, "r1/d")).toBe(added);
    expect(taskOf(grown, "r1/zzz")).toBeUndefined();
  });

  it("a snapshot keeps the UI state", () => {
    const before = after(
      store.snapshot(board("r1/a", "r1/b")),
      store.setView("list"),
      store.setGroup("epic"),
      store.setFilter("repo", "r1"),
      store.setFilter("state", "needs_you"),
      store.setQuery("login"),
      store.select("r1/a"),
      store.openDrawer("r1/b", "reply"),
    );
    const next = board("r1/b", "r1/c", view("r1/a", { title: "Changed while away" }));
    next.epics = [{ key: "tour", title: "Onboarding tour", repos: ["r1"], done: 1, total: 3 }];

    const state = reducer(before, store.snapshot(next));

    expect(uids(state)).toEqual(["r1/b", "r1/c", "r1/a"]);
    expect(taskOf(state, "r1/a").title).toBe("Changed while away");
    expect(state.repos).toEqual([{ key: "r1", name: "dotfiles", error: "", findings: [] }]);
    expect(state.epics).toEqual([{ key: "tour", title: "Onboarding tour", repos: ["r1"], done: 1, total: 3 }]);
    expect(state.view).toBe("list");
    expect(state.group).toBe("epic");
    expect(state.filters).toEqual({ state: "needs_you", repo: "r1", epic: "", agent: "", time: "" });
    expect(state.query).toBe("login");
    expect(state.selected).toBe("r1/a");
    expect(state.drawer).toEqual({ uid: "r1/b", part: "reply" });
    // A press that changes nothing answers the state it was given, so nothing draws again.
    expect(reducer(state, store.setView("list"))).toBe(state);
    expect(reducer(state, store.setFilter("repo", "r1"))).toBe(state);
    expect(reducer(state, store.select("r1/a"))).toBe(state);
  });

  it("a snapshot holds the server's rules, and drops a state filter they do not name", () => {
    const rules = { columns: ["todo", "done"], done_days: 7, text_cap: 10_000 };
    // An address can name any state before the first snapshot says which columns there are.
    const typed = reducer(initialState({ filters: { ...initialState().filters, state: "bogus" } }),
      store.snapshot({ ...board("r1/a"), rules }));
    expect(typed.rules).toBe(rules);
    expect(typed.filters.state).toBe("");
    const kept = after(store.setFilter("state", "done"), store.snapshot({ ...board("r1/a"), rules }));
    expect(kept.filters.state).toBe("done");
    // A snapshot with no rules keeps the ones the state holds.
    expect(reducer(kept, store.snapshot(board("r1/a"))).rules).toBe(rules);
  });

  it("a reconnect updates restart information without replacing the same board revision", () => {
    const current = after(store.snapshot({ ...board("r1/a"), revision: 4 }));
    const status = { restart: { state: "restarting", version: "2", reason: "update" }, serving: ["1"] };
    const reconnected = reducer(current, store.snapshot({ ...board("r1/b"), revision: 4, ...status }));
    expect(reconnected.tasks).toBe(current.tasks);
    expect(reconnected.restart).toEqual(status.restart);
    expect(reconnected.serving).toEqual(status.serving);
    const stale = store.snapshot({ ...board("r1/b"), revision: 3, restart: { state: "idle" }, serving: [] });
    expect(reducer(reconnected, stale)).toBe(reconnected);
  });

  it("a restart event updates both fields", () => {
    const current = after(store.snapshot({ ...board("r1/a"), revision: 4 }));
    const status = { restart: { state: "restarting", version: "2", reason: "update" }, serving: ["1"] };
    const told = reducer(current, { type: "restart", payload: status });
    expect(told.restart).toEqual(status.restart);
    expect(told.serving).toEqual(status.serving);
    // A payload without serving is dropped by the same guard.
    expect(reducer(told, { type: "restart", payload: { restart: { state: "idle" } } })).toBe(told);
  });

  it("a stale snapshot at or below the applied revision is discarded", () => {
    const first = after(store.snapshot({ ...board("r1/a"), revision: 2 }));
    expect(first.revision).toBe(2);
    // An event lands while a fetch is in flight; the fetch that left first comes back behind it.
    const moved = reducer(first, store.task({ task: view("r1/a", { title: "Newer" }), revision: 4 }));
    expect(moved.revision).toBe(4);
    const stale = reducer(moved, store.snapshot({ ...board("r1/a"), revision: 3 }));
    expect(stale).toBe(moved);
    expect(taskOf(stale, "r1/a").title).toBe("Newer");
    // At the applied revision it lands only when it carries restart/serving (this one does not).
    expect(reducer(moved, store.snapshot({ ...board("r1/a"), revision: 4 }))).toBe(moved);
    // Above it lands, and the fetch's sequence takes over.
    const newer = reducer(moved, store.snapshot({ ...board("r1/a"), revision: 5 }));
    expect(taskOf(newer, "r1/a").title).toBe("Task r1/a");
    expect(newer.revision).toBe(5);
  });

  it("moves the epic lanes without a reload", () => {
    const loaded = after(store.snapshot(board("r1/a")));
    const lanes = [{ key: "tour", title: "Onboarding tour", repos: ["r1"], done: 0, total: 1 }];
    const state = reducer(loaded, store.epics({ epics: lanes }));
    expect(state.epics).toBe(lanes);
  });

  it("a reconnect forgets a removed task but keeps an unknown deep link", () => {
    const uid = "r1/a";
    const state = after(store.snapshot(board(uid)), store.select(uid), store.hover(uid), store.openDrawer(uid),
      store.detail(uid, { title: "Gone" }), store.openDialog("cancel", uid), store.snapshot(board()));
    expect([state.selected, state.hovered, state.drawer, state.detail, state.dialog]).toEqual(Array(5).fill(null));
    expect(after(store.openDrawer(uid), store.snapshot(board())).drawer?.uid).toBe(uid);
  });

  it("a removed task closes its drawer", () => {
    const before = after(
      store.snapshot(board("r1/a", "r1/b", "r1/c")),
      store.select("r1/b"),
      store.hover("r1/b"),
      store.openDrawer("r1/b", "activity"),
      store.detail("r1/b", { description_html: "<p>Why</p>" }),
      store.openDialog("cancel", "r1/b"),
    );

    // Another task going away leaves everything that points at this one.
    const other = reducer(before, store.removed({ uid: "r1/c" }));
    expect(uids(other)).toEqual(["r1/a", "r1/b"]);
    expect(other.selected).toBe("r1/b");
    expect(other.hovered).toBe("r1/b");
    expect(other.drawer).toEqual({ uid: "r1/b", part: "activity" });
    expect(other.detail).toEqual({ description_html: "<p>Why</p>" });
    expect(other.dialog).toEqual({ name: "cancel", uid: "r1/b", seed: null });

    const state = reducer(before, store.removed({ uid: "r1/b" }));
    expect(uids(state)).toEqual(["r1/a", "r1/c"]);
    expect(state.tasks[0]).toBe(before.tasks[0]);
    expect(state.tasks[1]).toBe(before.tasks[2]);
    expect(state.drawer).toBeNull();
    expect(state.detail).toBeNull();
    expect(state.selected).toBeNull();
    expect(state.hovered).toBeNull();
    expect(state.dialog).toBeNull();

    // The tasks after it moved up one place: an update of one still lands on it.
    const moved = reducer(state, store.task({ task: view("r1/c", { title: "Still me" }) }));
    expect(moved.tasks.map((task) => task.title)).toEqual(["Task r1/a", "Still me"]);
    // A task the board never had changes nothing.
    expect(reducer(state, store.removed({ uid: "r1/b" }))).toBe(state);
  });

  it("queues one notice per new request", () => {
    const asking = (uid, id) => view(uid, { column: "needs_you", request: { id, wants: "run a command" } });

    // A page load: the request was already open, so it is not news.
    const loaded = after(store.snapshot(board(asking("r1/a", "req-1"), "r1/b")));
    expect(loaded.notices).toEqual([]);
    // The request the board already holds, sent again as an event.
    const same = reducer(loaded, store.permission({ task: asking("r1/a", "req-1") }));
    expect(same.notices).toEqual([]);

    const second = asking("r1/a", "req-2");
    const state = reducer(same, store.permission({ task: second }));
    expect(state.notices).toEqual([{ uid: "r1/a", requestId: "req-2" }]);
    expect(taskOf(state, "r1/a")).toBe(second);
    const again = reducer(state, store.permission({ task: asking("r1/a", "req-2") }));
    expect(again.notices).toEqual([{ uid: "r1/a", requestId: "req-2" }]);

    // An id is new for its own task: another task may ask under the same one.
    const both = reducer(again, store.permission({ task: asking("r1/b", "req-2") }));
    expect(both.notices).toEqual([
      { uid: "r1/a", requestId: "req-2" },
      { uid: "r1/b", requestId: "req-2" },
    ]);
    // A replayed snapshot (a reconnect) holding a third request queues none and keeps what is queued.
    const replayed = reducer(both, store.snapshot(board(asking("r1/a", "req-3"), asking("r1/b", "req-2"))));
    expect(replayed.notices).toEqual(both.notices);
    // Shown, a notice leaves the queue, and the request it was about asks no second time.
    const shown = reducer(both, store.dismissNotice(both.notices[0]));
    expect(shown.notices).toEqual([{ uid: "r1/b", requestId: "req-2" }]);
    expect(reducer(shown, store.permission({ task: asking("r1/a", "req-2") })).notices).toEqual(shown.notices);
  });

  it("converges on the log as a message streams and an earlier tool call finishes", () => {
    const at = "2026-11-20T09:00:00Z";
    const call = {
      id: "row-1", at, kind: "tool", text: "Read file", tool: { id: "call-1", kind: "read", status: "pending" },
    };
    const chunk = { id: "row-2", at, kind: "agent", text: "Read" };
    const message = { ...chunk, text: "Read it." };
    const done = { ...call, tool: { ...call.tool, status: "completed" } };
    const another = { ...message, id: "row-3" };
    const heard = (entry) => store.activity({ uid: "r1/a", entry });

    const before = after(heard(call), heard(chunk));
    const streamed = reducer(before, heard(message));
    const finished = reducer(streamed, heard(done));
    expect(before.activity["r1/a"]).toEqual([call, chunk]);
    expect(streamed.activity["r1/a"]).toEqual([call, message]);
    expect(reducer(finished, heard(another)).activity["r1/a"]).toEqual([done, message, another]);
  });

  it("keeps the last 200 activity entries", () => {
    const entry = (n) => ({ id: `row-${n}`, at: 1000 + n, kind: "agent", text: `entry ${n}` });
    let state = after(store.snapshot(board("r1/a", "r1/b")));
    for (let n = 1; n <= 205; n += 1) state = reducer(state, store.activity({ uid: "r1/a", entry: entry(n) }));
    state = reducer(state, store.activity({ uid: "r1/b", entry: entry(1) }));

    expect(state.activity["r1/a"]).toEqual(Array.from({ length: 200 }, (_, at) => entry(6 + at)));
    expect(state.activity["r1/b"]).toEqual([entry(1)]);
  });

  it("every server event has an action under its own name", () => {
    const loaded = after(store.snapshot(board("r1/a")));
    const repo = { key: "r2", name: "notes", error: "Its tracker could not be read", findings: [] };
    // views.EVENTS on the server, each with a payload of the shape that event carries.
    const payloads = {
      snapshot: board("r1/a", "r1/b"),
      task: { task: view("r1/a", { title: "Renamed" }) },
      agent: { task: view("r1/a", { line: "Editing act.py" }) },
      permission: { task: view("r1/a", { request: { id: "req-1" } }) },
      removed: { uid: "r1/a" },
      repo: { repo },
      activity: { uid: "r1/a", entry: { id: "row-1", at: 1, kind: "agent", text: "hello" } },
      epics: { epics: [{ key: "tour", title: "Onboarding tour", repos: ["r1"], done: 0, total: 1 }] },
    };
    for (const [name, payload] of Object.entries(payloads)) {
      const action = store[name](payload);
      expect(action).toEqual({ type: name, payload });
      expect(reducer(loaded, action), name).not.toBe(loaded);
    }
    expect(reducer(loaded, { type: "renamed", payload: {} })).toBe(loaded);

    // A repo event adds a repo the board has not seen, and replaces one it has, findings included.
    const two = reducer(loaded, store.repo({ repo }));
    expect(two.repos.map((each) => each.key)).toEqual(["r1", "r2"]);
    expect(two.repos[0]).toBe(loaded.repos[0]);
    const finding = { uid: "r2/n-1", rule: "stale-claim", what: "Claimed 3 days ago", command: "", verb: "release" };
    const read = reducer(two, store.repo({ repo: { key: "r2", name: "notes", error: "", findings: [finding] } }));
    expect(read.repos).toEqual([
      { key: "r1", name: "dotfiles", error: "", findings: [] },
      { key: "r2", name: "notes", error: "", findings: [finding] },
    ]);
    expect(read.repos[0]).toBe(loaded.repos[0]);
  });
});

describe("the owner's presses", () => {
  it("the drawer's detail lives and dies with its drawer", () => {
    const loaded = after(store.snapshot(board("r1/a", "r1/b")));
    const detail = { description_html: "<p>Why</p>", history: [] };

    // No drawer is open: a late answer is dropped, and closing changes nothing.
    expect(reducer(loaded, store.detail("r1/a", detail)).detail).toBeNull();
    expect(reducer(loaded, store.closeDrawer())).toBe(loaded);

    const open = reducer(loaded, store.openDrawer("r1/a"));
    expect(open.drawer).toEqual({ uid: "r1/a", part: null });
    // task.json of another task, answered after the drawer moved on.
    expect(reducer(open, store.detail("r1/b", detail)).detail).toBeNull();
    const shown = reducer(open, store.detail("r1/a", detail));
    expect(shown.detail).toBe(detail);

    // The same task at another part keeps what was fetched; the task changing under it does too.
    const scrolled = reducer(shown, store.openDrawer("r1/a", "permission"));
    expect(scrolled.drawer).toEqual({ uid: "r1/a", part: "permission" });
    expect(scrolled.detail).toBe(detail);
    expect(reducer(scrolled, store.task({ task: view("r1/a", { title: "Renamed" }) })).detail).toBe(detail);
    // Opening the same place again is still a press: the drawer is a new object, so it scrolls there again.
    const pressed = reducer(scrolled, store.openDrawer("r1/a", "permission"));
    expect(pressed.drawer).toEqual(scrolled.drawer);
    expect(pressed.drawer).not.toBe(scrolled.drawer);

    expect(reducer(scrolled, store.openDrawer("r1/b")).detail).toBeNull();
    const closed = reducer(scrolled, store.closeDrawer());
    expect(closed.drawer).toBeNull();
    expect(closed.detail).toBeNull();
  });

  it("a press is pending until it settles, and a refusal is kept until dismissed", () => {
    const loaded = after(store.snapshot(board("r1/a", "r1/b")));
    expect(loaded.pending).toEqual({});

    const presses = [store.pending("r1/a", "start"), store.pending("r1/a", "diff"), store.pending("r1/b", "stop")];
    const pressed = presses.reduce(reducer, loaded);
    expect(pressed.pending).toEqual({ "r1/a": ["start", "diff"], "r1/b": ["stop"] });
    // A second press of a button that is out changes nothing.
    expect(reducer(pressed, store.pending("r1/a", "start"))).toBe(pressed);

    const started = reducer(pressed, store.settled("r1/a", "start", "Started", true));
    expect(started.pending).toEqual({ "r1/a": ["diff"], "r1/b": ["stop"] });
    const done = reducer(started, store.settled("r1/a", "diff", "Opened", true));
    expect(done.pending).toEqual({ "r1/b": ["stop"] });
    // A success is kept with its sentence (marked done), so the press can confirm inline where it was pressed.
    expect(done.refusals).toEqual([
      { uid: "r1/a", verb: "start", said: "Started", done: true },
      { uid: "r1/a", verb: "diff", said: "Opened", done: true },
    ]);

    const refused = reducer(done, store.settled("r1/b", "stop", "The task is no longer working", false));
    expect(refused.pending).toEqual({});
    expect(refused.refusals).toEqual([
      { uid: "r1/a", verb: "start", said: "Started", done: true },
      { uid: "r1/a", verb: "diff", said: "Opened", done: true },
      { uid: "r1/b", verb: "stop", said: "The task is no longer working" },
    ]);

    // Pressing a refused button again takes its own refusal away: not its task's others, not its verb's.
    const three = [
      store.settled("r1/a", "stop", "Not working either", false),
      store.settled("r1/b", "resume", "Nothing to resume", false),
    ].reduce(reducer, refused);
    const retried = reducer(three, store.pending("r1/b", "stop"));
    expect(retried.pending).toEqual({ "r1/b": ["stop"] });
    expect(retried.refusals).toEqual([
      { uid: "r1/a", verb: "start", said: "Started", done: true },
      { uid: "r1/a", verb: "diff", said: "Opened", done: true },
      { uid: "r1/a", verb: "stop", said: "Not working either" },
      { uid: "r1/b", verb: "resume", said: "Nothing to resume" },
    ]);

    // Shown and closed, a refusal leaves, and the others stay.
    const dismissed = reducer(three, store.dismissNotice(three.refusals[2]));
    expect(dismissed.refusals).toEqual([
      { uid: "r1/a", verb: "start", said: "Started", done: true },
      { uid: "r1/a", verb: "diff", said: "Opened", done: true },
      { uid: "r1/a", verb: "stop", said: "Not working either" },
      { uid: "r1/b", verb: "resume", said: "Nothing to resume" },
    ]);
  });

  it("a success with no sentence clears the task's earlier confirmations, and no other's", () => {
    const loaded = after(store.snapshot(board("r1/a", "r1/b")));
    const reviewed = [
      store.settled("r1/a", "review", "Review was requested.", true),
      store.settled("r1/b", "review", "Review was requested.", true),
    ].reduce(reducer, loaded);
    expect(reviewed.refusals).toHaveLength(2);

    // Open succeeds with no sentence by design: the Review sentence beside the buttons would
    // otherwise stay as the latest confirmation after this press settled.
    const opened = reducer(reviewed, store.settled("r1/a", "open", "", true));
    expect(opened.refusals).toEqual([{ uid: "r1/b", verb: "review", said: "Review was requested.", done: true }]);
  });

  it("keeps a refusal the pressed view tells itself marked inline, and a press again still answers it", () => {
    const loaded = after(store.snapshot(board("r1/a")));
    const refused = [store.pending("r1/a", "release"), store.settled("r1/a", "release", "Held", false, true)].reduce(reducer, loaded);
    expect(refused.refusals).toEqual([{ uid: "r1/a", verb: "release", said: "Held", inline: true }]);
    expect(reducer(refused, store.pending("r1/a", "release")).refusals).toEqual([]);
  });

  it("opens one dialog at a time, and holds the zoom and the alert switch it is given", () => {
    const fresh = initialState();
    expect(fresh.group).toBe("epic");
    expect(fresh.dialog).toBeNull();
    expect(fresh.zoom).toBe(100);
    expect(fresh.alerts).toBe(true);

    const merge = reducer(fresh, store.openDialog("merge", "r1/a"));
    expect(merge.dialog).toEqual({ name: "merge", uid: "r1/a", seed: null });
    const help = reducer(merge, store.openDialog("help"));
    expect(help.dialog).toEqual({ name: "help", uid: null, seed: null });
    const seeded = reducer(
      help,
      store.openDialog("new-task", null, { repo: "dotfiles", parent: "dotfiles-abc" }),
    );
    expect(seeded.dialog).toEqual({
      name: "new-task",
      uid: null,
      seed: { repo: "dotfiles", parent: "dotfiles-abc" },
    });
    expect(reducer(seeded, store.closeDialog()).dialog).toBeNull();

    expect(reducer(fresh, store.setZoom(120)).zoom).toBe(120);
    expect(reducer(fresh, store.setAlerts(false)).alerts).toBe(false);
    expect(reducer(fresh, store.hover("r1/a")).hovered).toBe("r1/a");
    expect(reducer(fresh, store.select(null))).toBe(fresh);
  });

  it("prunes refusals, pending, notices and activity for tasks removed by removed or snapshot", () => {
    const asking = (uid, id) => view(uid, { column: "needs_you", request: { id, wants: "run" } });
    const loaded = after(
      store.snapshot(board("r1/a", "r1/b")),
      store.permission({ task: asking("r1/a", "req-a") }),
      store.permission({ task: asking("r1/b", "req-b") }),
      store.pending("r1/a", "start"),
      store.pending("r1/b", "stop"),
      store.settled("r1/a", "diff", "No diff", false),
      store.settled("r1/b", "diff", "Still here", false),
      store.activity({ uid: "r1/a", entry: { id: "e1", at: 1, kind: "agent", text: "a" } }),
      store.activity({ uid: "r1/b", entry: { id: "e2", at: 2, kind: "agent", text: "b" } }),
    );

    const afterRemoved = reducer(loaded, store.removed({ uid: "r1/a" }));
    expect(afterRemoved.pending).toEqual({ "r1/b": ["stop"] });
    expect(afterRemoved.refusals).toEqual([{ uid: "r1/b", verb: "diff", said: "Still here" }]);
    expect(afterRemoved.notices).toEqual([{ uid: "r1/b", requestId: "req-b" }]);
    expect(Object.keys(afterRemoved.activity)).toEqual(["r1/b"]);

    const afterSnap = reducer(loaded, store.snapshot(board("r1/b")));
    expect(afterSnap.pending).toEqual({ "r1/b": ["stop"] });
    expect(afterSnap.refusals).toEqual([{ uid: "r1/b", verb: "diff", said: "Still here" }]);
    expect(afterSnap.notices).toEqual([{ uid: "r1/b", requestId: "req-b" }]);
    expect(Object.keys(afterSnap.activity)).toEqual(["r1/b"]);
  });

  it("drops stale inline refusals for a repo's findings that are absent from an incoming repo event", () => {
    const f1 = { uid: "r1/a", rule: "stale-claim", what: "Stale", command: "bd release a", verb: "release" };
    const f2 = { uid: "r1/a", rule: "merged", what: "Merged", command: "bd close a", verb: "close" };
    const other = { uid: "r2/x", rule: "stale-claim", what: "Other", command: "bd release x", verb: "release" };
    const k1 = store.findingKey("r1", f1);
    const k2 = store.findingKey("r1", f2);
    const kOther = store.findingKey("r2", other);
    const loaded = after(
      store.snapshot({
        version: 1,
        repos: [
          { key: "r1", name: "dotfiles", error: "", findings: [f1, f2] },
          { key: "r2", name: "other", error: "", findings: [other] },
        ],
        tasks: [view("r1/a"), view("r2/x")],
        epics: [],
      }),
      store.settled(k1, "release", "Locked", false, true),
      store.settled(k2, "close", "Still open", false, true),
      store.settled(kOther, "release", "Other locked", false, true),
      store.settled("r1/a", "stop", "Toast stays", false, false),
    );

    // f1 is gone in the new repo event; f2 remains, and r2's finding and plain task toasts stay.
    const next = reducer(loaded, store.repo({ repo: { key: "r1", name: "dotfiles", error: "", findings: [f2] } }));
    expect(next.refusals).toEqual([
      { uid: k2, verb: "close", said: "Still open", inline: true },
      { uid: kOther, verb: "release", said: "Other locked", inline: true },
      { uid: "r1/a", verb: "stop", said: "Toast stays" },
    ]);
  });

  it("tracks measured graphWidth in the store and returns the same state when unchanged", () => {
    const fresh = initialState();
    expect(fresh.graphWidth).toBe(0);
    const wide = reducer(fresh, store.setGraphWidth(960));
    expect(wide.graphWidth).toBe(960);
    expect(reducer(wide, store.setGraphWidth(960))).toBe(wide);
  });
});
