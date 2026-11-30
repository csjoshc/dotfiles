// The Board view: five state columns of the tasks the filter leaves, split into epic lanes when the
// grouping asks, with the loose lane last and always drawn, a quick-add at the top of each lane's To do, a
// selection bar while the selected task has prerequisites or dependents, a welcome line on a board
// with no task yet, a warning for each shown repo the board cannot read, and a no-match line when
// the filter leaves nothing.
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import * as api from "../api.js";
import { NONE, lanes, related } from "../state/selectors.js";
import { select, taskOf } from "../state/store.js";
import { ColumnHeads, Lane } from "./Lane.jsx";
import "./BoardView.css";

const EMPTY_CHAIN = { needs: new Set(), dependents: new Set() };
// The loose lane when no task is loose: it is drawn even empty, so the columns and the quick-add
// stand on an empty board too.
const LOOSE = { key: NONE, title: "No epic", done: 0, total: 0, fraction: 0, tasks: [] };

// A one-line create at the top of a lane's To do: `repo` is the repo the create posts to, `parent` the
// bead id of the epic the task joins ("" for none), and `id` the prefix of its element ids. Given
// `repos` ({key, name} each), it carries a chip to pick the repo among them, `repo` first, and
// `label(name)` says the picked one.
function QuickAdd({ id, repo, parent, label, repos }) {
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

export function BoardView({ state, dispatch, tasks, now }) {
  const canvas = useRef(null);
  // The scroller the virtual columns render against: the board view's own element.
  const [scrollParent, setScrollParent] = useState(null);
  useLayoutEffect(() => {
    setScrollParent(canvas.current?.closest(".board-view") ?? null);
  }, []);

  const all = state.tasks;
  const { group, selected, epics, repos, filters, rules } = state;
  const chain = useMemo(() => (selected ? related(all, selected) : EMPTY_CHAIN), [all, selected]);
  const linked = useMemo(() => new Set([...chain.needs, ...chain.dependents]), [chain]);
  const entries = useMemo(() => new Map(epics.map((entry) => [entry.key, entry])), [epics]);
  const epicTitles = useMemo(() => new Map(epics.map(({ key, title }) => [key, title])), [epics]);
  // The repos the filter shows that the board could not read: each says so above the lanes.
  const unread = repos.filter(({ key, error }) => error && (!filters.repo || key === filters.repo));
  const repoNames = useMemo(() => new Map(repos.map((repo) => [repo.key, repo.name])), [repos]);
  const rows = useMemo(() => {
    if (group !== "epic") return [{ key: "", title: "", done: 0, total: 0, fraction: 0, tasks }];
    const found = lanes(tasks, epics, all);
    if (!found.some((lane) => lane.key === NONE)) found.push(LOOSE);
    return found;
  }, [group, tasks, epics, all]);
  const selectedTask = selected ? taskOf(state, selected) : null;
  // A selection sets its chain apart only when it has one: then the bar counts it and the rest dims.
  const relating = Boolean(selectedTask) && linked.size > 0;
  const grouped = group === "epic";
  // A board with no epic draws its one lane with no head: "No epic" would name what no task has.
  const headless = grouped && rows.length === 1 && rows[0].key === NONE;

  return (
    <div
      className={`board-canvas${grouped ? "" : " flat"}${relating ? " selecting" : ""}`}
      ref={canvas}
      onKeyDown={(event) => {
        // Esc removes the selection, as Clear does; the drawer stays open.
        if (event.key === "Escape" && selected) dispatch(select(null));
      }}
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
      {grouped && <ColumnHeads tasks={rows.flatMap((lane) => lane.tasks)} now={now} rules={rules} />}
      {rows.map((lane) => {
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
        const quickAdd = (slug) =>
          loose ? (
            <QuickAdd
              id="col-todo-quickadd"
              repo={repo}
              parent=""
              label={choices ? (picked) => `Add a task to ${picked}` : `Add a task to ${name}`}
              repos={choices}
            />
          ) : epicUid ? (
            <QuickAdd
              id={`lane-${slug}-quickadd`}
              repo={repo}
              parent={epicUid.slice(repo.length + 1)}
              label={`Add a task to ${lane.title} in ${name}`}
            />
          ) : null;
        return (
          <Lane
            key={lane.key || "flat"}
            lane={lane}
            grouped={grouped}
            headless={headless}
            entry={entry}
            epicUid={epicUid}
            epicShort={epicShort}
            repoNames={repoNames}
            dispatch={dispatch}
            now={now}
            rules={rules}
            chain={chain}
            linked={linked}
            selected={selected}
            relating={relating}
            scrollParent={scrollParent}
            quickAdd={quickAdd}
            epicTitles={epicTitles}
          />
        );
      })}
      {tasks.length === 0 && all.length > 0 && (
        <p id="board-no-match" className="board-state">
          No task matches the filter.
        </p>
      )}
      {relating && <SelectionBar task={selectedTask} chain={chain} dispatch={dispatch} />}
    </div>
  );
}
