// The Board view: five state columns of the tasks the filter leaves, split into epic lanes when the
// grouping asks, with the loose lane last (drawn even empty while no filter or search is on), a
// quick-add in each lane, a selection bar while the selected task has prerequisites or dependents (in
// the page's foot slot, `foot`, below the scrolling view), a welcome line on a board with no task yet,
// a warning for each shown repo the board cannot read, and a no-match line when the filter leaves
// nothing. Finished and idle epics start folded; each lane's fold is kept in localStorage.
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import * as api from "../api.js";
import { NONE, columns, lanes, related } from "../state/selectors.js";
import { select, taskOf } from "../state/store.js";
import { ColumnHeads, Lane, drawnOf } from "./Lane.jsx";
import "./BoardView.css";

const EMPTY_CHAIN = { needs: new Set(), dependents: new Set() };
// The loose lane when no task is loose: it is drawn even empty, so the columns and the quick-add
// stand on an empty board too.
const LOOSE = { key: NONE, title: "No epic", done: 0, total: 0, fraction: 0, tasks: [] };
// A wide column's track and a rail's: --col-min and --col-max bound a column's width (BoardView.css).
// The bound leaves room beside a card on a sparse board for its summary.
const WIDE = "minmax(var(--col-min), var(--col-max))";
const RAIL = "2.5rem";
// The columns that hold a task at work: an epic with none of them is idle.
const BUSY = new Set(["working", "needs_you", "in_review"]);
// Where the owner's folds of the lanes are kept, `{<lane key>: open}`; a lane not in it takes its default.
const FOLDS = "av-board-lanes";

function readFolds() {
  try {
    return JSON.parse(localStorage.getItem(FOLDS) ?? "{}") ?? {};
  } catch {
    // No localStorage in this context, or what it holds is not ours: every lane takes its default.
    return {};
  }
}

// The lanes' folds: `opened(lane)` says whether a lane is open, `fold(keys, open)` sets some. A lane
// the owner never folded is open unless its epic is finished or idle, judged on all its tasks (`busy`
// holds the epics with one at work, whatever the filter shows); the loose lane is open. While a search
// or filter is on (`search`, the words of it; "" for none) every shown lane is open, and a fold the
// owner makes then holds for that search alone and is not kept.
function useFolds(busy, search) {
  const [folds, setFolds] = useState(readFolds);
  const [searched, setSearched] = useState({ at: "", folds: {} });
  const during = searched.at === search ? searched.folds : {};
  const fold = (keys, open) => {
    const set = Object.fromEntries(keys.map((key) => [key, open]));
    if (search) {
      setSearched({ at: search, folds: { ...during, ...set } });
      return;
    }
    setFolds((was) => {
      const next = { ...was, ...set };
      try {
        localStorage.setItem(FOLDS, JSON.stringify(next));
      } catch {
        // Not kept: the fold holds for this page.
      }
      return next;
    });
  };
  const opened = (lane) => {
    if (search) return during[lane.key] ?? true;
    if (lane.key in folds) return folds[lane.key];
    const finished = lane.total > 0 && lane.done === lane.total;
    return lane.key === NONE || !(finished || !busy.has(lane.key));
  };
  return { opened, fold };
}

// The id prefix ("dotfiles-") every task of each repo shares, or "" when they differ, as the server's
// own `_shared_prefix` finds it for a board.
function prefixes(tasks) {
  const heads = new Map();
  for (const { repo, id = "" } of tasks) {
    const head = id.includes("-") ? `${id.split("-")[0]}-` : "";
    heads.set(repo, heads.has(repo) && heads.get(repo) !== head ? "" : head);
  }
  return heads;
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
    const answer = await api.post("/create", { repo: target, title, parent });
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

export function BoardView({ state, dispatch, tasks, now, foot = null }) {
  const canvas = useRef(null);
  // The scroller the virtual columns render against: the board view's own element.
  const [scrollParent, setScrollParent] = useState(null);
  useLayoutEffect(() => {
    setScrollParent(canvas.current?.closest(".board-view") ?? null);
  }, []);

  const all = state.tasks;
  const { group, selected, epics, repos, filters, query, rules } = state;
  const chain = useMemo(() => (selected ? related(all, selected) : EMPTY_CHAIN), [all, selected]);
  const linked = useMemo(() => new Set([...chain.needs, ...chain.dependents]), [chain]);
  const entries = useMemo(() => new Map(epics.map((entry) => [entry.key, entry])), [epics]);
  const epicTitles = useMemo(() => new Map(epics.map(({ key, title }) => [key, title])), [epics]);
  // The repos the filter shows that the board could not read: each says so above the lanes.
  const unread = repos.filter(({ key, error }) => error && (!filters.repo || key === filters.repo));
  const repoNames = useMemo(() => new Map(repos.map((repo) => [repo.key, repo.name])), [repos]);
  // One repo shown: ids drop its prefix, and the bands do not name it.
  const oneRepo = Boolean(filters.repo) || repos.length <= 1;
  // What each card shows of its id and of what it waits on, one object a task while the board's tasks
  // stay the same, so a memoised card is not drawn again: `id` the id it shows, `blockers` the open
  // tasks it waits on ({id, title}, each id without its repo's prefix).
  const marks = useMemo(() => {
    const heads = prefixes(all);
    const byUid = new Map(all.map((task) => [task.uid, task]));
    const bare = (task) => (task.id ?? "").slice((heads.get(task.repo) ?? "").length);
    // A need the board holds no view of (its repo is not shown) is named by its uid's bead id.
    const unseen = (uid) => ({ repo: uid.split("/")[0], id: uid.slice(uid.indexOf("/") + 1), title: "", column: "" });
    return new Map(
      all.map((task) => {
        const blockers =
          task.state === "waiting"
            ? (task.needs ?? [])
                .map((uid) => byUid.get(uid) ?? unseen(uid))
                .filter((need) => need.column !== "done")
                .map((need) => ({ id: bare(need), title: need.title }))
            : [];
        return [task.uid, { id: oneRepo ? bare(task) : task.id, blockers }];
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
  const busy = useMemo(() => new Set(all.filter((task) => BUSY.has(task.column)).map((task) => task.epic)), [all]);
  const { opened, fold } = useFolds(busy, filtering ? JSON.stringify([query, filters]) : "");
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
  useLayoutEffect(() => {
    const lane = selectedLane && rows.find((row) => row.key === selectedLane);
    if (lane && !opened(lane)) fold([lane.key], true);
  }, [selected]); // eslint-disable-line react-hooks/exhaustive-deps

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
          />
        );
      })}
      {tasks.length === 0 && all.length > 0 && (
        <p id="board-no-match" className="board-state">
          No task matches the filter.
        </p>
      )}
      {bar && (foot ? createPortal(bar, foot) : bar)}
    </div>
  );
}
