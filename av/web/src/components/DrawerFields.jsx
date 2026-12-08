// The drawer's Fields section: repo, agent, epic link, pull request, prerequisite/dependent links,
// plain detail fields, and the "More" fold for plumbing fields (worktree, created, session).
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

export function DrawerFields({ root, state, dispatch, task, data, draft }) {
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
