// The List view: every task the filter leaves, as a row of a virtualised table — the state mark
// and label, id, title, repo, epic, agent and the last change. Rows run by state in the board's
// column order, then by that stamp, newest first, the same order the drawer's arrows step in. A
// press on a column's header sorts the rows by that column, a second press the other way; the
// header says which with an arrow and aria-sort. A click on a row selects it and opens its
// drawer, as a click on a card does, and Enter on a focused row does the same.
import { useState } from "react";
import { TableVirtuoso } from "react-virtuoso";
import { order } from "../state/selectors.js";
import { openDrawer, select } from "../state/store.js";
import "./ListView.css";

// The header row's cells, in the columns' order: each one's name, the value its rows sort by
// (`value(task, names)`, "" for none), and the way its first press sorts. State sorts by the
// rows' board order, which `order` already gives them.
const HEADS = [
  { name: "State", value: null, first: "ascending" },
  { name: "Id", value: (task) => task.id, first: "ascending" },
  { name: "Title", value: (task) => task.title, first: "ascending" },
  { name: "Repo", value: (task, names) => names.repos.get(task.repo) ?? task.repo, first: "ascending" },
  { name: "Epic", value: (task, names) => (task.epic && names.epics.get(task.epic)) || "", first: "ascending" },
  { name: "Agent", value: (task) => task.agent?.label ?? "", first: "ascending" },
  { name: "Last activity", value: (task) => Date.parse(task.updated || "") || 0, first: "descending" },
];
const BY_DEFAULT = { name: "State", way: "ascending" };

const compare = (a, b) =>
  typeof a === "number" ? a - b : String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: "base" });

/**
 * The rows in the order the header asks: board order when it is by state, else by the column's
 * value, an empty one last whichever the way, and board order between equal values.
 */
function sorted(rows, by, names) {
  const head = HEADS.find((one) => one.name === by.name);
  const flip = by.way === "descending" ? -1 : 1;
  if (!head?.value) return flip === 1 ? rows : [...rows].reverse();
  const at = new Map(rows.map((task, index) => [task.uid, index]));
  const of = new Map(rows.map((task) => [task.uid, head.value(task, names)]));
  return [...rows].sort((a, b) => {
    const va = of.get(a.uid);
    const vb = of.get(b.uid);
    if ((va === "") !== (vb === "")) return va === "" ? 1 : -1;
    return flip * compare(va, vb) || at.get(a.uid) - at.get(b.uid);
  });
}

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

// `2026-11-20T19:04:55Z` reads `2026-11-20 19:04`; the cell keeps it as the stamp's tooltip.
const stamp = (value) => String(value).replace("T", " ").slice(0, 16);
const ago = (value, now) => {
  const ms = now - Date.parse(value || "");
  if (!Number.isFinite(ms) || ms < MINUTE) return "just now";
  if (ms < HOUR) return `${Math.floor(ms / MINUTE)}m ago`;
  if (ms < DAY) return `${Math.floor(ms / HOUR)}h ago`;
  return `${Math.floor(ms / DAY)}d ago`;
};

// The table tells its size: the header's row plus every task's, though only some draw.
const Table = ({ context, ...props }) => (
  <table id="list-table" aria-rowcount={context.count + 1} {...props} />
);

// The rows are the tab stops; the scroller's own stop has nothing to say, so it leaves the order.
const Scroller = ({ context: _context, tabIndex: _stop, ...props }) => <div {...props} tabIndex={-1} />;

// The row for one task: it takes focus, and Enter or a click opens it — a row only a mouse can
// open is a row with no way in. `context` is what ListView hands down: dispatch and the shared
// names and marks the cells read.
const Row = ({ item: task, context: { dispatch, selected }, ...props }) => {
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

export function ListView({ state, dispatch, tasks, now }) {
  const [by, setBy] = useState(BY_DEFAULT);
  const uids = order("list", state.group, tasks, state.epics, now, state.rules);
  const byUid = new Map(tasks.map((task) => [task.uid, task]));
  const repos = new Map(state.repos.map((repo) => [repo.key, repo.name]));
  const epics = new Map(state.epics.map((epic) => [epic.key, epic.title]));
  const rows = sorted(uids.map((uid) => byUid.get(uid)).filter(Boolean), by, { repos, epics });
  const press = (head) => () =>
    setBy((was) =>
      was.name === head.name
        ? { name: head.name, way: was.way === "ascending" ? "descending" : "ascending" }
        : { name: head.name, way: head.first },
    );
  const context = { dispatch, selected: state.selected, repos, epics, now, count: rows.length };

  if (!rows.length) {
    return (
      <p id="list-no-match" className="board-state">
        No task matches the filter.
      </p>
    );
  }
  return (
    <TableVirtuoso
      className="list-view"
      data={rows}
      context={context}
      components={{ Table, TableRow: Row, Scroller }}
      fixedHeaderContent={() => (
        <tr aria-rowindex={1}>
          {HEADS.map((head) => {
            const on = by.name === head.name;
            return (
              <th key={head.name} aria-sort={on ? by.way : undefined}>
                <button type="button" className="list-sort" onClick={press(head)}>
                  {head.name}
                  <span className="list-sort-arrow" aria-hidden="true">
                    {on ? (by.way === "ascending" ? "▲" : "▼") : ""}
                  </span>
                </button>
              </th>
            );
          })}
        </tr>
      )}
      itemContent={(_index, task, { repos: names, epics: titles, now: at }) => (
        <>
          <td>
            <span className="list-mark" data-state={task.state}>
              {task.label}
            </span>
          </td>
          <td>
            <code className="list-id" title={task.id}>
              {task.id}
            </code>
          </td>
          <td className="list-title">{task.title}</td>
          <td>{names.get(task.repo) ?? task.repo}</td>
          <td>{(task.epic && titles.get(task.epic)) || "—"}</td>
          <td>{task.agent?.label ?? "—"}</td>
          <td>
            <time dateTime={task.updated} title={stamp(task.updated)}>
              {ago(task.updated, at)}
            </time>
          </td>
        </>
      )}
    />
  );
}
