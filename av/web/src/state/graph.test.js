// The graph's layout, on task views shaped as the server sends them.
import { view } from "../test-views.js";
import { layout } from "./graph.js";

// A task as a view holds it: `needs` are uids of the tasks it waits on, `layer` the one the server sent.
const task = (id, needs = [], layer = 0) => view(`r/${id}`, { needs, layer });
const placed = (nodes) => Object.fromEntries(nodes.map((node) => [node.task.uid, node]));

describe("the graph's layout", () => {
  it("places each task at the layer the server sent, an epic's child after its epic", () => {
    const epic = task("e", [], 0);
    const child = task("c", [], 1);
    expect(placed(layout([epic, child]).nodes)["r/c"].layer).toBe(1);
  });

  it("a row within a layer sorts by uid, whatever the list's order", () => {
    const a = task("a", [], 0);
    const b = task("b", ["r/a"], 1);
    const c = task("c", ["r/a"], 1);
    const d = task("d", ["r/b", "r/c"], 2);
    const first = placed(layout([a, b, c, d]).nodes);
    const second = placed(layout([d, c, b, a]).nodes);
    for (const uid of Object.keys(first)) {
      expect(second[uid].layer).toBe(first[uid].layer);
      expect(second[uid].row).toBe(first[uid].row);
    }
    expect(first["r/b"].row).toBe(0);
    expect(first["r/c"].row).toBe(1);
  });

  it("answers one edge per dependency the shown tasks hold", () => {
    const a = task("a", [], 0);
    const b = task("b", ["r/a", "r/gone"], 1);
    const out = layout([a, b]);
    expect(out.edges).toEqual([{ from: "r/a", to: "r/b" }]);
    expect(out.layers).toBe(2);
    expect(out.rows).toBe(1);
  });

  it("counts layers up to the highest one shown, so a task past a layer the filter empties stays on the canvas", () => {
    const a = task("a", [], 0);
    const b = task("b", [], 2);
    expect(layout([a, b]).layers).toBe(3);
  });
});
