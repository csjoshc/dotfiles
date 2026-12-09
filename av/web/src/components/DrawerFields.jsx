// The drawer's Fields section: repo, agent, epic link, pull request, prerequisite/dependent links,
// plain detail fields, the "More" fold for plumbing fields (worktree, created, session), and the
// edit and dependency forms that write through the task write service.
import { useEffect, useState } from "react";
import { severalRepos, shortId } from "../state/names.js";
import { openDrawer, taskOf } from "../state/store.js";
import { stamp } from "../state/time.js";
import { Copy, PathText } from "./Copy.jsx";
import { DraftBadge } from "./DrawerHead.jsx";

// The detail's fields that read plainly, in their order: the name shown, its key, whether a stamp.
const FIELDS = [
  ["Priority", "priority"],
  ["Type", "type"],
  ["Assignee", "assignee"],
  ["Labels", "labels"],
  ["Created", "created", true],
  ["Updated", "updated", true],
  ["Closed", "closed", true],
  ["Close reason", "close_reason"],
  ["Worktree", "worktree"],
  ["Branch", "branch"],
  ["Harness", "harness"],
  ["Session", "session"],
];

// The fields that say where and when the task runs rather than what it is: folded under More.
const PLUMBING = ["worktree", "created", "session"];

function RelatedList({ uids, name, state, dispatch }) {
  if (!uids.length) return null;
  const multi = severalRepos(state);
  return (
    <>
      <dt>{name}</dt>
      <dd>
        {/* A line each: the short id and the title open the task, its state says where it is, so a
            finished one reads as blocking nothing. */}
        <ul className="drawer-rels">
          {uids.map((other) => {
            const view = taskOf(state, other);
            return (
              <li key={other} className="drawer-rel">
                <button
                  type="button"
                  className="drawer-link"
                  data-uid={other}
                  title={view ? `${view.id}: ${view.title}` : other}
                  onClick={() => dispatch(openDrawer(other))}
                >
                  <code className="drawer-rel-id">{view ? shortId(view, multi) : other}</code>
                  {view && <span className="drawer-rel-title">{view.title}</span>}
                </button>
                {view && <span className="drawer-rel-state">{view.label}</span>}
              </li>
            );
          })}
        </ul>
      </dd>
    </>
  );
}

function FieldRows({ list, root }) {
  return list.map(({ name, key, isStamp, text }) => (
    <div key={key} className="drawer-field">
      <dt>{name}</dt>
      <dd>{key === "worktree" ? <PathText id={`${root}-worktree`} path={text} /> : isStamp ? stamp(text) : text}</dd>
    </div>
  ));
}

const beadOf = (uid) => String(uid).slice(String(uid).indexOf("/") + 1);

// What the edit form starts from: the detail if it has landed, else the board's view of the task.
function initialEdit(task, data) {
  const fields = data?.fields ?? {};
  return {
    title: data?.title || task.title || "",
    details: fields.description || "",
    epic: fields.epic || "",
    priority: String(fields.priority ?? task.priority ?? 2),
    harness: fields.harness || task.harness || "",
  };
}

// The epics a task can join, by bead id and title: a lane's first task names its bead.
function epicChoices(state) {
  return state.epics.flatMap((lane) => {
    const bead = beadOf(lane.uids?.[0] ?? "");
    return bead ? [{ bead, title: lane.title }] : [];
  });
}

// The harnesses the board's own tasks name, the open task's included: the edit offers what av starts.
function harnessChoices(state, current) {
  return [...new Set([...state.tasks.map((each) => each.harness), current].filter(Boolean))];
}

function EpicSelect({ id, value, onChange, epics }) {
  const extra = value && !epics.some((each) => each.bead === value);
  return (
    <select id={id} className="av-field" value={value} onChange={onChange}>
      <option value="">No epic</option>
      {extra && <option value={value}>{value}</option>}
      {epics.map((each) => (
        <option key={each.bead} value={each.bead}>
          {each.title}
        </option>
      ))}
    </select>
  );
}

function HarnessSelect({ id, value, onChange, harnesses }) {
  const extra = value && !harnesses.includes(value);
  return (
    <select id={id} className="av-field" value={value} onChange={onChange}>
      <option value="">Default</option>
      {extra && <option value={value}>{value}</option>}
      {harnesses.map((each) => (
        <option key={each} value={each}>
          {each}
        </option>
      ))}
    </select>
  );
}

function EditSaid({ id, said }) {
  if (!said) return null;
  return (
    <p id={id} className="drawer-note" role={said === "Saved." ? "status" : "alert"}>
      {said}
    </p>
  );
}

