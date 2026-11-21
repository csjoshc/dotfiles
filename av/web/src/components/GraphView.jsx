// The Graph view: tasks laid out by what they wait on — prerequisites before dependents, with one
// edge per dependency — under the shared filter and selection. Roomy, the layers run left to
// right; under 520 px they run top to bottom, as the old board did. A click on a node selects it
// and opens its drawer. While a node's drawer is open its edges draw on top, lit and arrowed, and
// every other node dims; the dimming ends with the drawer, and a selection the filter hides dims
// nothing. `graph.layout` from state/graph.js says each task's layer and row.
import { useEffect, useRef, useState } from "react";
import { layout } from "../state/graph.js";
import { openDrawer, select } from "../state/store.js";
import "./GraphView.css";

// Under this width the graph turns: its layers run downward and a layer's nodes side by side.
const NARROW = 520;
const NODE_W = 190;
const NODE_H = 64; // the node's three lines of small type, plus their gaps and borders
const NODE_GAP = 12; // between nodes of one layer
const LAYER_GAP_X = 48; // between layers, running right
const LAYER_GAP_Y = 24; // between layers, running down
const PAD = 18;

/**
 * Each node's box and the canvas that holds them, for the width the view has. Rightward: a layer
 * is a column, its nodes centred vertically. Downward: a layer is a band, its nodes centred
 * side by side and never wider than the window gives the whole band.
 */
function places(placed, width) {
  const { nodes, layers, rows } = placed;
  const vertical = width < NARROW;
  const inLayer = new Map();
  for (const node of nodes) {
    const list = inLayer.get(node.layer) ?? [];
    list.push(node);
    inLayer.set(node.layer, list);
  }
  const at = new Map();
  if (vertical) {
    const room = Math.max(width - PAD * 2, 0);
    const w = Math.max(64, Math.min(176, (room - NODE_GAP * (rows - 1)) / Math.max(rows, 1)));
    // The canvas is as wide as the widest band, and every band is centred on it: a wider band than
    // the window puts its nodes at no negative offset, so a scroll reaches each.
    const widest = Math.max(
      0,
      ...[...inLayer.values()].map((list) => list.length * (w + NODE_GAP) - NODE_GAP),
    );
    const canvas = {
      width: Math.max(width, PAD * 2 + widest),
      height: PAD * 2 + layers * NODE_H + Math.max(0, layers - 1) * LAYER_GAP_Y,
    };
    for (const node of nodes) {
      const count = inLayer.get(node.layer).length;
      const band = count * (w + NODE_GAP) - NODE_GAP;
      at.set(node.task.uid, {
        x: (canvas.width - band) / 2 + node.row * (w + NODE_GAP),
        y: PAD + node.layer * (NODE_H + LAYER_GAP_Y),
        w,
      });
    }
    return { at, canvas, vertical };
  }
  const canvas = {
    width: Math.max(width, PAD * 2 + layers * NODE_W + Math.max(0, layers - 1) * LAYER_GAP_X),
    height: Math.max(180, PAD * 2 + rows * NODE_H + Math.max(0, rows - 1) * NODE_GAP),
  };
  for (const node of nodes) {
    const count = inLayer.get(node.layer).length;
    at.set(node.task.uid, {
      x: PAD + node.layer * (NODE_W + LAYER_GAP_X),
      y: (canvas.height - count * NODE_H - (count - 1) * NODE_GAP) / 2 + node.row * (NODE_H + NODE_GAP),
      w: NODE_W,
    });
  }
  return { at, canvas, vertical };
}

/** The edge between two boxes, as a cubic that leaves the head's side and lands on the tail's. */
function bend(a, b, vertical) {
  if (vertical) {
    const x1 = a.x + a.w / 2;
    const y1 = a.y + NODE_H;
    const x2 = b.x + b.w / 2;
    const y2 = b.y - 6;
    const my = (y1 + y2) / 2;
    return `M${x1},${y1} C${x1},${my} ${x2},${my} ${x2},${y2}`;
  }
  const x1 = a.x + a.w;
  const y1 = a.y + NODE_H / 2;
  const x2 = b.x - 6;
  const y2 = b.y + NODE_H / 2;
  const mx = (x1 + x2) / 2;
  return `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`;
}

