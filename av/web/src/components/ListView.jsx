// The List view: every task the filter leaves, as a row of a virtualised table - the state mark,
// its priority, id, title, labels, repo, epic, agent and the last change. By default rows run in
// bd's ready order (unblocked first, then priority, then oldest); a header press sorts by that
// column instead. A task that waits on another names its first blocker, and that name opens the
// blocker. The list can group by priority, epic or state, each group folded from its head and
// persisted like the board's lanes; the flat list is the default. The no-match line says what was
// filtered out and offers Clear and Widen.
import { useLayoutEffect, useState } from "react";
import { TableVirtuoso } from "react-virtuoso";
import { shortId } from "../state/names.js";
import {
  arranged,
  LIST_GROUPS,
  LIST_SORT,
  LIST_SORTS,
  listGroups,
  order,
} from "../state/selectors.js";
import {
  openDrawer,
  readListGroup,
  saveFolds,
  saveListGroup,
  select,
  setFilter,
  setFolds,
  setListSort,
  setQuery,
} from "../state/store.js";
import { DAY, HOUR, MINUTE, stamp } from "../state/time.js";
import "./ListView.css";

// The header row's cells, in the columns' order: each one's name and the sort it presses
// (selectors.LIST_SORTS). Labels have no order of their own, so their head is no button.
const HEADS = [
  { name: "State", by: "state" },
  { name: "Priority", by: "priority" },
  { name: "Id", by: "id" },
  { name: "Title", by: "title" },
  { name: "Labels" },
  { name: "Repo", by: "repo" },
  { name: "Epic", by: "epic" },
  { name: "Agent", by: "agent" },
  { name: "Last activity", by: "activity" },
];

const GROUP_NAMES = { none: "No grouping", priority: "Priority", epic: "Epic", state: "State" };

const ago = (value, now) => {
  const ms = now - Date.parse(value || "");
  if (!Number.isFinite(ms) || ms < MINUTE) return "just now";
  if (ms < HOUR) return `${Math.floor(ms / MINUTE)}m ago`;
  if (ms < DAY) return `${Math.floor(ms / HOUR)}h ago`;
  return `${Math.floor(ms / DAY)}d ago`;
};

// The table tells its size: the header's row plus every row drawn, group heads included. The id's
// column is as wide as the longest id shown, which it never cuts, and the state's as its widest
// pill.
const Table = ({ context, style, ...props }) => (
  <table
    id="list-table"
    aria-rowcount={context.count + 1}
    style={{ ...style, "--list-id": context.idWidth, "--list-state": context.stateWidth && `${context.stateWidth}px` }}
    {...props}
  />
);

// The rows are the tab stops; the scroller's own stop has nothing to say, so it leaves the order.
const Scroller = ({ context: _context, tabIndex: _stop, ...props }) => <div {...props} tabIndex={-1} />;

// The fold key of one group: the board's lanes share the folds map, under keys of their own.
const foldKey = (group, key) => `list:${group}:${key}`;
const opened = (folds, group, key) => folds?.[foldKey(group, key)] ?? true;

// The rows as drawn: group heads over their rows, a folded group's rows left out.
function entriesFor(rows, group, epics, folds) {
  const out = [];
  for (const one of listGroups(rows, group, epics)) {
    if (group !== "none") {
      out.push({ kind: "group", key: one.key, title: one.title, count: one.tasks.length, open: opened(folds, group, one.key) });
    }
    if (group === "none" || opened(folds, group, one.key)) for (const task of one.tasks) out.push({ kind: "row", task });
  }
  return out;
}

// The sort a press on `head` asks: its first way on a new column, the other way on the sorted one.
function sortFor(by, head) {
  if (by.by !== head.by) return { by: head.by, way: LIST_SORTS[head.by].first };
  return { by: head.by, way: by.way === "ascending" ? "descending" : "ascending" };
}

// What the filter left out, for the no-match line: each chosen facet and the search text.
function filteredOut(state) {
  const said = Object.entries(state.filters)
    .filter(([, value]) => value)
    .map(([field, value]) => `${field} ${value}`);
  if (state.query.trim()) said.push(`search "${state.query.trim()}"`);
  return said;
}

// Clear every facet and the search.
function clearFilters(state, dispatch) {
  for (const field of Object.keys(state.filters)) dispatch(setFilter(field, ""));
  dispatch(setQuery(""));
}

// Drop the narrowest active constraint: the search first, then the first chosen facet.
function widen(state, dispatch) {
  if (state.query) return dispatch(setQuery(""));
  const [field] = Object.entries(state.filters).find(([, value]) => value) ?? [];
  if (field) dispatch(setFilter(field, ""));
}

