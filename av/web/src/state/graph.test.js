// The graph's layout, on task views shaped as the server sends them.
import { layout } from "./graph.js";

// A task as a view holds it: `needs` are uids of the tasks it waits on.
const task = (id, needs = []) => ({ uid: `r/${id}`, id, needs });
const placed = (nodes) => Object.fromEntries(nodes.map((node) => [node.task.uid, node]));

describe("the graph's layout", () => {
  it("layers follow the longest chain", () => {
    // a has nothing before it, b waits on a, c on b, and loose d on nothing.
    const a = task("a");
    const b = task("b", ["r/a"]);
    const c = task("c", ["r/b"]);
    const d = task("d");
    const at = placed(layout([a, b, c, d]).nodes);
    expect(at["r/a"].layer).toBe(0);
    expect(at["r/b"].layer).toBe(1);
    expect(at["r/c"].layer).toBe(2);
    expect(at["r/d"].layer).toBe(0);
  });

  it("a cycle still places every task", () => {
    // a waits on b and b on a; c waits on b. The edge back counts as no step, so the walk ends
    // and each task is placed exactly once.
    const a = task("a", ["r/b"]);
    const b = task("b", ["r/a", "r/c"]);
    const c = task("c");
    const out = layout([a, b, c]);
    expect(out.nodes.map((node) => node.task.uid).sort()).toEqual(["r/a", "r/b", "r/c"]);
    expect(placed(out.nodes)["r/c"].layer).toBe(0);
  });

  it("a cycle's layers are the server's, whatever the order of the list", () => {
    // a waits on b and b on a. The server walks by id, so a starts the walk and b, its edge back
    // cut, is first.
    const a = task("a", ["r/b"]);
    const b = task("b", ["r/a"]);
    for (const list of [[a, b], [b, a]]) {
      const at = placed(layout(list).nodes);
      expect([at["r/a"].layer, at["r/b"].layer]).toEqual([1, 0]);
    }
  });

  it("layout does not depend on the order of the list", () => {
    const a = task("a");
    const b = task("b", ["r/a"]);
    const c = task("c", ["r/a"]);
    const d = task("d", ["r/b", "r/c"]);
    const first = placed(layout([a, b, c, d]).nodes);
    const second = placed(layout([d, c, b, a]).nodes);
    for (const uid of Object.keys(first)) {
      expect(second[uid].layer).toBe(first[uid].layer);
      expect(second[uid].row).toBe(first[uid].row);
    }
  });

  // Known limit: the server's board.layers is the authority and counts parent-child edges too, but a
  // task view carries no layer yet (views.task_view), so the layout still walks `needs` alone.
  it.fails("places each task at the layer the server sent, an epic's child after its epic", () => {
    const epic = { ...task("e"), layer: 0 };
    const child = { ...task("c"), layer: 1 };
    expect(placed(layout([epic, child]).nodes)["r/c"].layer).toBe(1);
  });
});
