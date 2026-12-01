// The Graph view's placement, from the task views the server sends. A pure module: it imports
// nothing, changes no input. `layout(tasks)` places each task at the layer the server sent
// (board.layers, where an epic's child follows its epic) and answers its row within the layer,
// plus one edge per dependency the shown tasks hold. Rows sort by uid, so the order of the list
// decides nothing. `wide(placed)` arranges that for a roomy window: columns of the linked tasks,
// and the unlinked ones apart. `withoutDone(tasks)` leaves the finished tasks out, as the Graph does
// until the owner shows them.

// Under this width of its view the graph turns: its layers run downward, and Tab walks them band
// by band. From it up the graph is roomy, and `wide` arranges it.
export const ROOMY = 520;

export function layout(tasks) {
  const needs = new Map(tasks.map((task) => [task.uid, task.needs ?? []]));

  const nodes = tasks.map((task) => ({ task, layer: task.layer, row: 0 }));
  const inLayer = new Map();
  for (const node of nodes) {
    const list = inLayer.get(node.layer) ?? [];
    list.push(node);
    inLayer.set(node.layer, list);
  }
  for (const list of inLayer.values()) {
    list.sort((a, b) => a.task.uid.localeCompare(b.task.uid));
    list.forEach((node, at) => (node.row = at));
  }

  const edges = tasks
    .flatMap((task) =>
      (task.needs ?? []).filter((need) => needs.has(need)).map((need) => ({ from: need, to: task.uid })))
    .sort((a, b) => a.from.localeCompare(b.from) || a.to.localeCompare(b.to));
  return {
    nodes: nodes.sort((a, b) => a.layer - b.layer || a.row - b.row),
    edges,
    // The server's layers count the tasks a filter hides, so a shown layer can stand empty: the
    // canvas reaches the highest one, as GraphView places a node by its layer's number.
    layers: nodes.length ? Math.max(...nodes.map((node) => node.layer)) + 1 : 0,
    rows: Math.max(0, ...[...inLayer.values()].map((list) => list.length)),
  };
}

/**
 * The roomy graph's arrangement of a `layout`: the tasks an edge joins in columns, one per layer
 * the server sent that holds one of them (in the layers' order, no empty column between), and
 * the tasks no edge touches apart, by uid, so a board of unlinked tasks is not one tall column.
 * A column's order follows what each node waits on — the mean place of its prerequisites in the
 * columns before, measured from each column's middle — so edges cross less; ties, and a node
 * whose prerequisites are all hidden, go by uid.
 */
export function wide(placed) {
  const joined = new Set(placed.edges.flatMap((edge) => [edge.from, edge.to]));
  const before = new Map();
  for (const edge of placed.edges) {
    const list = before.get(edge.to) ?? [];
    list.push(edge.from);
    before.set(edge.to, list);
  }
  const byLayer = new Map();
  const loose = [];
  for (const node of placed.nodes) {
    if (!joined.has(node.task.uid)) {
      loose.push(node);
      continue;
    }
    const list = byLayer.get(node.layer) ?? [];
    list.push(node);
    byLayer.set(node.layer, list);
  }
  const place = new Map(); // uid -> its offset from its column's middle
  const columns = [...byLayer.keys()]
    .sort((a, b) => a - b)
    .map((layer) => {
      const list = byLayer.get(layer);
      const key = (node) => {
        const seen = (before.get(node.task.uid) ?? []).filter((uid) => place.has(uid));
        return seen.length ? seen.reduce((sum, uid) => sum + place.get(uid), 0) / seen.length : Infinity;
      };
      const keys = new Map(list.map((node) => [node.task.uid, key(node)]));
      list.sort((a, b) => {
        const ka = keys.get(a.task.uid);
        const kb = keys.get(b.task.uid);
        return ka === kb ? a.task.uid.localeCompare(b.task.uid) : ka < kb ? -1 : 1;
      });
      list.forEach((node, at) => place.set(node.task.uid, at - (list.length - 1) / 2));
      return list;
    });
  loose.sort((a, b) => a.task.uid.localeCompare(b.task.uid));
  return { columns, loose };
}

/**
 * The tasks the Graph shows while finished ones are hidden: every task not in the done column, in
 * its order, and `folded`, uid -> how many done tasks it needs, for the tasks that need one.
 */
export function withoutDone(tasks) {
  const done = new Set(tasks.filter((task) => task.column === "done").map((task) => task.uid));
  const folded = new Map();
  for (const task of tasks) {
    const count = (task.needs ?? []).filter((need) => done.has(need)).length;
    if (count && !done.has(task.uid)) folded.set(task.uid, count);
  }
  return { tasks: tasks.filter((task) => !done.has(task.uid)), folded };
}
