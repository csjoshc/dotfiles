// The Board view: five state columns of the tasks the filter leaves, split into epic lanes when the
// grouping asks, with the loose lane last (drawn even empty while no filter or search is on), a
// quick-add in each lane, a selection bar while the selected task has prerequisites or dependents (in
// the page's foot slot, `foot`, below the scrolling view), a welcome line on a board with no task yet,
// a warning for each shown repo the board cannot read, and a no-match line when the filter leaves
// nothing, with its totals and a press that clears the filter. Finished and idle epics start folded; each lane's fold is kept in localStorage.
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { actNow, createTask, runAction } from "../actions.js";
import { severalRepos, shortId } from "../state/names.js";
import { NONE, busyEpics, columns, laneOpened, lanes, related, shownRepos } from "../state/selectors.js";
import { clearBulk, saveFolds, select, setFolds, setFilter, setQuery, taskOf, toggleBulk } from "../state/store.js";
import { ColumnHeads, Lane, drawnOf } from "./Lane.jsx";
import "./BoardView.css";
import "./BoardCards.css";
import "./BoardChrome.css";

const EMPTY_CHAIN = { needs: new Set(), dependents: new Set() };
// The loose lane when no task is loose: it is drawn even empty, so the columns and the quick-add
// stand on an empty board too.
const LOOSE = { key: NONE, title: "No epic", done: 0, total: 0, fraction: 0, tasks: [] };
// A wide column's track and a rail's: --col-min and --col-max bound a column's width (BoardView.css).
// The bound leaves room beside a card on a sparse board for its summary.
const WIDE = "minmax(var(--col-min), var(--col-max))";
const RAIL = "2.5rem";

// The lanes' folds: `opened(lane)` says whether a lane is open, `fold(keys, open)` sets some.
// Persisted folds live in the store (`state.folds`); while a search or filter is on (`search`, the
// words of it; "" for none) every shown lane starts open and transient folds hold for that search alone.
function useFolds(stored, dispatch, busy, search) {
  const folds = stored ?? {};
  const [searched, setSearched] = useState({ at: "", folds: {} });
  const during = searched.at === search ? searched.folds : {};
  const fold = (keys, open) => {
    const set = Object.fromEntries(keys.map((key) => [key, open]));
    if (search) {
      setSearched({ at: search, folds: { ...during, ...set } });
      return;
    }
    const next = { ...folds, ...set };
    dispatch(setFolds(next));
    saveFolds(next);
  };
  const opened = (lane) => laneOpened(lane, folds, busy, { search, during });
  return { opened, fold };
}

