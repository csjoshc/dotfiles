// The List view: every task the filter leaves, as a row of a virtualised table — the state mark
// and label, id, title, repo, epic, agent and the last change. By default rows run by state in the
// order of the work (Needs you, Working, In review, Ready, Waiting, Done), then by that stamp,
// newest first. The title takes the width the other columns leave and is cut to one line; its
// cell, and the state's, hold the whole text as a tooltip. Ids lose the repo's prefix while one
// repo is shown. A press on a column's header sorts the
// rows by that column, a second press the other way; the header says which with an arrow and
// aria-sort. The sort is the store's (`listSort`, kept in the address), and the drawer's arrows
// step in the same order. A click on a row selects it and opens its drawer, as a click on a card
// does, and Enter on a focused row does the same.
import { TableVirtuoso } from "react-virtuoso";
import { brief, shortId } from "../state/names.js";
import { arranged, LIST_SORT, LIST_SORTS, order } from "../state/selectors.js";
import { openDrawer, select, setListSort } from "../state/store.js";
import "./ListView.css";

// The header row's cells, in the columns' order: each one's name and the sort it presses
// (selectors.LIST_SORTS).
const HEADS = [
  { name: "State", by: "state" },
  { name: "Id", by: "id" },
  { name: "Title", by: "title" },
  { name: "Repo", by: "repo" },
  { name: "Epic", by: "epic" },
  { name: "Agent", by: "agent" },
  { name: "Last activity", by: "activity" },
];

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

// The table tells its size: the header's row plus every task's, though only some draw. The id's
// column is as wide as the longest id shown, which it never cuts.
const Table = ({ context, style, ...props }) => (
  <table id="list-table" aria-rowcount={context.count + 1} style={{ ...style, "--list-id": context.idWidth }} {...props} />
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
  const by = state.listSort ?? LIST_SORT;
  // The rows run in the order the drawer's arrows step in: `order` sorts them as the header asks.
  const uids = order("list", state.group, tasks, state.epics, now, state.rules, arranged(state));
  const byUid = new Map(tasks.map((task) => [task.uid, task]));
  const repos = new Map(state.repos.map((repo) => [repo.key, repo.name]));
  const epics = new Map(state.epics.map((epic) => [epic.key, epic.title]));
  const rows = uids.map((uid) => byUid.get(uid)).filter(Boolean);
  const several = new Set(rows.map((task) => task.repo)).size > 1;
  const idWidth = Math.max(2, ...rows.map((task) => shortId(task, several).length));
  // A press on the sorted column turns its way; on another, sorts by it the way it first sorts.
  const press = (head) => () =>
    dispatch(
      setListSort(
        by.by === head.by
          ? { by: head.by, way: by.way === "ascending" ? "descending" : "ascending" }
          : { by: head.by, way: LIST_SORTS[head.by].first },
      ),
    );
  const context = { dispatch, selected: state.selected, repos, epics, now, several, idWidth, count: rows.length };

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
            const on = by.by === head.by;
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
      itemContent={(_index, task, { repos: names, epics: titles, now: at, several: whole }) => (
        <>
          <td title={task.label}>
            <span className="list-mark" data-state={task.state}>
              {brief(task.label)}
            </span>
          </td>
          <td>
            <code className="list-id" title={task.id}>
              {shortId(task, whole)}
            </code>
          </td>
          <td className="list-title" title={task.title}>
            {task.title}
          </td>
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