const NoMatch = ({ state, dispatch }) => {
  const said = filteredOut(state);
  return (
    <div id="list-no-match" className="board-state">
      <p>{said.length ? `No task matches the filter: ${said.join(", ")}.` : "No task matches the filter."}</p>
      {/* Announced as it changes, like the board's: a filter that leaves nothing says so unasked. */}
      <span id="list-no-match-totals" aria-live="polite">
        0 of {state.tasks.length} tasks
      </span>
      <button type="button" id="list-clear" onClick={() => clearFilters(state, dispatch)}>
        Clear
      </button>
      {(state.query || said.length > 1) && (
        <button type="button" id="list-widen" onClick={() => widen(state, dispatch)}>
          Widen
        </button>
      )}
    </div>
  );
};

// The row for one entry: a task takes focus, and Enter or a click opens it - a row only a mouse can
// open is a row with no way in. A group's head is a fold button instead. `context` is what ListView
// hands down: dispatch and the shared names and marks the cells read.
const Row = ({ item: entry, context: { dispatch, selected, heads, fold }, ...props }) => {
  if (entry.kind === "group") {
    return (
      <tr className="list-group-row" {...props}>
        <td colSpan={heads}>
          <button
            type="button"
            id={`list-group-${entry.key}`}
            className="list-group-head"
            aria-expanded={entry.open}
            onClick={() => fold(entry.key)}
          >
            <span className="list-group-arrow" aria-hidden="true">
              {entry.open ? "▾" : "▸"}
            </span>
            {entry.title || entry.key}
            <span className="list-group-count">{entry.count}</span>
          </button>
        </td>
      </tr>
    );
  }
  const task = entry.task;
  const open = () => {
    dispatch(select(task.uid));
    dispatch(openDrawer(task.uid));
  };
  const keyed = (event) => {
    if (event.key === "Enter") open();
  };
  return (
    <tr
      id={`row-${task.short}`}
      className="list-row"
      data-selected={selected === task.uid || undefined}
      aria-rowindex={Number(props["data-index"]) + 2}
      tabIndex={0}
      onClick={open}
      onKeyDown={keyed}
      {...props}
    />
  );
};

// The state cell: a pill, a press that opens the first blocker when there is one.
const StateCell = ({ task, send, allByUid, several }) => {
  if (!task.blocked_by) {
    return (
      <td title={task.label}>
        <span className="list-mark" data-state={task.state}>
          {task.label}
        </span>
      </td>
    );
  }
  const blocker = allByUid.get(task.blocked_by);
  const name = blocker ? shortId(blocker, several) : task.blocked_by.split("/").pop();
  // A waiting label already names its blocker; every other blocked state adds it here.
  const text = task.state === "waiting" ? task.label : `${task.label} · ${name}`;
  return (
    <td title={task.label}>
      <button
        type="button"
        className="list-mark list-blocked"
        data-state={task.state}
        data-blocker={task.blocked_by}
        title={`${task.blocked} task${task.blocked === 1 ? "" : "s"} block this one: open ${name}`}
        onClick={(event) => {
          event.stopPropagation();
          send(select(task.blocked_by));
          send(openDrawer(task.blocked_by));
        }}
      >
        {text}
      </button>
    </td>
  );
};

const PriorityCell = ({ task }) => (
  <td>
    {task.priority == null ? (
      "—"
    ) : (
      <span className="list-priority" data-priority={task.priority} title={`Priority ${task.priority} of 4`}>
        P{task.priority}
      </span>
    )}
    {task.ready && (
      <span className="list-ready" title="Ready to start">
        ready
      </span>
    )}
  </td>
);

const LabelsCell = ({ task }) => (
  <td className="list-labels" title={(task.labels ?? []).join(", ")}>
    {(task.labels ?? []).map((label) => (
      <span key={label} className="list-label">
        {label}
      </span>
    ))}
  </td>
);

const EpicCell = ({ task, titles }) =>
  task.epic && titles.get(task.epic) ? <td title={titles.get(task.epic)}>{titles.get(task.epic)}</td> : <td>—</td>;

const AgentCell = ({ task }) => <td>{task.agent?.label ?? "—"}</td>;

const ActivityCell = ({ task, now }) => (
  <td>
    <time dateTime={task.updated} title={stamp(task.updated)}>
      {ago(task.updated, now)}
    </time>
  </td>
);

// One entry's cells: a group head draws none (its row does), a task draws every column.
function Cells(_index, entry, { repos, epics, now, several, dispatch, allByUid }) {
  if (entry.kind === "group") return null;
  const task = entry.task;
  return (
    <>
      <StateCell task={task} send={dispatch} allByUid={allByUid} several={several} />
      <PriorityCell task={task} />
      <td>
        <code className="list-id" title={task.id}>
          {shortId(task, several)}
        </code>
      </td>
      <td className="list-title" title={task.title}>
        {task.title}
      </td>
      <LabelsCell task={task} />
      {several && <td>{repos.get(task.repo) ?? task.repo}</td>}
      <EpicCell task={task} titles={epics} />
      <AgentCell task={task} />
      <ActivityCell task={task} now={now} />
    </>
  );
}