// A one-line create at the top of a lane's To do: `repo` is the repo the create posts to, `parent` the
// bead id of the epic the task joins ("" for none), and `id` the prefix of its element ids. Given
// `repos` ({key, name} each), it carries a chip to pick the repo among them, `repo` first, and
// `label(name)` says the picked one.
function QuickAdd({ id, repo, parent, label, repos, focus = false }) {
  const [picked, setPicked] = useState(repo);
  const target = repos?.some(({ key }) => key === picked) ? picked : repo;
  const said = repos ? label(repos.find(({ key }) => key === target)?.name ?? target) : label;
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const sending = useRef(false);
  const submit = async () => {
    const title = text.trim();
    if (!title || sending.current) return;
    sending.current = true;
    const answer = await createTask({ repo: target, title, parent });
    sending.current = false;
    if (answer.done) {
      setText("");
      setError("");
    } else {
      setError(answer.said || "Nothing was created");
    }
  };
  return (
    <div className="quick-add">
      {repos && (
        <select
          id={`${id}-repo`}
          className="quick-add-repo"
          value={target}
          aria-label="The new task's repo"
          onChange={(event) => setPicked(event.target.value)}
        >
          {repos.map(({ key, name }) => (
            <option key={key} value={key}>
              {name}
            </option>
          ))}
        </select>
      )}
      <input
        id={`${id}-input`}
        type="text"
        // Opened by the band's "+ Add task" press: the field takes the focus the press had.
        autoFocus={focus}
        value={text}
        placeholder={said}
        aria-label={said}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.nativeEvent.isComposing) {
            event.preventDefault();
            void submit();
          }
        }}
      />
      {error && (
        <p id={`${id}-error`} className="quick-add-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

// The filter's way out: every facet and the search text emptied at once.
function clearFilters(filters, dispatch) {
  for (const field of Object.keys(filters)) dispatch(setFilter(field, ""));
  dispatch(setQuery(""));
}

function SelectionBar({ task, chain, dispatch }) {
  const needs = chain.needs.size;
  const dependents = chain.dependents.size;
  return (
    <div id="selection-bar">
      <code>{task.id}</code>
      <span>
        {needs} prerequisite{needs === 1 ? "" : "s"} · {dependents} dependent{dependents === 1 ? "" : "s"}
      </span>
      <button type="button" id="selection-bar-clear" onClick={() => dispatch(select(null))}>
        Clear
      </button>
    </div>
  );
}

// The checked tasks' actions: each runs the same press a card would, one at a time, and every item
// keeps its own answer, so one refusal does not hide the ones that ran. Cancel asks again inline.
function BulkBar({ state, dispatch }) {
  const tasks = state.bulk.map((uid) => taskOf(state, uid)).filter(Boolean);
  const [answers, setAnswers] = useState([]);
  const [cancel, setCancel] = useState(false);
  const [busy, setBusy] = useState(false);
  const run = async (verb) => {
    setBusy(true);
    setAnswers([]);
    const out = [];
    for (const task of tasks) {
      const answer = verb === "cancel" ? await actNow(task, verb) : await runAction(task, verb);
      out.push({ id: task.id, done: answer?.done === true, said: answer?.said || (answer?.done ? "" : "No answer") });
      setAnswers([...out]);
    }
    setBusy(false);
    setCancel(false);
  };
  return (
    <div id="bulk-bar">
      <strong>{tasks.length} selected</strong>
      <button id="bulk-start" type="button" className="av-button" disabled={busy} onClick={() => run("start")}>
        Start
      </button>
      <button id="bulk-stop" type="button" className="av-button" disabled={busy} onClick={() => run("stop")}>
        Stop
      </button>
      {cancel ? (
        <button id="bulk-cancel-confirm" type="button" className="av-button" disabled={busy} onClick={() => run("cancel")}>
          Confirm cancel {tasks.length}
        </button>
      ) : (
        <button id="bulk-cancel" type="button" className="av-button" disabled={busy} onClick={() => setCancel(true)}>
          Cancel
        </button>
      )}
      <button id="bulk-clear" type="button" onClick={() => dispatch(clearBulk())}>
        Clear
      </button>
      {answers.length > 0 && (
        <ul id="bulk-answers" aria-live="polite">
          {answers.map((each) => (
            <li key={each.id} data-ok={each.done}>
              <code>{each.id}</code> {each.done ? "done" : each.said}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// The bulk bar in the page's foot slot, or over the board when there is no slot: nothing for no check.
function BulkFoot({ state, dispatch, foot }) {
  if (!state.bulk.length) return null;
  const bar = <BulkBar state={state} dispatch={dispatch} />;
  return foot ? createPortal(bar, foot) : bar;
}

export function BoardView({ state, dispatch, tasks, now, foot = null }) {
  const canvas = useRef(null);
  // The scroller the virtual columns render against: the board view's own element.
  const [scrollParent, setScrollParent] = useState(null);
  useLayoutEffect(() => {
    setScrollParent(canvas.current?.closest(".board-view") ?? null);
  }, []);

  const all = state.tasks;
  const { group, selected, epics, repos, filters, query, rules } = state;
  const bulk = useMemo(() => new Set(state.bulk), [state.bulk]);
  const chain = useMemo(() => (selected ? related(all, selected) : EMPTY_CHAIN), [all, selected]);
  const linked = useMemo(() => new Set([...chain.needs, ...chain.dependents]), [chain]);
  const entries = useMemo(() => new Map(epics.map((entry) => [entry.key, entry])), [epics]);
  const epicTitles = useMemo(() => new Map(epics.map(({ key, title }) => [key, title])), [epics]);
  // The repos the filter shows that the board could not read: each says so above the lanes.
  const unread = shownRepos(state).filter((repo) => repo.error);
  const repoNames = useMemo(() => new Map(repos.map((repo) => [repo.key, repo.name])), [repos]);
  // One repo shown: ids drop its prefix, and the bands do not name it.
  const oneRepo = !severalRepos({ filters, repos });
  // What each card shows of its id and of what it waits on, one object a task while the board's tasks
  // stay the same, so a memoised card is not drawn again: `id` the id it shows, `blockers` the open
  // tasks it waits on ({id, title}, each id without its repo's prefix).
  const marks = useMemo(() => {
    const byUid = new Map(all.map((task) => [task.uid, task]));
    // A need the board holds no view of (its repo is not shown) is named by its uid's bead id.
    const unseen = (uid) => ({ repo: uid.split("/")[0], id: uid.slice(uid.indexOf("/") + 1), short: "", title: "", column: "" });
    return new Map(
      all.map((task) => {
        const blockers =
          task.state === "waiting"
            ? (task.needs ?? [])
                .map((uid) => byUid.get(uid) ?? unseen(uid))
                .filter((need) => need.column !== "done")
                .map((need) => ({ id: shortId(need, false), title: need.title }))
            : [];
        return [task.uid, { id: shortId(task, !oneRepo), blockers }];
      }),
    );
  }, [all, oneRepo]);
  // A search or a filter other than the page's repo narrows the board to the lanes it matches.
  const filtering = query.trim() !== "" || Object.entries(filters).some(([field, value]) => value && field !== "repo");
  const rows = useMemo(() => {
    if (group !== "epic") return [{ key: "", title: "", done: 0, total: 0, fraction: 0, tasks }];
    const found = lanes(tasks, epics, all);
    if (!found.some((lane) => lane.key === NONE) && (!filtering || found.length === 0)) found.push(LOOSE);
    return found;
  }, [group, tasks, epics, all, filtering]);
  const selectedTask = selected ? taskOf(state, selected) : null;
  // A selection sets its chain apart only when it has one: then the bar counts it and the rest dims.
  const relating = Boolean(selectedTask) && linked.size > 0;
  const grouped = group === "epic";
  // A board with no epic draws its one lane with no head: "No epic" would name what no task has.
  const headless = grouped && rows.length === 1 && rows[0].key === NONE;

  // The epics with a task at work among all the board's tasks: an epic without one is idle.
  const busy = useMemo(() => busyEpics(all), [all]);
  const { opened, fold } = useFolds(state.folds, dispatch, busy, filtering ? JSON.stringify([query, filters]) : "");
  // The lanes whose Done is unfolded, by lane key ("" the ungrouped board's).
  const [doneOpen, setDoneOpen] = useState(() => new Set());
  const flipDone = (key) =>
    setDoneOpen((was) => {
      const next = new Set(was);
      if (!next.delete(key)) next.add(key);
      return next;
    });
  // A selection in a folded lane (a key that steps onto it) opens that lane.
  const selectedLane = grouped && selectedTask && !selectedTask.is_epic ? (selectedTask.epic ?? NONE) : null;
  // Before paint, so the key that stepped there finds the card drawn and scrolls to it (keys.js).
  // Only `selected` triggers the effect: a fold the user makes while that task stays selected must not reopen.
  useLayoutEffect(() => {
    const lane = selectedLane && rows.find((row) => row.key === selectedLane);
    if (lane && !opened(lane)) fold([lane.key], true);
  }, [selected]);

  // Each lane's columns and the cards each draws. A column no lane draws a card in is a rail; To do
  // is none while it holds the quick-add field (an ungrouped board, or one with no epic).
  const laid = rows.map((lane) => ({
    lane,
    cols: columns(lane.tasks, now, rules).map((col) => ({
      ...col,
      ...drawnOf(col, lane.tasks, linked, doneOpen.has(lane.key)),
    })),
  }));
  const keys = laid[0].cols.map(({ key }) => key);
  const fieldInTodo = !grouped || headless;
  const empty = (key) => laid.every(({ cols }) => cols.find((col) => col.key === key).list.length === 0);
  const rails = new Set(keys.filter((key) => !(key === "todo" && fieldInTodo) && empty(key)));
  const template = keys.map((key) => (rails.has(key) ? RAIL : WIDE)).join(" ");
  const heads = columns(rows.flatMap((lane) => lane.tasks), now, rules).map(({ key, tasks: shown, older }) => ({
    key,
    count: shown.length + older,
  }));
  const someFolded = rows.some((lane) => !opened(lane));
  const lanesFold = grouped &&
    !headless && {
      label: someFolded ? "Expand all" : "Collapse all",
      press: () => fold(rows.map((lane) => lane.key), someFolded),
    };
  const bar = relating && <SelectionBar task={selectedTask} chain={chain} dispatch={dispatch} />;

  return (
    // Esc clears the selection through useKeys (keys.js), which first leaves a field, a dialog or the drawer.
    <div
      className={`board-canvas${grouped ? "" : " flat"}`}
      ref={canvas}
      style={{ "--lane-cols": template }}
    >
      {unread.length > 0 && (
        <div id="board-unread" className="board-unread" role="alert">
          {unread.map(({ key, name, error }) => (
            <p key={key} className="av-status" data-state="error">
              The board can't read {name}: {error}
            </p>
          ))}
        </div>
      )}
      {all.length === 0 && (
        <p id="board-welcome" className="board-welcome">
          Tasks you start here run a coding agent in its own worktree. Add one to begin.
        </p>
      )}
      {grouped && <ColumnHeads cols={heads} rails={rails} fold={lanesFold} />}
      {laid.map(({ lane, cols }) => {
        const entry = entries.get(lane.key);
        // The repo filter's bead of the epic when it has one there, else the first of its uids.
        const at = entry ? entry.repos.indexOf(filters.repo) : -1;
        const epicUid = entry ? (entry.uids[at >= 0 ? at : 0] ?? null) : null;
        // The lane's ids come from the epic's own bead: the first of its uids, whatever the filter.
        const epicShort = entry ? taskOf(state, entry.uids[0])?.short : undefined;
        // The loose lane's (and the flat board's) quick-add posts to the repo filter's repo, else the
        // board's first. An epic lane's posts to the repo of the bead the head opens, under that bead:
        // its uid is `<repo>/<bead id>`. An epic lane the store holds no entry of yet has none.
        const loose = lane.key === "" || lane.key === NONE;
        const repo = entry ? entry.repos[at >= 0 ? at : 0] : filters.repo || repos[0]?.key || "";
        const name = repoNames.get(repo) ?? repo;
        // With every repo shown, the loose quick-add picks its repo; a filtered board posts to its one.
        const choices = !filters.repo && repos.length > 1 ? repos : null;
        const quickAdd = (slug, focus = false) =>
          loose ? (
            <QuickAdd
              id="col-todo-quickadd"
              repo={repo}
              parent=""
              label={choices ? (picked) => `Add a task to ${picked}` : `Add a task to ${name}`}
              repos={choices}
              focus={focus}
            />
          ) : epicUid ? (
            <QuickAdd
              id={`lane-${slug}-quickadd`}
              repo={repo}
              parent={epicUid.slice(repo.length + 1)}
              label={`Add a task to ${lane.title} in ${name}`}
              focus={focus}
            />
          ) : null;
        return (
          <Lane
            key={lane.key || "flat"}
            lane={lane}
            cols={cols}
            grouped={grouped}
            headless={headless}
            entry={entry}
            epicUid={epicUid}
            epicShort={epicShort}
            repos={entry && !oneRepo ? entry.repos.map((each) => repoNames.get(each) ?? each).join(", ") : ""}
            dispatch={dispatch}
            chain={chain}
            linked={linked}
            selected={selected}
            relating={relating}
            scrollParent={scrollParent}
            quickAdd={quickAdd}
            epicTitles={epicTitles}
            marks={marks}
            rails={rails}
            open={!grouped || headless || opened(lane)}
            onToggle={() => fold([lane.key], !opened(lane))}
            doneOpen={doneOpen.has(lane.key)}
            onDone={() => flipDone(lane.key)}
            bulk={bulk}
            onBulk={(uid) => dispatch(toggleBulk(uid))}
          />
        );
      })}
      {tasks.length === 0 && all.length > 0 && (
        <p id="board-no-match" className="board-state">
          No task matches the filter.
          <span id="board-no-match-totals" aria-live="polite">
            {tasks.length} of {all.length} tasks
          </span>
          <button type="button" id="board-no-match-clear" onClick={() => clearFilters(filters, dispatch)}>
            Clear filters
          </button>
        </p>
      )}
      {bar && (foot ? createPortal(bar, foot) : bar)}
      <BulkFoot state={state} dispatch={dispatch} foot={foot} />
    </div>
  );
}
