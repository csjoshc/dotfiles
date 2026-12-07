// The address codec: the part of the state the page's hash holds, and what a hand-edited or stale hash gives.
import * as store from "./store.js";
import { decode, encode } from "./url.js";

const { initialState, reducer } = store;

// What decode answers for an empty hash: the store's own defaults for what the address holds.
// An address that names no grouping yields no `group` key at all, so the store's default stands.
const DEFAULTS = {
  view: "board",
  filters: { state: "", repo: "", epic: "", agent: "", time: "" },
  query: "",
  drawer: null,
};

describe("the address", () => {
  it("decodes what it encodes", () => {
    const held = {
      view: "list",
      group: "epic",
      filters: { state: "needs_you", repo: "r1", epic: "onboarding tour", agent: "codex · 1a2b", time: "created-7d" },
      query: "repo:dot 50% a+b & c=d #1",
      drawer: { uid: "r1/dotfiles-1a4.10", part: "permission" },
    };

    const hash = encode({ ...initialState(), ...held });

    // Keys in one fixed order; a uid and a field:value term stay readable, and what would cut the hash is escaped.
    expect(hash).toBe(
      "view=list&group=epic&state=needs_you&repo=r1&epic=onboarding%20tour&agent=codex%20%C2%B7%201a2b" +
        "&time=created-7d&q=repo:dot%2050%25%20a%2Bb%20%26%20c%3Dd%20%231&task=r1/dotfiles-1a4.10&part=permission",
    );
    expect(decode(hash)).toEqual(held);
    // location.hash starts with the #.
    expect(decode(`#${hash}`)).toEqual(held);
  });

  it("falls back on unknown values", () => {
    expect(decode("view=kanban&time=bogus&zzz=1")).toEqual(DEFAULTS);
    // A state is a column, which only the server's rules name: decode keeps it, and the store drops
    // one the first snapshot's rules lack (store.test.js).
    expect(decode("state=bogus").filters.state).toBe("bogus");
    // Each unknown value falls back alone: what is good beside it stays.
    expect(decode("#view=graph&group=lanes&repo=r1&time=yesterday")).toEqual({
      ...DEFAULTS,
      view: "graph",
      filters: { ...DEFAULTS.filters, repo: "r1" },
    });
    // An unknown part still opens the drawer; a part with no task opens nothing.
    expect(decode("task=r1/a&part=sidebar").drawer).toEqual({ uid: "r1/a", part: null });
    expect(decode("part=reply&task=").drawer).toBeNull();
    // A key of Object itself is not a field, and a cut percent escape does not throw.
    const cut = decode("constructor=x&__proto__=y&q=%E0%A4%A&view=list");
    expect({ ...cut, query: "" }).toEqual({ ...DEFAULTS, view: "list" });
    expect(decode("")).toEqual(DEFAULTS);
    expect(decode("#")).toEqual(DEFAULTS);
  });

  it("gives back every value the store's actions set", () => {
    const held = ({ view, group, filters, query, drawer }) => ({ view, group, filters, query, drawer });
    const presses = [
      store.setView("board"),
      store.setView("list"),
      store.setView("graph"),
      store.setGroup("epic"),
      store.setGroup("none"),
      ...["todo", "working", "needs_you", "in_review", "done", ""].map((column) => store.setFilter("state", column)),
      store.setFilter("repo", "r2"),
      store.setFilter("epic", "tour"),
      store.setFilter("agent", "claude"),
      ...["created-today", "created-7d", "created-30d", "active-today", "active-7d", "active-30d", ""].map((time) =>
        store.setFilter("time", time),
      ),
      store.setQuery("state:review"),
      ...["head", "actions", "permission", "description", "ticket", "fields", "activity", "reply", "history"].map(
        (part) => store.openDrawer("r2/n-1", part),
      ),
      store.openDrawer("r2/n-2"),
      store.closeDrawer(),
    ];
    let state = initialState();
    for (const press of presses) {
      state = reducer(state, press);
      expect(decode(encode(state)), JSON.stringify(press)).toEqual(held(state));
    }
    expect(encode(state)).toBe("view=graph&group=none&repo=r2&epic=tour&agent=claude&q=state:review");
  });

  it("writes the grouping for the default state, and a fresh store starts from what the address holds", () => {
    expect(encode(initialState())).toBe("group=epic");
    expect(initialState(decode(""))).toEqual(initialState());

    const state = initialState(decode("#view=graph&repo=r1&task=r1/a"));
    expect(state.view).toBe("graph");
    expect(state.filters).toEqual({ state: "", repo: "r1", epic: "", agent: "", time: "" });
    expect(state.drawer).toEqual({ uid: "r1/a", part: null });
    expect(state.tasks).toEqual([]);
    // Nothing but the address's own keys is written: no selection, no zoom, no dialog.
    const presses = [store.select("r1/a"), store.setZoom(120), store.openDialog("help"), store.hover("r1/a")];
    const busy = presses.reduce(reducer, state);
    expect(encode(busy)).toBe("view=graph&group=epic&repo=r1&task=r1/a");
  });
});
