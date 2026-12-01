// A lane of the Board view: under epic grouping a section whose head holds a fold for the lane, the
// epic's title as the button that opens the epic's own bead, its done/total and a progress bar, over
// its five columns; ungrouped, the columns alone. The loose lane's head has no such button, and no
// head at all on a board with no epic. Each column's head (its name, count and what it holds, said
// on hover) is drawn once over the columns: ungrouped by each column, grouped by the board for every
// lane at once (`ColumnHeads`).
import { useId, useLayoutEffect, useRef, useState } from "react";
import { Tooltip } from "@base-ui/react/tooltip";
import { Virtuoso } from "react-virtuoso";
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
// What each column's head says, on hover, of the states it holds.
const TIPS = {
  todo: "Holds Ready, Waiting and Held tasks.",
  working: "Holds Starting and Working tasks.",
  needs_you: "Holds Needs you, Failed and Stopped tasks.",
  in_review: "Holds In review tasks.",
  done: "Holds Done and Cancelled tasks.",
};
// A column longer than this renders its cards through Virtuoso.
const VIRTUAL = 100;
// The windows on which an ungrouped board's columns scroll on their own (BoardView.css): there a
// virtual column renders against its own element, elsewhere against the board's view.
const OWN_SCROLL = "(min-width: 64rem)";

// The element a column's cards scroll in: the column itself while its style scrolls it, else
// `fallback`. Read again when the window crosses OWN_SCROLL.
function useScroller(ref, fallback) {
  const [own, setOwn] = useState(null);
  useLayoutEffect(() => {
    const read = () => setOwn(getComputedStyle(ref.current).overflowY === "auto" ? ref.current : null);
    read();
    const wide = matchMedia(OWN_SCROLL);
    wide.addEventListener("change", read);
    return () => wide.removeEventListener("change", read);
  }, [ref]);
  return own ?? fallback;
}

// A column's head: its bar, its name and its count. What it holds is the head's tip, drawn by the
// library in the page's top layer and kept inside the window, where a box inside the scrolling view
// was cut at the view's edge; `aria-description` says it to a screen reader.
function ColumnHead({ colKey, colId, count }) {
  return (
    <Tooltip.Root>
      <Tooltip.Trigger
        render={<div className="col-head" id={`${colId}-head`} data-col={colKey} aria-description={TIPS[colKey]} />}
      >
        <span className="col-bar" aria-hidden="true" />
        <span className="col-name">{NAMES[colKey]}</span>
        <span className="col-count">{count}</span>
      </Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Positioner side="bottom" align="start" sideOffset={6} collisionPadding={8}>
          <Tooltip.Popup className="col-tip" id={`${colId}-tip`}>
            {TIPS[colKey]}
          </Tooltip.Popup>
        </Tooltip.Positioner>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}

// The five column heads over every lane of a grouped board, sticky at the view's top: the counts are
// the board's, and the ids the bare col-<key>-head of an ungrouped board.
export function ColumnHeads({ tasks, now, rules }) {
  return (
    <div className="lane-cols col-heads">
      {columns(tasks, now, rules).map(({ key, tasks: shown, older }) => (
        <ColumnHead key={key} colKey={key} colId={COL_ID[key]} count={shown.length + older} />
      ))}
    </div>
  );
}

function Column({ col: key, shown, older, laneTasks, dispatch, chain, linked, selected, relating, scrollParent, quickAdd, colPrefix, headed, epicTitles }) {
  const [unfolded, setUnfolded] = useState(false);
  const own = useRef(null);
  const scroller = useScroller(own, scrollParent);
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
    // Only a selection with a chain dims the rest: a task alone has nothing to set apart.
    dimmed: Boolean(relating && task.uid !== selected && !linked.has(task.uid)),
    epic: epicTitles?.get(task.epic) ?? "",
  });
  // Done's one caption, which agrees with its count: how many the fold hides and the press that
  // shows them, or, unfolded, how many are older than the column keeps and the press that folds it.
  // A Done with nothing hidden shows no caption: a bare press would unfold nothing.
  // One paragraph in both, at the column's top, so the button a press was on keeps the focus and
  // stays in reach of a long unfolded column.
  const hides = count - list.length;
  const caption = key === "done" && (unfolded || hides > 0) && (
    <p className="fold-note">
      {unfolded ? (hidden > 0 ? `${hidden} older in the List — ` : "") : hides > 0 ? `${hides} done · hidden — ` : ""}
      <button
        type="button"
        className="col-fold"
        id={`${colId}-fold`}
        aria-expanded={unfolded}
        aria-controls={colId}
        onClick={() => setUnfolded((was) => !was)}
      >
        {unfolded ? "Hide done" : "Show done"}
      </button>
    </p>
  );
  return (
    <div className="col-wrap">
      {headed && <ColumnHead colKey={key} colId={colId} count={count} />}
      <div className={`col${key === "done" && !unfolded ? " folded" : ""}`} id={colId} data-col={key} ref={own}>
        {(quickAdd || caption) && (
          <div className="col-top">
            {quickAdd}
            {caption}
          </div>
        )}
        {list.length > VIRTUAL ? (
          scroller ? (
            <Virtuoso
              customScrollParent={scroller}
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
      </div>
    </div>
  );
}

export function Lane({
  lane,
  grouped,
  headless,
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
  relating,
  scrollParent,
  quickAdd,
  epicTitles,
}) {
  const { key, title, done, total, fraction, tasks } = lane;
  const [open, setOpen] = useState(true);
  // The tail of the lane's ids. An epic's lane takes the short of the epic's own bead, which names
  // one task on the board: two epics' titles can come to one slug, or to none. An epic the store
  // holds no bead of (made since the last snapshot) takes an id React makes for this lane.
  const made = useId();
  const slug = key === NONE || key === "" ? "none" : (epicShort ?? made);
  // In lanes the column ids take the lane's id, so each is one element of the page and an
  // `aria-controls` names one; ungrouped they keep the bare col-<key> ids.
  const colPrefix = grouped ? `lane-${slug}-` : "";
  const body = (
    <div className="lane-cols" id={grouped ? `lane-${slug}-cols` : undefined} hidden={!open}>
      {columns(tasks, now, rules).map(({ key: col, tasks: shown, older }) => (
        <Column
          key={col}
          col={col}
          shown={shown}
          older={older}
          laneTasks={tasks}
          dispatch={dispatch}
          chain={chain}
          linked={linked}
          selected={selected}
          relating={relating}
          scrollParent={scrollParent}
          quickAdd={col === "todo" ? quickAdd(slug) : null}
          colPrefix={colPrefix}
          headed={!grouped}
          epicTitles={grouped ? null : epicTitles}
        />
      ))}
    </div>
  );
  if (!grouped) return body;
  const repos = entry ? entry.repos.map((repo) => repoNames.get(repo) ?? repo).join(", ") : "";
  return (
    <section className="lane" id={`lane-${slug}`}>
      {!headless && (
        <header className="lane-head" id={`lane-${slug}-head`}>
          {/* The lane's fold: its own button before the title, so the title keeps opening the epic. */}
          <button
            type="button"
            className="lane-toggle"
            id={`lane-${slug}-toggle`}
            aria-expanded={open}
            aria-controls={`lane-${slug}-cols`}
            aria-label={`${entry ? title : "No epic"}: its tasks`}
            onClick={() => setOpen((was) => !was)}
          >
            <svg viewBox="0 0 16 16" aria-hidden="true">
              <path d="M6 4l4 4-4 4" />
            </svg>
          </button>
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
      )}
      {body}
    </section>
  );
}
