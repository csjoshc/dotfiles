// A lane of the Board view: under epic grouping a section whose head holds the epic's title as the
// button that opens the epic's own bead, its done/total and a progress bar, over its five columns;
// ungrouped, the columns alone. The loose lane's head has no such button.
import { useId, useState } from "react";
import { Tooltip } from "@base-ui/react/tooltip";
import { Virtuoso } from "react-virtuoso";
import { doneDays } from "../rules.js";
import { NONE, columns } from "../state/selectors.js";
import { openDrawer } from "../state/store.js";
import { Card } from "./Card.jsx";

// The column element ids, one per column key, in column order.
export const COL_ID = {
  todo: "col-todo",
  working: "col-working",
  needs_you: "col-needs-you",
  in_review: "col-in-review",
  done: "col-done",
};
const NAMES = { todo: "To do", working: "Working", needs_you: "Needs you", in_review: "In review", done: "Done" };
// What each column's (i) says of the states it holds.
const TIPS = {
  todo: "Holds Ready, Waiting and Held tasks.",
  working: "Holds Starting and Working tasks.",
  needs_you: "Holds Needs you, Failed and Stopped tasks.",
  in_review: "Holds In review tasks.",
  done: "Holds Done and Cancelled tasks.",
};
// A column longer than this renders its cards through Virtuoso.
const VIRTUAL = 100;

function Column({ column, laneTasks, dispatch, chain, linked, selected, scrollParent, quickAdd, colPrefix, days }) {
  const [unfolded, setUnfolded] = useState(false);
  const { key, tasks: shown, older } = column;
  const colId = `${colPrefix}${COL_ID[key]}`;
  // Done is folded by default: only a selected task's own chain shows through the fold, at any age.
  let list = shown;
  let hidden = 0;
  if (key === "done") {
    const inShown = new Set(shown.map((task) => task.uid));
    const chainDone = laneTasks.filter(
      (task) => task.column === "done" && linked.has(task.uid) && !inShown.has(task.uid),
    );
    const folded = shown.filter((task) => linked.has(task.uid)).concat(chainDone);
    list = unfolded ? [...shown, ...chainDone] : folded;
    hidden = older - chainDone.length;
  }
  const count = key === "done" ? shown.length + older : shown.length;
  const bits = (task) => ({
    picked: task.uid === selected,
    tag:
      task.uid === selected
        ? ""
        : chain.needs.has(task.uid)
          ? "needs"
          : chain.dependents.has(task.uid)
            ? "needed by"
            : "",
    dimmed: Boolean(selected && task.uid !== selected && !linked.has(task.uid)),
  });
  return (
    <div className="col-wrap">
      <div className="col-head" id={`${colId}-head`} data-col={key}>
        <span className="col-bar" aria-hidden="true" />
        <span className="col-name">{NAMES[key]}</span>
        <span className="col-count">{count}</span>
        {/* The tip is the library's tooltip: drawn in the page's top layer and kept inside the
            window, where a box inside the scrolling view was cut at the view's edge. */}
        <Tooltip.Root>
          {/* A press leaves the tip up: the (i) does nothing else. */}
          <Tooltip.Trigger
            render={<span className="col-info" id={`${colId}-info`} aria-label={TIPS[key]} tabIndex={0} />}
            closeOnClick={false}
          >
            i
          </Tooltip.Trigger>
          <Tooltip.Portal>
            <Tooltip.Positioner side="bottom" align="end" sideOffset={6}>
              <Tooltip.Popup className="col-tip" id={`${colId}-tip`}>
                {TIPS[key]}
              </Tooltip.Popup>
            </Tooltip.Positioner>
          </Tooltip.Portal>
        </Tooltip.Root>
        {key === "done" && (
          <button
            type="button"
            className="col-fold"
            id={`${colId}-fold`}
            aria-expanded={unfolded}
            aria-controls={colId}
            onClick={() => setUnfolded((was) => !was)}
          >
            {unfolded ? "fold" : "show"}
          </button>
        )}
      </div>
      <div className={`col${key === "done" && !unfolded ? " folded" : ""}`} id={colId} data-col={key}>
        {quickAdd}
        {list.length > VIRTUAL ? (
          scrollParent ? (
            <Virtuoso
              customScrollParent={scrollParent}
              data={list}
              computeItemKey={(_, task) => task.uid}
              increaseViewportBy={64}
              // The wrapper keeps the .col gap between the cards the column draws.
              itemContent={(_, task) => (
                <div className="virt-item">
                  <Card task={task} dispatch={dispatch} {...bits(task)} />
                </div>
              )}
            />
          ) : null
        ) : (
          list.map((task) => <Card key={task.uid} task={task} dispatch={dispatch} {...bits(task)} />)
        )}
        {key === "done" && !unfolded && count > 0 && (
          <p className="fold-note">{shown.length} done in the last {days} days</p>
        )}
        {key === "done" && unfolded && hidden > 0 && <p className="fold-note">and {hidden} older in the List</p>}
      </div>
    </div>
  );
}

export function Lane({
  lane,
  grouped,
  entry,
  epicUid,
  epicShort,
  repoNames,
  dispatch,
  now,
  rules,
  chain,
  linked,
  selected,
  scrollParent,
  quickAdd,
}) {
  const { key, title, done, total, fraction, tasks } = lane;
  // The tail of the lane's ids. An epic's lane takes the short of the epic's own bead, which names
  // one task on the board: two epics' titles can come to one slug, or to none. An epic the store
  // holds no bead of (made since the last snapshot) takes an id React makes for this lane.
  const made = useId();
  const slug = key === NONE || key === "" ? "none" : (epicShort ?? made);
  // In lanes the column ids take the lane's id, so each is one element of the page and an
  // `aria-controls` names one; ungrouped they keep the bare col-<key> ids.
  const colPrefix = grouped ? `lane-${slug}-` : "";
  const body = (
    <div className="lane-cols">
      {columns(tasks, now, rules).map((column) => (
        <Column
          key={column.key}
          column={column}
          laneTasks={tasks}
          dispatch={dispatch}
          chain={chain}
          linked={linked}
          selected={selected}
          scrollParent={scrollParent}
          quickAdd={column.key === "todo" ? quickAdd(slug) : null}
          colPrefix={colPrefix}
          days={doneDays(rules)}
        />
      ))}
    </div>
  );
  if (!grouped) return body;
  const repos = entry ? entry.repos.map((repo) => repoNames.get(repo) ?? repo).join(", ") : "";
  return (
    <section className="lane" id={`lane-${slug}`}>
      <header className="lane-head" id={`lane-${slug}-head`}>
        {entry ? (
          <>
            <button
              type="button"
              className="lane-open"
              id={`lane-${slug}-open`}
              onClick={() => epicUid && dispatch(openDrawer(epicUid))}
            >
              {title}
            </button>
            <div
              className="lane-progress"
              id={`lane-${slug}-progress`}
              role="progressbar"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(fraction * 100)}
              title={`${done} of ${total} done`}
            >
              <i style={{ width: `${fraction * 100}%` }} />
            </div>
            <span className="lane-meta">
              {done}/{total} done{repos ? ` · ${repos}` : ""}
            </span>
          </>
        ) : (
          <>
            <h3 className="lane-title">No epic</h3>
            <span className="lane-meta">{tasks.length} loose</span>
          </>
        )}
      </header>
      {body}
    </section>
  );
}
