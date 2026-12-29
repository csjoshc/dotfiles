// The Graph view: tasks laid out by what they wait on — prerequisites before dependents, with one
// edge per dependency, each arrowed at its dependent — under the shared filter and selection.
// Roomy, the layers run left to right, the tasks no edge joins sit in rows under them, and the
// whole is centred in the view; under 520 px the layers run top to bottom, as the old board did.
// A click on a node selects it and opens its drawer. While a node's drawer is open its edges draw
// on top, lit, and every other node dims; the dimming ends with the drawer, and a selection the
// filter hides dims nothing. `graph.layout` from state/graph.js says each task's layer and row,
// and `graph.wide` the roomy columns.
// The done tasks stay out until "Show done" is pressed (the store's `graphDone`); a task that needs
// some says how many on its node. A roomy graph draws at full size, so every word reads, its
// columns top-aligned and the view at its top; one that shows whole at AUTO_SCALE or more is drawn
// that much smaller instead. "Fit to view" (the store's `graphFit`) draws it as small as it takes, down to
// MIN_SCALE.
import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { layout, ROOMY, wide, withoutDone } from "../state/graph.js";
import { shortId } from "../state/names.js";
import { openDrawer, select, setGraphDone, setGraphFit, setGraphWidth } from "../state/store.js";
import { NoMatch } from "./NoMatch.jsx";
import "./GraphView.css";

const NODE_W = 190;
const NODE_H = 64; // the node's three lines of small type, plus their gaps and borders
const NODE_GAP = 12; // between nodes of one layer
const LAYER_GAP_X = 48; // between layers, running right
const LAYER_GAP_Y = 24; // between layers, running down
const PAD = 18;
const HEAD_H = 28; // the unlinked tasks' heading, over their rows
const SECTION_GAP = 32; // between the linked columns and the unlinked rows
// The smallest scale a graph is fitted at unasked: under it the small type stops reading well.
const AUTO_SCALE = 0.8;
// The smallest scale "Fit to view" draws at: an overview, its words read again with the fit off.
const MIN_SCALE = 0.35;
// Canvas units past the scrolled viewport a node still draws in: enough that a scroll through a
// large graph does not show the canvas filling in behind the reader's eye.
const OVERSCAN = 480;

/**
 * Each node's box and the canvas that holds them, for the size the view has, with the nodes in
 * the order Tab walks them, and the scale they draw at. Rightward is `roomy`'s, at the largest
 * scale of 1 down to AUTO_SCALE (MIN_SCALE when `fit`) that shows the whole, else at 1 (at
 * MIN_SCALE when `fit`). Downward: a layer is a band, its nodes centred side by side and never
 * wider than the window gives the whole band, at full size.
 */
function places(placed, width, height, fit) {
  const { nodes, layers, rows } = placed;
  const vertical = width < ROOMY;
  if (!vertical) {
    // The unlinked rows rewrap at each width, so the largest scale that fits is searched for.
    const at = (scale) => ({ ...roomy(placed, width / scale, height / scale), vertical, scale });
    const fits = ({ whole, scale }) => whole.w + PAD * 2 <= width / scale && whole.h + PAD * 2 <= height / scale;
    let best = at(1);
    if (fits(best)) return best;
    let [low, high] = [fit ? MIN_SCALE : AUTO_SCALE, 1];
    const floor = at(low);
    if (!fits(floor)) return fit ? floor : best;
    best = floor;
    for (let step = 0; step < 8; step += 1) {
      const mid = (low + high) / 2;
      const drawn = at(mid);
      if (fits(drawn)) [best, low] = [drawn, mid];
      else high = mid;
    }
    return best;
  }
  const inLayer = new Map();
  for (const node of nodes) {
    const list = inLayer.get(node.layer) ?? [];
    list.push(node);
    inLayer.set(node.layer, list);
  }
  // A layer the filter emptied leaves no gap: the bands are the layers that hold a node, in order.
  const bandOf = new Map([...inLayer.keys()].sort((a, b) => a - b).map((layer, at) => [layer, at]));
  const at = new Map();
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
      y: PAD + bandOf.get(node.layer) * (NODE_H + LAYER_GAP_Y),
      w,
    });
  }
  return { at, canvas, vertical, head: null, ordered: nodes, scale: 1 };
}

