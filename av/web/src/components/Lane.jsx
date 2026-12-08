// A lane of the Board view: under epic grouping a section whose head is one full-width band (a fold
// for the lane, the epic's title as the button that opens the epic's own bead, its progress, its
// done and open counts, Done's fold and a "+ Add task" press) over its five columns; ungrouped, the
// columns alone. The loose lane's band has no such button, and there is no band at all on a board with
// no epic. Each column's head (its name, count and what it holds, said on hover) is drawn once over
// the columns: ungrouped by each column, grouped by the board for every lane at once (`ColumnHeads`).
// A column with no card to draw in any lane is a slim rail, its name on its side; in a lane a column
// draws its first CAP cards, then a "Show N more".
import { useId, useLayoutEffect, useRef, useState } from "react";
import { Virtuoso } from "react-virtuoso";
import { COLUMN_STATES } from "../state/names.js";
import { NONE } from "../state/selectors.js";
import { openDrawer } from "../state/store.js";
import { Card } from "./Card.jsx";
import { Tip } from "./Tool.jsx";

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
const TIPS = Object.fromEntries(
  Object.entries(COLUMN_STATES).map(([key, states]) => [key, `Holds ${states.join(", ")} tasks.`]),
);
// A column longer than this renders its cards through Virtuoso.
const VIRTUAL = 100;
// How many cards a lane's column draws before its "Show N more".
export const CAP = 6;
// A grouped lane's Done, unfolded, says how many of its cards are older than the column keeps.
const olderCaption = (open, col) => (open && col.hidden > 0 ? `${col.hidden} older in the List · ` : "");
// The windows on which an ungrouped board's columns scroll on their own (BoardView.css): there a
// virtual column renders against its own element, elsewhere against the board's view.
const OWN_SCROLL = "(min-width: 64rem)";

/**
 * The cards a column draws of the tasks `columns` gave it, as `{list, hidden, count}`. Done is folded
 * unless `unfolded`: only the selection's chain (`linked`) shows through the fold, at any age, and
 * `hidden` is how many are older than the column keeps. `count` is the column's own count.
 */
export function drawnOf({ key, tasks: shown, older }, laneTasks, linked, unfolded) {
  if (key !== "done") return { list: shown, hidden: 0, count: shown.length };
  const inShown = new Set(shown.map((task) => task.uid));
  const chainDone = laneTasks.filter((task) => task.column === "done" && linked.has(task.uid) && !inShown.has(task.uid));
  const folded = shown.filter((task) => linked.has(task.uid)).concat(chainDone);
  return { list: unfolded ? [...shown, ...chainDone] : folded, hidden: older - chainDone.length, count: shown.length + older };
}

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

// A column's head: its bar, its name and its count, on its side while the column is a rail. What it
// holds is the head's tip, drawn by the library in the page's top layer and kept inside the window,
// where a box inside the scrolling view was cut at the view's edge; `aria-description` says it to a
// screen reader.
function ColumnHead({ colKey, colId, count, rail }) {
  return (
    <Tip
      tip={TIPS[colKey]}
      side="bottom"
      align="start"
      popupClassName="col-tip"
      popupId={`${colId}-tip`}
      render={<div className={`col-head${rail ? " rail" : ""}`} id={`${colId}-head`} data-col={colKey} />}
    >
      <span className="col-bar" aria-hidden="true" />
      <span className="col-name">{NAMES[colKey]}</span>
      <span className="col-count">{count}</span>
      {/* The visible key: a rail is too narrow for it, so its tooltip keeps the states there. */}
      {!rail && <span className="col-states">{COLUMN_STATES[colKey].join(" · ")}</span>}
    </Tip>
  );
}

// The five column heads over every lane of a grouped board, sticky at the view's top: the counts are
// the board's, and the ids the bare col-<key>-head of an ungrouped board. `fold` ({label, press}) is
// the board's Expand all / Collapse all, in the first column that is no rail.
export function ColumnHeads({ cols, rails, fold }) {
  const at = Math.max(0, cols.findIndex(({ key }) => !rails.has(key)));
  return (
    <div className="lane-cols col-heads">
      {cols.map(({ key, count }, i) => {
        const head = <ColumnHead key={key} colKey={key} colId={COL_ID[key]} count={count} rail={rails.has(key)} />;
        if (i !== at || !fold) return head;
        return (
          <div key={key} className="col-head-cell">
            {head}
            <button type="button" className="lanes-fold" id="lanes-fold" onClick={fold.press}>
              {fold.label}
            </button>
          </div>
        );
      })}
    </div>
  );
}