// The task's editable fields, filled from the detail and written through the write service in one
// `bd update`: what the service refuses is shown in its own words under the form.
function EditFields({ root, state, task, data, write }) {
  const [form, setForm] = useState(() => initialEdit(task, data));
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setForm(initialEdit(task, data));
    setSaid("");
  }, [task.uid, data]);
  const set = (name) => (event) => setForm((was) => ({ ...was, [name]: event.target.value }));
  const save = async (event) => {
    event.preventDefault();
    setBusy(true);
    const answer = await write({ verb: "edit", ...form });
    setBusy(false);
    setSaid(answer.done ? "Saved." : answer.said || "The task was not saved.");
  };
  return (
    <form id={`${root}-edit`} className="drawer-edit" onSubmit={save}>
      <label className="drawer-edit-row">
        <span>Title</span>
        <input id={`${root}-edit-title`} className="av-field" value={form.title} onChange={set("title")} />
      </label>
      <label className="drawer-edit-row">
        <span>Details</span>
        <textarea id={`${root}-edit-details`} className="av-field" rows={4} value={form.details} onChange={set("details")} />
      </label>
      <label className="drawer-edit-row">
        <span>Epic</span>
        <EpicSelect id={`${root}-edit-epic`} value={form.epic} onChange={set("epic")} epics={epicChoices(state)} />
      </label>
      <label className="drawer-edit-row">
        <span>Priority</span>
        <select id={`${root}-edit-priority`} className="av-field" value={form.priority} onChange={set("priority")}>
          {["0", "1", "2", "3", "4"].map((each) => (
            <option key={each} value={each}>
              P{each}
            </option>
          ))}
        </select>
      </label>
      <label className="drawer-edit-row">
        <span>Harness</span>
        <HarnessSelect
          id={`${root}-edit-harness`}
          value={form.harness}
          onChange={set("harness")}
          harnesses={harnessChoices(state, form.harness)}
        />
      </label>
      <div className="drawer-edit-actions">
        <button id={`${root}-edit-save`} type="submit" className="drawer-btn" disabled={busy}>
          {busy ? "Saving…" : "Save fields"}
        </button>
        <EditSaid id={`${root}-edit-said`} said={said} />
      </div>
    </form>
  );
}

// Add or remove one dependency by bead id: bd's refusal is the answer shown, and the board's own
// lists are what a change moves.
function DependencyEditor({ root, task, write }) {
  const [other, setOther] = useState("");
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  const change = async (add, bead) => {
    if (!bead) return;
    setBusy(true);
    const answer = await write({ verb: add ? "dep_add" : "dep_remove", other: bead });
    setBusy(false);
    setSaid(answer.done ? (add ? `Added ${bead}.` : `Removed ${bead}.`) : answer.said || "The dependency was not changed.");
  };
  return (
    <div id={`${root}-deps`} className="drawer-deps">
      <label className="drawer-edit-row">
        <span>Dependency</span>
        <input
          id={`${root}-dep-other`}
          className="av-field"
          placeholder="bead id"
          value={other}
          onChange={(event) => setOther(event.target.value)}
        />
      </label>
      <div className="drawer-edit-actions">
        <button id={`${root}-dep-add`} type="button" className="drawer-btn" disabled={busy} onClick={() => change(true, other.trim())}>
          Add
        </button>
        <button id={`${root}-dep-remove`} type="button" className="drawer-btn" disabled={busy} onClick={() => change(false, other.trim())}>
          Remove
        </button>
      </div>
      {said && (
        <p id={`${root}-deps-said`} className="drawer-note" role={said.startsWith("Added") || said.startsWith("Removed") ? "status" : "alert"}>
          {said}
        </p>
      )}
    </div>
  );
}

export function DrawerFields({ root, state, dispatch, task, data, draft, write }) {
  // The detail's fields that have a value, and of them the plumbing the More fold keeps: a Harness
  // the Agent line already names is one.
  const shown = (data ? FIELDS : []).flatMap(([name, key, isStamp]) => {
    const value = data.fields?.[key];
    const text = Array.isArray(value) ? value.join(", ") : value;
    return text == null || text === "" ? [] : [{ name, key, isStamp, text: String(text) }];
  });
  const repeats = (field) => field.key === "harness" && Boolean(task.agent?.label?.startsWith(field.text));
  const isFolded = (field) => PLUMBING.includes(field.key) || repeats(field);
  const main = shown.filter((field) => !isFolded(field));
  const more = shown.filter(isFolded);

  const repoName = state.repos.find((repo) => repo.key === task.repo)?.name ?? task.repo;
  // The epic's own task in the task's repo, which its name opens, when the board holds one.
  const lane = task.epic && state.epics.find((each) => each.key === task.epic);
  const epic = lane && { title: lane.title, uid: lane.uids?.[lane.repos.indexOf(task.repo)] ?? lane.uids?.[0] };

  return (
    <section id={`${root}-fields`} className="drawer-part">
      <h3 className="drawer-name">Fields</h3>
      <dl className="drawer-fields">
        <dt>Repo</dt>
        <dd>{repoName}</dd>
        {/* Any state can be taken from a terminal: the command is what the agent runs there. */}
        <dt>Take</dt>
        <dd className="drawer-take">
          <code>av tb take {task.id}</code>
          <Copy id={`${root}-take`} command={`av tb take ${task.id}`} />
        </dd>
        {task.agent && (
          <>
            <dt>Agent</dt>
            <dd>{task.agent.label}</dd>
          </>
        )}
        {epic && (
          <>
            <dt>Epic</dt>
            <dd>
              {epic.uid ? (
                <button type="button" id={`${root}-epic`} className="drawer-link" data-uid={epic.uid} onClick={() => dispatch(openDrawer(epic.uid))}>
                  {epic.title}
                </button>
              ) : (
                epic.title
              )}
            </dd>
          </>
        )}
        {task.pr && (
          <>
            <dt>Pull request</dt>
            <dd>
              <a href={task.pr.url}>#{task.pr.number}</a>
              {draft && <DraftBadge words="Draft" />}
            </dd>
          </>
        )}
        <RelatedList uids={task.needs} name="Needs" state={state} dispatch={dispatch} />
        <RelatedList uids={task.dependents} name="Blocks" state={state} dispatch={dispatch} />
        <FieldRows list={main} root={root} />
      </dl>
      <EditFields root={root} state={state} task={task} data={data} write={write} />
      <DependencyEditor root={root} task={task} write={write} />
      {more.length > 0 && (
        <details id={`${root}-more`} className="drawer-more">
          <summary>More</summary>
          <dl className="drawer-fields">
            <FieldRows list={more} root={root} />
          </dl>
        </details>
      )}
    </section>
  );
}