export function GraphView({ state, dispatch, tasks }) {
  const box = useRef(null);
  const [wide, setWide] = useState(0);
  useEffect(() => {
    const element = box.current;
    if (!element) return undefined;
    const read = () => setWide(element.clientWidth);
    read();
    const observer = new ResizeObserver(read);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const selected = state.selected;
  const placed = layout(tasks);
  const { at, canvas, vertical } = places(placed, wide);
  // The spotlight is the drawer's task while it shows: a selection the filter hides, or one whose
  // drawer has closed, lights and dims nothing.
  const spot = state.drawer && at.has(state.drawer.uid) ? state.drawer.uid : null;
  const edges = placed.edges
    .map((edge) => ({ ...edge, on: spot === edge.from || spot === edge.to }))
    .sort((a, b) => a.on - b.on); // a selected node's edges draw last: on top
  const open = (uid) => () => {
    dispatch(select(uid));
    dispatch(openDrawer(uid));
  };
  // The browser scrolls to a node taking focus only when it is wholly out of view, so a focused
  // one asks for the nearest edge itself, to be seen whole at any width.
  const shown = (event) => {
    event.currentTarget.scrollIntoView({ block: "nearest", inline: "nearest" });
  };
  const shorts = new Map(tasks.map((task) => [task.uid, task.short]));

  // Each node's description says what it waits on and what waits on it, by id.
  const waits = new Map(tasks.map((task) => [task.uid, []]));
  const waiters = new Map(tasks.map((task) => [task.uid, []]));
  for (const task of tasks) {
    for (const need of task.needs ?? []) {
      if (waits.has(need)) {
        waits.get(task.uid).push(need);
        waiters.get(need).push(task.uid);
      }
    }
  }
  const ids = new Map(tasks.map((task) => [task.uid, task.id]));
  const tell = (uid) => {
    const on = waits.get(uid).map((need) => ids.get(need));
    const by = waiters.get(uid).map((who) => ids.get(who));
    const parts = [];
    if (on.length) parts.push(`waits on ${on.join(", ")}`);
    if (by.length) parts.push(`${by.join(", ")} ${by.length > 1 ? "wait" : "waits"} on it`);
    return parts.join("; ");
  };

  // Tab walks the nodes in the layout's order — band by band — not the task list's.
  const ordered = [...placed.nodes].sort((a, b) => a.layer - b.layer || a.row - b.row);

  return (
    <div className="graph-view" ref={box}>
      {!tasks.length && (
        <p id="graph-no-match" className="board-state">
          No task matches the filter.
        </p>
      )}
      <div className="graph-canvas" style={{ width: canvas.width, height: canvas.height }}>
        <svg
          id="graph-svg"
          className="graph-edges"
          viewBox={`0 0 ${canvas.width} ${canvas.height}`}
          width={canvas.width}
          height={canvas.height}
          aria-hidden="true"
        >
          <defs>
            <marker id="graph-arrow" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" refX="7" refY="4" orient="auto">
              <path d="M1 1L7 4L1 7" />
            </marker>
          </defs>
          {edges.map((edge) => (
            <path
              key={`${edge.from}->${edge.to}`}
              id={`edge-${shorts.get(edge.from)}-${shorts.get(edge.to)}`}
              className={edge.on ? "graph-edge edge-on" : "graph-edge"}
              d={bend(at.get(edge.from), at.get(edge.to), vertical)}
              markerEnd={edge.on ? "url(#graph-arrow)" : undefined}
            />
          ))}
        </svg>
        {ordered.map((node) => {
          const where = at.get(node.task.uid);
          const said = tell(node.task.uid);
          return (
            <button
              key={node.task.uid}
              type="button"
              id={`node-${node.task.short}`}
              className={spot && spot !== node.task.uid ? "graph-node graph-dim" : "graph-node"}
              data-state={node.task.state}
              aria-pressed={selected === node.task.uid}
              aria-describedby={said ? `waits-${node.task.short}` : undefined}
              style={{ left: where.x, top: where.y, width: where.w, height: NODE_H }}
              onClick={open(node.task.uid)}
              onFocus={shown}
            >
              <code className="graph-id">{node.task.id}</code>
              <span className="graph-title">{node.task.title}</span>
              <span className="graph-state">{node.task.label}</span>
              {said && (
                <span id={`waits-${node.task.short}`} className="graph-waits" hidden>
                  {said}
                </span>
              )}
            </button>
          );
        })}
      </div>
    </div>
  );
}