function Column({ col, dispatch, chain, linked, selected, relating, scrollParent, quickAdd, colPrefix, headed, epicTitles, marks, rail, capped, unfolded, onFold, bulk, onBulk }) {
  const { key, list, hidden, count } = col;
  const [more, setMore] = useState(false);
  const own = useRef(null);
  const scroller = useScroller(own, scrollParent);
  const colId = `${colPrefix}${COL_ID[key]}`;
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
    mark: marks.get(task.uid),
    checked: bulk?.has(task.uid) ?? false,
    onBulk,
  });
  // A lane's column draws CAP cards, and as many more as reach the selected one, so a key that steps
  // onto a card past the cap finds it drawn.
  const reach = list.findIndex((task) => task.uid === selected) + 1;
  const limit = capped && !more ? Math.max(CAP, reach) : list.length;
  const cards = list.slice(0, limit);
  // An ungrouped board's Done keeps its fold at its top, one paragraph that agrees with its count:
  // how many the fold hides and the press that shows them, or, unfolded, how many are older than the
  // column keeps and the press that folds it. A Done with nothing hidden shows no caption: a bare
  // press would unfold nothing. A grouped board's lanes hold theirs in their band.
  const hides = count - list.length;
  const caption = key === "done" && onFold && (unfolded || hides > 0) && (
    <p className="fold-note">
      {unfolded ? (hidden > 0 ? `${hidden} older in the List — ` : "") : hides > 0 ? `${hides} done · hidden — ` : ""}
      <button
        type="button"
        className="col-fold"
        id={`${colId}-fold`}
        aria-expanded={unfolded}
        aria-controls={colId}
        onClick={onFold}
      >
        {unfolded ? "Hide done" : "Show done"}
      </button>
    </p>
  );
  return (
    <div className={`col-wrap${rail ? " rail" : ""}`}>
      {headed && <ColumnHead colKey={key} colId={colId} count={count} rail={rail} />}
      <div className={`col${key === "done" && !unfolded ? " folded" : ""}`} id={colId} data-col={key} ref={own}>
        {(quickAdd || caption) && (
          <div className="col-top">
            {quickAdd}
            {caption}
          </div>
        )}
        {cards.length > VIRTUAL ? (
          scroller ? (
            <Virtuoso
              customScrollParent={scroller}
              data={cards}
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
          cards.map((task) => <Card key={task.uid} task={task} dispatch={dispatch} {...bits(task)} />)
        )}
        {capped && list.length > CAP && (more || limit < list.length) && (
          <button type="button" className="col-more" id={`${colId}-more`} onClick={() => setMore((was) => !was)}>
            {more ? "Show fewer" : `Show ${list.length - limit} more`}
          </button>
        )}
      </div>
    </div>
  );
}

// The lane's add: a "+ Add task" press in its band that opens the quick-add there.
function AddTask({ slug, quickAdd }) {
  const [adding, setAdding] = useState(false);
  if (adding) return <div className="lane-add">{quickAdd(slug, true)}</div>;
  return (
    <button type="button" className="lane-add-open" id={`lane-${slug}-add`} onClick={() => setAdding(true)}>
      + Add task
    </button>
  );
}

export function Lane({
  lane,
  cols,
  grouped,
  headless,
  entry,
  epicUid,
  epicShort,
  repos,
  dispatch,
  chain,
  linked,
  selected,
  relating,
  scrollParent,
  quickAdd,
  epicTitles,
  marks,
  rails,
  open,
  onToggle,
  doneOpen,
  onDone,
  bulk,
  onBulk,
}) {
  const { key, title, done, total, fraction } = lane;
  // The tail of the lane's ids. An epic's lane takes the short of the epic's own bead, which names
  // one task on the board: two epics' titles can come to one slug, or to none. An epic the store
  // holds no bead of (made since the last snapshot) takes an id React makes for this lane.
  const made = useId();
  const slug = key === NONE || key === "" ? "none" : (epicShort ?? made);
  // In lanes the column ids take the lane's id, so each is one element of the page and an
  // `aria-controls` names one; ungrouped they keep the bare col-<key> ids.
  const colPrefix = grouped ? `lane-${slug}-` : "";
  // The add sits in the band where there is one; a flat board and a board with no epic keep the
  // quick-add field at the top of To do.
  const banded = grouped && !headless;
  // An open lane with no card to draw (its Done folded) is its band alone, with no blank row under it.
  const bare = banded && cols.every((col) => col.list.length === 0);
  const body = (
    <div className="lane-cols" id={grouped ? `lane-${slug}-cols` : undefined} hidden={!open || bare}>
      {cols.map((col) => (
        <Column
          key={col.key}
          col={col}
          dispatch={dispatch}
          chain={chain}
          linked={linked}
          selected={selected}
          relating={relating}
          scrollParent={scrollParent}
          quickAdd={col.key === "todo" && !banded ? quickAdd(slug) : null}
          colPrefix={colPrefix}
          headed={!grouped}
          epicTitles={grouped ? null : epicTitles}
          marks={marks}
          rail={rails.has(col.key)}
          capped={grouped}
          unfolded={doneOpen}
          onFold={grouped ? null : onDone}
          bulk={bulk}
          onBulk={onBulk}
        />
      ))}
    </div>
  );
  if (!grouped) return body;
  const doneCol = cols.find((col) => col.key === "done");
  const finished = Boolean(entry) && total > 0 && done === total;
  const doneId = `${colPrefix}${COL_ID.done}`;
  return (
    <section className={`lane${open ? "" : " folded"}`} id={`lane-${slug}`}>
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
            onClick={onToggle}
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
                title={title}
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
                {done}/{total} done · {total - done} open{repos ? ` · ${repos}` : ""}
              </span>
            </>
          ) : (
            <>
              <h3 className="lane-title">No epic</h3>
              <span className="lane-meta">
                {total - done} open · {done} done
              </span>
            </>
          )}
          <span className="lane-end">
            {open && doneCol.count > 0 && (
              <span className="lane-done">
                {olderCaption(doneOpen, doneCol)}
                {doneCol.count} done ·{" "}
                <button
                  type="button"
                  className="col-fold"
                  id={`${doneId}-fold`}
                  aria-expanded={doneOpen}
                  aria-controls={doneId}
                  onClick={onDone}
                >
                  {doneOpen ? "Hide" : "Show"}
                </button>
              </span>
            )}
            {open && !finished && quickAdd(slug) && <AddTask slug={slug} quickAdd={quickAdd} />}
          </span>
        </header>
      )}
      {body}
    </section>
  );
}
