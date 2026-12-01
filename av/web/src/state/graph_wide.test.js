// The roomy graph's arrangement: the linked tasks in columns by the server's layers, the unlinked
// ones apart, and a column ordered by what its nodes wait on.
import { view } from "../test-views.js";
import { layout, wide } from "./graph.js";

const task = (id, needs = [], layer = 0) => view(`r/${id}`, { needs, layer });
const ids = (nodes) => nodes.map((node) => node.task.id);

describe("the roomy graph's arrangement", () => {
  it("puts the tasks no edge joins apart, by uid, so they make no tall column", () => {
    const shown = [task("z"), task("a"), task("p"), task("q", ["r/p"], 1), task("m")];
    const { columns, loose } = wide(layout(shown));
    expect(columns.map(ids)).toEqual([["p"], ["q"]]);
    expect(ids(loose)).toEqual(["a", "m", "z"]);
  });

  it("leaves no empty column for a layer that holds no linked task", () => {
    // The filter hid layer 1: the dependent at layer 2 stands in the second column.
    const shown = [task("a"), task("c", ["r/a"], 2), task("lone", [], 1)];
    const { columns, loose } = wide(layout(shown));
    expect(columns.map(ids)).toEqual([["a"], ["c"]]);
    expect(ids(loose)).toEqual(["lone"]);
  });

  it("orders a column by where its prerequisites stand, so the edges cross less", () => {
    // By uid alone x would sit above w though x waits on b and w on a.
    const shown = [task("a"), task("b"), task("x", ["r/b"], 1), task("w", ["r/a"], 1)];
    const second = wide(layout(shown)).columns[1];
    expect(ids(second)).toEqual(["w", "x"]);
    const swapped = [task("a"), task("b"), task("w", ["r/b"], 1), task("x", ["r/a"], 1)];
    expect(ids(wide(layout(swapped)).columns[1])).toEqual(["x", "w"]);
  });

  it("is the same whatever the list's order", () => {
    const shown = [task("a"), task("b", ["r/a"], 1), task("c", ["r/a"], 1), task("d", ["r/b", "r/c"], 2), task("e")];
    const one = wide(layout(shown));
    const two = wide(layout([...shown].reverse()));
    expect(one.columns.map(ids)).toEqual(two.columns.map(ids));
    expect(ids(one.loose)).toEqual(ids(two.loose));
  });
});