// The sticky head: each column's name and arrow, a button for the columns that sort.
const HeaderRow = ({ heads, by, press }) => (
  <tr aria-rowindex={1}>
    {heads.map((head) => {
      const on = by.by === head.by;
      return (
        <th key={head.name} className={head.by ? `list-head-${head.by}` : undefined} aria-sort={on ? by.way : undefined}>
          {head.by ? (
            <button type="button" className="list-sort" onClick={() => press(head)}>
              {head.name}
              <span className="list-sort-arrow" aria-hidden="true">
                {on ? (by.way === "ascending" ? "▲" : "▼") : ""}
              </span>
            </button>
          ) : (
            head.name
          )}
        </th>
      );
    })}
  </tr>
);

/**
 * The width in px of the widest state pill for `labels`, or null before it is measured. The rows
 * are virtualised, so the pill that is widest may not be drawn: each distinct label is drawn once,
 * out of sight, in the pill's own class beside the table, and measured.
 */
function useWidestPill(labels) {
  const key = [...new Set(labels)].sort().join("\n");
  const [widest, setWidest] = useState(null);
  useLayoutEffect(() => {
    const probe = document.createElement("div");
    probe.style.cssText = "position: absolute; visibility: hidden; left: -9999px; top: 0";
    for (const label of key.split("\n")) {
      const mark = document.createElement("span");
      mark.className = "list-mark";
      mark.textContent = label;
      probe.append(mark, document.createElement("br"));
    }
    // Beside the table, so the pill takes the table's type, not the page's.
    (document.getElementById("list-table")?.parentElement ?? document.body).append(probe);
    const px = Math.max(0, ...[...probe.children].map((mark) => mark.getBoundingClientRect().width));
    probe.remove();
    setWidest(px ? Math.ceil(px) : null);
  }, [key]);
  return widest;
}

export function ListView({ state, dispatch, tasks, now }) {
  const by = state.listSort ?? LIST_SORT;
  // The rows run in the order the drawer's arrows step in: `order` sorts them as the header asks.
  const uids = order("list", state.group, tasks, state.epics, now, state.rules, arranged(state));
  const byUid = new Map(tasks.map((task) => [task.uid, task]));
  const allByUid = new Map(state.tasks.map((task) => [task.uid, task]));
  const repos = new Map(state.repos.map((repo) => [repo.key, repo.name]));
  const epics = new Map(state.epics.map((epic) => [epic.key, epic.title]));
  const rows = uids.map((uid) => byUid.get(uid)).filter(Boolean);
  const several = new Set(rows.map((task) => task.repo)).size > 1;
  const idWidth = Math.max(2, ...rows.map((task) => shortId(task, several).length));
  const stateWidth = useWidestPill(rows.map((task) => task.label ?? ""));
  const heads = several ? HEADS : HEADS.filter((head) => head.by !== "repo");
  // The List's grouping is the browser's own, kept across visits: the board's grouping is elsewhere.
  const [group, setGroup] = useState(() => readListGroup() ?? "none");
  const entries = entriesFor(rows, group, state.epics, state.folds);
  const fold = (key) => {
    const next = { ...state.folds, [foldKey(group, key)]: !opened(state.folds, group, key) };
    dispatch(setFolds(next));
    saveFolds(next);
  };
  const press = (head) => dispatch(setListSort(sortFor(by, head)));
  const pick = (value) => {
    setGroup(value);
    saveListGroup(value);
  };
  const context = {
    dispatch,
    selected: state.selected,
    repos,
    epics,
    now,
    several,
    allByUid,
    idWidth,
    stateWidth,
    count: entries.length,
    heads: heads.length,
    fold,
  };
  // An empty board is not a filter that matched nothing: say which it is.
  if (!rows.length && !state.tasks.length) {
    return (
      <p id="list-empty" className="board-state">
        No task is on the board yet.
      </p>
    );
  }
  if (!rows.length) return <NoMatch state={state} dispatch={dispatch} />;
  return (
    <div className="list-wrap">
      <div className="list-tools">
        <label htmlFor="list-group">Group by</label>
        <select id="list-group" value={group} onChange={(event) => pick(event.target.value)}>
          {LIST_GROUPS.map((key) => (
            <option key={key} value={key}>
              {GROUP_NAMES[key]}
            </option>
          ))}
        </select>
      </div>
      <TableVirtuoso
        className="list-view"
        data={entries}
        context={context}
        components={{ Table, TableRow: Row, Scroller }}
        fixedHeaderContent={() => <HeaderRow heads={heads} by={by} press={press} />}
        itemContent={Cells}
      />
    </div>
  );
}
