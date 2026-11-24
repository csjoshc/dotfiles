// The Graph view's placement, computed from the task views alone. A pure module: it imports
// nothing, changes no input. `layout(tasks)` answers each task's layer — the longest chain of
// prerequisites among the tasks given, by their blocks edges alone, where the server's board.layers
// counts parent-child edges too (graph.test.js names the gap) — and its row
// within the layer, plus one edge per dependency the shown tasks hold. Rows sort by uid, so the
// order of the list decides nothing.

export function layout(tasks) {
  const needs = new Map(tasks.map((task) => [task.uid, task.needs ?? []]));
  const depth = new Map();
  const path = new Set();
  const walk = (uid) => {
    if (!depth.has(uid)) {
      // In a cycle the edge back counts as no step, so the walk ends.
      path.add(uid);
      const before = needs.get(uid).filter((need) => needs.has(need) && !path.has(need));
      depth.set(uid, Math.max(0, ...before.map((need) => walk(need) + 1)));
      path.delete(uid);
    }
    return depth.get(uid);
  };
  // By uid, as the server walks by id: in a cycle the walk that starts first decides the layers.
  for (const uid of [...needs.keys()].sort()) walk(uid);

  const nodes = tasks.map((task) => ({ task, layer: depth.get(task.uid), row: 0 }));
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
