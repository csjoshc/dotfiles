// The List view: every task the filter leaves, as a row of a virtualised table — the state mark
// and label, id, title, repo, epic, agent and the last change. Rows run in column order, then by
// that stamp, newest first, the same order the drawer's arrows step in. A click on a row selects
// it and opens its drawer, as a click on a card does, and Enter on a focused row does the same.
import { TableVirtuoso } from "react-virtuoso";
import { order } from "../state/selectors.js";
import { openDrawer, select } from "../state/store.js";
import "./ListView.css";

// The header row's cells, in the columns' order.
const HEADS = ["State", "Id", "Title", "Repo", "Epic", "Agent", "Last activity"];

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
  const uids = order("list", state.group, tasks, state.epics, now, state.rules);
  const byUid = new Map(tasks.map((task) => [task.uid, task]));
  const rows = uids.map((uid) => byUid.get(uid)).filter(Boolean);
  const repos = new Map(state.repos.map((repo) => [repo.key, repo.name]));
  const epics = new Map(state.epics.map((epic) => [epic.key, epic.title]));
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
          {HEADS.map((name) => (
            <th key={name}>{name}</th>
          ))}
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
