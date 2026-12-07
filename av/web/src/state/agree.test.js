// The address codec holds the parts the frame's drawer draws, and reads the time values from the
// selectors. This holds them equal: a value the address did not know would drop a chosen filter, or
// the part a drawer opens at, from every link and reload with no error. The columns are the server's
// (rules.js), and the address keeps any state it is given.
import { TIMES } from "./selectors.js";
import { decode, encode } from "./url.js";

// The board's columns as a snapshot's rules name them today.
const COLUMNS = ["todo", "working", "needs_you", "in_review", "done"];
// The drawer's parts, in the order the frame draws them.
const PARTS = ["head", "actions", "permission", "description", "ticket", "fields", "activity", "reply", "history"];

const through = (over) => {
  const filters = { state: "", repo: "", epic: "", agent: "", time: "", ...over.filters };
  return decode(encode({ view: "board", group: "none", query: "", drawer: null, ...over, filters }));
};

describe("the address, the selectors and the frame", () => {
  it("agree on the columns, the time values and the drawer's parts", () => {
    expect(COLUMNS.map((state) => through({ filters: { state } }).filters.state)).toEqual(COLUMNS);
    expect(TIMES.map((time) => through({ filters: { time } }).filters.time)).toEqual(TIMES);
    const opened = PARTS.map((part) => through({ drawer: { uid: "north/north-1", part } }).drawer);
    expect(opened).toEqual(PARTS.map((part) => ({ uid: "north/north-1", part })));
    // Six time values and nine parts: a list emptied by mistake would agree with anything.
    expect([TIMES.length, PARTS.length]).toEqual([6, 9]);
  });
});
