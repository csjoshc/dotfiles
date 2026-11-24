// The Graph view's placement, from the task views the server sends. A pure module: it imports
// nothing, changes no input. `layout(tasks)` places each task at the layer the server sent
// (board.layers, where an epic's child follows its epic) and answers its row within the layer,
// plus one edge per dependency the shown tasks hold. Rows sort by uid, so the order of the list
// decides nothing.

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
    layers: inLayer.size,
    rows: Math.max(0, ...[...inLayer.values()].map((list) => list.length)),
  };
}
