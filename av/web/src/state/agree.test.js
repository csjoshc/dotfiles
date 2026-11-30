// The address codec and the selectors each hold a copy of the board's columns and time values,
// because neither may import, and the codec holds the parts the frame's drawer draws. This is the
// one place that holds the copies equal: a value the address did not know would drop a chosen
// filter, or the part a drawer opens at, from every link and reload with no error.
import { COLUMNS, TIMES } from "./selectors.js";
import { decode, encode } from "./url.js";

// The drawer's parts, in the order the frame draws them.
const PARTS = ["head", "actions", "permission", "description", "ticket", "fields", "activity", "reply", "history"];

const through = (over) => {
  const filters = { state: "", repo: "", epic: "", agent: "", time: "", ...over.filters };
  return decode(encode({ view: "board", group: "none", query: "", drawer: null, ...over, filters }));
};

describe("the address, the selectors and the frame", () => {
  it("agree on the columns, the time values and the drawer's parts", () => {
    // red-first: exempt the copies agree today; this holds them equal from here on
    expect(COLUMNS.map((state) => through({ filters: { state } }).filters.state)).toEqual(COLUMNS);
    expect(TIMES.map((time) => through({ filters: { time } }).filters.time)).toEqual(TIMES);
    const opened = PARTS.map((part) => through({ drawer: { uid: "north/north-1", part } }).drawer);
    expect(opened).toEqual(PARTS.map((part) => ({ uid: "north/north-1", part })));
    // Five columns, six time values and nine parts: a list emptied by mistake would agree with anything.
    expect([COLUMNS.length, TIMES.length, PARTS.length]).toEqual([5, 6, 9]);
  });
});