/**
 * Rightward: the linked tasks in columns, a column's nodes centred on the tallest while the whole
 * fits the view's height and top-aligned when it does not (centred, a short first column would
 * open mid-canvas with the taller ones cut off above it), and under them the unlinked tasks in rows as wide as the window holds, under a heading. The whole is centred
 * in the view when it is smaller, and starts at the padding when it is larger, so a scroll reaches
 * every node.
 */
function roomy(placed, width, height) {
  const { columns, loose } = wide(placed);
  const pitch = NODE_W + LAYER_GAP_X;
  const tall = Math.max(0, ...columns.map((list) => list.length));
  const linked = {
    w: columns.length ? columns.length * pitch - LAYER_GAP_X : 0,
    h: tall ? tall * (NODE_H + NODE_GAP) - NODE_GAP : 0,
  };
  const across = Math.max(1, Math.min(loose.length, Math.floor((width - PAD * 2 + LAYER_GAP_X) / pitch)));
  const down = Math.ceil(loose.length / across);
  // The heading tells the rows from the columns: with no column there is nothing to tell apart.
  const heading = down && columns.length ? HEAD_H : 0;
  const grid = {
    w: loose.length ? across * pitch - LAYER_GAP_X : 0,
    h: down ? heading + down * (NODE_H + NODE_GAP) - NODE_GAP : 0,
  };
  const gap = linked.h && grid.h ? SECTION_GAP : 0;
  const whole = { w: Math.max(linked.w, grid.w), h: linked.h + gap + grid.h };
  const canvas = {
    width: Math.max(width, PAD * 2 + whole.w),
    height: Math.max(height, 180, PAD * 2 + whole.h),
  };
  const left = (canvas.width - whole.w) / 2;
  const top = (canvas.height - whole.h) / 2;
  const centred = PAD * 2 + whole.h <= height;
  const at = new Map();
  columns.forEach((list, column) => {
    const x = left + (whole.w - linked.w) / 2 + column * pitch;
    const y0 = top + (centred ? (linked.h - (list.length * (NODE_H + NODE_GAP) - NODE_GAP)) / 2 : 0);
    list.forEach((node, row) => at.set(node.task.uid, { x, y: y0 + row * (NODE_H + NODE_GAP), w: NODE_W }));
  });
  const gx = left + (whole.w - grid.w) / 2;
  const head = heading ? { x: gx, y: top + linked.h + gap } : null;
  const gy = top + linked.h + gap + heading;
  loose.forEach((node, i) => {
    at.set(node.task.uid, {
      x: gx + (i % across) * pitch,
      y: gy + Math.floor(i / across) * (NODE_H + NODE_GAP),
      w: NODE_W,
    });
  });
  return { at, canvas, head, whole, ordered: [...columns.flat(), ...loose] };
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

// What the view says beside the graph: an empty board, a filter that matched nothing, or every
// matching task done and hidden. Empty and no-match stay apart.
function notice(state, all, tasks) {
  if (!state.tasks.length) return "empty";
  if (!all.length) return "no-match";
  if (!tasks.length) return "all-done";
  return "";
}

// The tasks drawn, with the done ones folded out unless asked for, and how many each hides.
function shownTasks(all, graphDone) {
  return graphDone ? { tasks: all, folded: new Map() } : withoutDone(all);
}

// Each node's description, by uid: what it waits on and what waits on it, by id.
function saidMap(tasks, folded) {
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
  return new Map(
    tasks.map((task) => {
      const on = waits.get(task.uid).map((need) => ids.get(need));
      const by = waiters.get(task.uid).map((who) => ids.get(who));
      const parts = [];
      if (on.length) parts.push(`waits on ${on.join(", ")}`);
      if (by.length) parts.push(`${by.join(", ")} ${by.length > 1 ? "wait" : "waits"} on it`);
      const hidden = folded.get(task.uid);
      if (hidden) parts.push(`${hidden} done ${hidden > 1 ? "prerequisites" : "prerequisite"} hidden`);
      return [task.uid, parts.join("; ")];
    }),
  );
}

// The nodes the scrolled viewport (in canvas units, at its scale) holds, with overscan, plus any
// `always` holds: the selection and the drawer's task stay drawn wherever the scroll leaves them.
// An unmeasured view (the unit tests' stand-in) holds every node, as it did before windowing.
function windowed(ordered, at, view, always) {
  const all = new Set(ordered.map((node) => node.task.uid));
  if (!view.width || !view.height) return { nodes: ordered, uids: all };
  const scale = Math.max(view.scale, 0.01);
  const left = view.x / scale - OVERSCAN;
  const right = (view.x + view.width) / scale + OVERSCAN;
  const top = view.y / scale - OVERSCAN;
  const bottom = (view.y + view.height) / scale + OVERSCAN;
  const nodes = ordered.filter((node) => {
    const where = at.get(node.task.uid);
    return always.has(node.task.uid) || (where.x < right && where.x + where.w > left && where.y + NODE_H > top && where.y < bottom);
  });
  return { nodes, uids: new Set(nodes.map((node) => node.task.uid)) };
}

// The edges with an end still drawn, the spotlight's last so they lie on top.
function visibleEdges(edges, spot, uids) {
  return edges
    .filter((edge) => uids.has(edge.from) || uids.has(edge.to))
    .map((edge) => ({ ...edge, on: spot === edge.from || spot === edge.to }))
    .sort((a, b) => a.on - b.on);
}

const GraphNode = memo(function GraphNode({ node, where, dim, selected, said, hidden, several, onOpen, onFocus }) {
  const task = node.task;
  return (
    <button
      type="button"
      id={`node-${task.short}`}
      className={dim ? "graph-node graph-dim" : "graph-node"}
      data-state={task.state}
      aria-pressed={selected}
      aria-describedby={said ? `waits-${task.short}` : undefined}
      style={{ left: where.x, top: where.y, width: where.w, height: NODE_H }}
      title={task.title}
      onClick={() => onOpen(task.uid)}
      onFocus={(event) => onFocus(task.uid, event)}
    >
      <span className="graph-line">
        <code className="graph-id">{shortId(task, several)}</code>
        {hidden !== undefined && (
          <span className="graph-folded" aria-hidden="true">
            +{hidden} done
          </span>
        )}
      </span>
      <span className="graph-title">{task.title}</span>
      <span className="graph-state">{task.label}</span>
      {said && (
        <span id={`waits-${task.short}`} className="graph-waits" hidden>
          {said}
        </span>
      )}
    </button>
  );
});

export function GraphView({ state, dispatch, tasks: all }) {
  const box = useRef(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  const [scroll, setScroll] = useState({ x: 0, y: 0 });
  const [focused, setFocused] = useState(null);
  useEffect(() => {
    const element = box.current;
    if (!element) return undefined;
    let reported = 0;
    const read = () => {
      const width = element.clientWidth;
      const height = element.clientHeight;
      setSize((was) => (was.width === width && was.height === height ? was : { width, height }));
      if (width !== reported) {
        reported = width;
        dispatch(setGraphWidth(width));
      }
    };
    read();
    const observer = new ResizeObserver(read);
    observer.observe(element);
    return () => {
      observer.disconnect();
      if (reported !== 0) dispatch(setGraphWidth(0));
    };
  }, [dispatch]);

  const selected = state.selected;
  const done = useMemo(() => all.filter((task) => task.column === "done").length, [all]);
  const { tasks, folded } = useMemo(() => shownTasks(all, state.graphDone), [all, state.graphDone]);
  const note = notice(state, all, tasks);
  const several = useMemo(() => new Set(tasks.map((task) => task.repo)).size > 1, [tasks]);
  const placed = useMemo(() => layout(tasks), [tasks]);
  const fit = state.graphFit;
  const { at, canvas, vertical, head, ordered, scale } = useMemo(
    () => places(placed, size.width, size.height, fit),
    [placed, size.width, size.height, fit],
  );
  // On entry, and when the switches change what draws, the view scrolls to its top and across to
  // the first node Tab reaches: the top of the first column.
  const first = useRef(null);
  first.current = ordered.length ? at.get(ordered[0].task.uid) : null;
  const drawn = size.width > 0;
  useEffect(() => {
    const where = first.current;
    if (!drawn || !where || vertical) return;
    box.current?.scrollTo((where.x - PAD) * scale, 0);
    // Not on every draw: a live update or a resize leaves the scroll where the owner put it.
  }, [drawn, state.graphDone, fit]);
  // The spotlight is the drawer's task while it shows: a selection the filter hides, or one whose
  // drawer has closed, lights and dims nothing.
  const spot = state.drawer && at.has(state.drawer.uid) ? state.drawer.uid : null;
  // The focused node stays drawn too: windowing it away would drop the focus to the body.
  const always = useMemo(() => new Set([selected, spot, focused].filter(Boolean)), [selected, spot, focused]);
  const visible = useMemo(
    () => windowed(ordered, at, { width: size.width, height: size.height, scale, x: scroll.x, y: scroll.y }, always),
    [ordered, at, size.width, size.height, scale, scroll, always],
  );
  const edges = useMemo(() => visibleEdges(placed.edges, spot, visible.uids), [placed.edges, spot, visible.uids]);
  const open = useCallback(
    (uid) => {
      dispatch(select(uid));
      dispatch(openDrawer(uid));
    },
    [dispatch],
  );
  // The browser scrolls to a node taking focus only when it is wholly out of view, so a focused
  // one asks for the nearest edge itself, to be seen whole at any width.
  const shown = useCallback((uid, event) => {
    setFocused(uid);
    event.currentTarget.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, []);
  const shorts = useMemo(() => new Map(tasks.map((task) => [task.uid, task.short])), [tasks]);
  const saidBy = useMemo(() => saidMap(tasks, folded), [tasks, folded]);

  return (
    <div className="graph-wrap">
      <div className="graph-bar">
        {done > 0 && (
          <label className="graph-tool">
            <input
              type="checkbox"
              id="graph-done"
              checked={state.graphDone}
              onChange={(event) => dispatch(setGraphDone(event.target.checked))}
            />
            Show done ({done})
          </label>
        )}
        {!vertical && (
          <label className="graph-tool" title="Draw the graph smaller until all of it shows">
            <input
              type="checkbox"
              id="graph-fit"
              checked={fit}
              onChange={(event) => dispatch(setGraphFit(event.target.checked))}
            />
            Fit to view
          </label>
        )}
      </div>
      <div
        className="graph-view"
        ref={box}
        onScroll={(event) => setScroll({ x: event.currentTarget.scrollLeft, y: event.currentTarget.scrollTop })}
      >
        {note === "empty" && (
          <p id="graph-empty" className="board-state">
            No task is on the board yet.
          </p>
        )}
        {note === "no-match" && <NoMatch prefix="graph" state={state} dispatch={dispatch} />}
        {note === "all-done" && (
          <p id="graph-all-done" className="board-state">
            Every task here is done: Show done draws them.
          </p>
        )}
        <div className="graph-canvas" style={{ width: canvas.width * scale, height: canvas.height * scale }}>
          <div
            className="graph-plane"
            style={{ width: canvas.width, height: canvas.height, transform: scale < 1 ? `scale(${scale})` : undefined }}
          >
            <svg
              id="graph-svg"
              className="graph-edges"
              viewBox={`0 0 ${canvas.width} ${canvas.height}`}
              width={canvas.width}
              height={canvas.height}
              aria-hidden="true"
            >
              <defs>
                {/* A marker takes no colour from the edge it ends, so the lit edges have their own. */}
                {["graph-arrow", "graph-arrow-on"].map((id) => (
                  <marker key={id} id={id} markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" refX="7" refY="4" orient="auto">
                    <path d="M1 1L7 4L1 7" />
                  </marker>
                ))}
              </defs>
              {edges.map((edge) => (
                <path
                  key={`${edge.from}->${edge.to}`}
                  id={`edge-${shorts.get(edge.from)}-${shorts.get(edge.to)}`}
                  className={edge.on ? "graph-edge edge-on" : "graph-edge"}
                  d={bend(at.get(edge.from), at.get(edge.to), vertical)}
                  markerEnd={edge.on ? "url(#graph-arrow-on)" : "url(#graph-arrow)"}
                />
              ))}
            </svg>
            {head && (
              <p id="graph-loose-head" className="graph-loose-head" style={{ left: head.x, top: head.y }}>
                Not linked to another task
              </p>
            )}
            {visible.nodes.map((node) => (
              <GraphNode
                key={node.task.uid}
                node={node}
                where={at.get(node.task.uid)}
                dim={Boolean(spot && spot !== node.task.uid)}
                selected={selected === node.task.uid}
                said={saidBy.get(node.task.uid)}
                hidden={folded.get(node.task.uid)}
                several={several}
                onOpen={open}
                onFocus={shown}
              />
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
