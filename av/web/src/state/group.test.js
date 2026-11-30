// The grouping's default and its place in the address: a first visit groups By epic, every address
// the board writes names its grouping, and an address that names none leaves the default standing.
import * as store from "./store.js";
import { decode, encode } from "./url.js";

const { initialState, reducer } = store;

describe("the grouping", () => {
  it("a first visit groups by epic", () => {
    const fresh = initialState();
    expect(fresh.group).toBe("epic");
    // The plain board's address says what it shows.
    expect(encode(fresh)).toBe("group=epic");
    expect(initialState(decode("group=epic")).group).toBe("epic");
  });

  it("a pick of no grouping is kept in the address", () => {
    const picked = reducer(initialState(), store.setGroup("none"));

    expect(encode(picked)).toBe("group=none");
    // A reload or a link from that address starts ungrouped.
    expect(initialState(decode("group=none")).group).toBe("none");
  });

  it("the address always names the grouping", () => {
    const none = reducer(initialState(), store.setGroup("none"));
    expect(encode(none)).toBe("group=none");
    const picked = reducer(none, store.setGroup("epic"));

    expect(encode(picked)).toBe("group=epic");
    expect(initialState(decode(encode(picked))).group).toBe("epic");
  });

  it("an address that names no grouping leaves the default", () => {
    // No group key at all, and a word the board does not know, each beside a view and a repo it does.
    for (const hash of ["view=list&repo=r1", "#view=list&repo=r1&group=lanes"]) {
      const decoded = decode(hash);
      expect(decoded).not.toHaveProperty("group");
      const state = initialState(decoded);
      expect(state.group).toBe("epic");
      expect(state.view).toBe("list");
      expect(state.filters.repo).toBe("r1");
    }
  });
});
