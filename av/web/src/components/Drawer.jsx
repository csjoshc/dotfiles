// The open task, beside the board. The nine parts in order — head, actions, permission, description,
// ticket, fields, activity, reply, history — with the four that are components of their own mounted
// in theirs, and task.json fetched once for the task and handed to the store. The drawer reads like
// a page and is not a modal: the board beside it stays usable, Esc closes it, and the arrows step it
// through the tasks the view's order shows. It follows the task's live changes; one that leaves the
// board closes it with a notice.
import { Tooltip } from "@base-ui/react/tooltip";
import { useCallback, useEffect, useRef, useState } from "react";
import * as api from "../api.js";
import { shells } from "../keys.js";
import { doneWindow } from "../rules.js";
import { arranged, order } from "../state/selectors.js";
import { closeDrawer, detail, openDrawer, select, settled, taskOf } from "../state/store.js";
import { ActionBar } from "./ActionBar.jsx";
import { ActivityFeed, feedEntries } from "./ActivityFeed.jsx";
import { PermissionCard } from "./PermissionCard.jsx";
import { ReplyBox, useQuietReply } from "./ReplyBox.jsx";
import "./Drawer.css";

// The element a view draws for a task, by view: where focus returns when the drawer closes. Its
// staying in the page only suspects the task leaving the board — the board's own data says so.
const ELEMENT = { board: "card", list: "row", graph: "node" };

// A key press inside one of these is the owner's typing, not the drawer's keys.
const TYPED = 'input, textarea, select, [contenteditable="true"]';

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
// What a draft pull request's badge says when pointed at: why the task offers no Merge. The
// badge takes focus so the sentence is read, not kept under a title.
const DRAFT = "The pull request is a draft: GitHub merges no draft, so Merge is offered once it is marked ready for review.";

// A draft pull request's badge: `Draft` or `Draft PR`, with the reason Merge is held back in its tip.
function DraftBadge({ id, words }) {
  return (
    <Tooltip.Root>
      <Tooltip.Trigger render={<span id={id} className="drawer-draft" tabIndex={0} aria-description={DRAFT} />}>
        {words}
      </Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Positioner side="bottom" align="start" sideOffset={6}>
          <Tooltip.Popup className="tool-tip drawer-draft-tip">{DRAFT}</Tooltip.Popup>
        </Tooltip.Positioner>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}

// `2026-11-20T19:04:55Z` reads `2026-11-20 19:04`.
const stamp = (value) => String(value).replace("T", " ").slice(0, 16);
// How long "Copied" stays in the place of a path.
const COPIED = 1600;
// A copy icon on a 16 by 16 grid, and the check it becomes once the id is in the clipboard (the
// attention panel's drawing).
const COPY_ICON = "M5.5 5.5h8v8h-8zM3.5 10.5h-.3A1.2 1.2 0 0 1 2 9.3V3.2A1.2 1.2 0 0 1 3.2 2h6.1a1.2 1.2 0 0 1 1.2 1.2v.3";
const COPIED_ICON = "M3.5 8.5l3 3 6-6";

/**
 * The id a task is shown by where room is short: its bead id without the repo's prefix while one
 * repo is shown, else the whole id. The view's `short` is that tail with dots as hyphens, and is the
 * whole id or the uid where two repos' beads share it (views.shorts): then the whole id it is.
 */
export function shortId(state, task) {
  const repos = state.filters?.repo ? 1 : state.repos.length;
  const short = task.short ?? "";
  if (repos > 1 || !short || short.length >= task.id.length) return task.id;
  const tail = task.id.slice(task.id.length - short.length);
  return tail.replace(/\./g, "-") === short ? tail : task.id;
}

/**
 * A folder's path on one line, cut in its middle when it is too long: its start and its last two
 * names stay, and the whole path is in the tip. A press copies the path.
 * @param {{path: string, id?: string}} props
 */
export function PathText({ path, id }) {
  const [copied, setCopied] = useState(false);
  const wait = useRef(0);
  useEffect(() => () => clearTimeout(wait.current), []);
  const names = path.split("/");
  const cut = names.length > 3 ? names.slice(0, -2).join("/").length : 0;
  const copy = () => {
    navigator.clipboard?.writeText(path).then(() => {
      setCopied(true);
      clearTimeout(wait.current);
      wait.current = setTimeout(() => setCopied(false), COPIED);
    }, () => {});
  };
  return (
    <button type="button" id={id} className="path-text" title={`${path}\nPress to copy`} aria-label={`${path}: copy`} onClick={copy}>
      {copied ? (
        <span className="path-text-tail">Copied</span>
      ) : (
        <>
          <span className="path-text-head">{path.slice(0, cut)}</span>
          <span className="path-text-tail">{path.slice(cut)}</span>
        </>
      )}
    </button>
  );
}

/**
 * The element the board view draws for `task`, or "" when the view draws none: an epic heads its
 * lane under the epic grouping, a done task older than the rules' Done window the Done column folds away, and a
 * filtered-out task is in no view at all.
 */
function elementOf(state, tasks, task, now) {
  if (!task || !tasks.some((one) => one.uid === task.uid)) return "";
  const board = state.view === "board";
  if (board && state.group === "epic" && task.is_epic) return "";
  const folded = board && task.column === "done" && Date.parse(task.closed || "") < now - doneWindow(state.rules);
  return folded ? "" : `${ELEMENT[state.view]}-${task.short}`;
}

export function Drawer({ state, dispatch, tasks, now }) {
  const uid = state.drawer.uid;
  const task = taskOf(state, uid);
  const data = state.detail;
  const [failed, setFailed] = useState(false); // task.json answered with an error; Retry shows
  const [doc, setDoc] = useState(""); // what a refused Open as doc said, in the ticket part
  const [copied, setCopied] = useState(false);
  const box = useRef(null);
  const inside = useRef(false); // whether focus is in the drawer: the ref is detached before cleanup
  const opener = useRef(null); // the element focus returns to when the drawer closes
  const run = useRef(0); // the fetch in flight; a late answer of an older one is dropped
  const last = useRef({ uid, name: "", element: "" }); // what the last draw knew of the task

  const root = `drawer-${(task?.short ?? uid.split("/").pop() ?? "task").replace(/[^\w-]/g, "-")}`;

  // Once for a task, and again when its view changes: a live event for the open task fetches its
  // detail again. The answer that was there stays while it does, so the reading place is not lost.
  // An answer the store drops — the drawer moved on — costs nothing; one that fails offers Retry.
  const fetchDetail = useCallback(() => {
    if (!task) return;
    const at = ++run.current;
    api.task(task).then(
      (json) => {
        if (run.current === at) dispatch(detail(uid, json));
      },
      () => {
        if (run.current === at) setFailed(true);
      },
    );
  }, [task, uid, dispatch]);
  useEffect(() => {
    setFailed(false);
    setDoc("");
    setCopied(false);
    fetchDetail();
    return () => { run.current++; };
  }, [fetchDetail]);

  // Esc closes, the arrows step through the tasks the view's order shows. A press in a text field
  // or while a dialog is open is not the drawer's; a task outside the order moves nothing.
  const moving = { ArrowDown: 1, j: 1, ArrowUp: -1, k: -1 };
  useEffect(() => {
    const pressed = (event) => {
      // An Esc that was the shell's — it left comment mode — closes nothing of the board.
      if (state.dialog || shells(event) || event.target.closest?.(TYPED) || event.target.isContentEditable) return;
      if (event.key === "Escape") {
        dispatch(closeDrawer());
        return;
      }
      const step = moving[event.key];
      // A move is the plain key alone: a modified press is the browser's, not the drawer's.
      if (!step || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
      // The roomy graph walks other than the narrow one: the width it was drawn at says which.
      const graphWidth = document.querySelector(".graph-view")?.clientWidth ?? 0;
      const uids = order(state.view, state.group, tasks, state.epics, now, state.rules, arranged(state, graphWidth));
      const at = uids.indexOf(uid);
      const next = uids[at + step];
      if (at < 0 || next === undefined) return;
      event.preventDefault();
      dispatch(select(next));
      dispatch(openDrawer(next));
    };
    document.addEventListener("keydown", pressed);
    return () => document.removeEventListener("keydown", pressed);
  });

  // The aside is drawn once the board has answered — its task, or the notice it is not on the
  // board. Before that the draw is nothing and there is nothing to focus.
  const drawn = Boolean(task) || state.repos.length > 0;

  // Focus enters the drawer when it opens and returns to what opened it when it closes. The opener
  // is kept while focus stays outside the drawer, so the last place clicked is where focus lands.
  useEffect(() => {
    // `box` is empty when the draw is nothing — the address's task ahead of the board's load.
    if (!box.current) return;
    if (opener.current === null && !box.current.contains(document.activeElement)) {
      opener.current = document.activeElement === document.body ? null : document.activeElement;
    }
    box.current.focus();
  }, [uid, drawn]);
  useEffect(() => {
    if (!box.current?.contains(document.activeElement)) {
      opener.current = document.activeElement === document.body ? null : document.activeElement;
    }
    last.current = { uid, name: task?.title || task?.id || uid, element: elementOf(state, tasks, task, now) };
  });
  useEffect(
    () => () => {
      // The task's element is still in the page at an owner's close; a close that left nothing
      // behind — the task's element is gone too — suspects the task leaving the board. The board's
      // own data says which: a view that draws no element for it — a list, a folded column, a
      // filter — is no removal, and an answer that does not come says nothing.
      const { uid: gone, name, element } = last.current;
      if (element && !document.getElementById(element)) {
        api.board().then(
          ({ tasks: held }) => {
            if (!held.some((view) => view.uid === gone)) {
              dispatch(settled(gone, "removed", `${name} was removed from the board`, false));
            }
          },
          () => {},
        );
      }
      // Focus returns to the last task's element — the card its drawer was open on — or to what
      // was clicked before it when the board draws none.
      if (inside.current) {
        (document.getElementById(element) ?? opener.current)?.focus?.();
      }
    },
    [dispatch],
  );

  // Each open starts at the top, or at the part the address names.
  useEffect(() => {
    const part = state.drawer.part && document.getElementById(`${root}-${state.drawer.part}`);
    (part ?? box.current)?.scrollIntoView();
  }, [state.drawer]);

  const close = () => dispatch(closeDrawer());
  const copy = () => {
    navigator.clipboard?.writeText(task.id).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    }, () => {});
  };
  const openDoc = () => {
    api.post("/ticket", { task }).then((answer) => {
      if (answer?.url) window.open(answer.url, "_blank", "noopener");
      else setDoc(answer?.said || "The ticket could not be opened");
    });
  };
  // A link a rendered document carries opens in a tab of its own, never in place of the board.
  const follow = (event) => {
    const link = event.target.closest?.("a[href]");
    if (!link || !box.current.contains(link)) return;
    event.preventDefault();
    window.open(link.href, "_blank", "noopener");
  };
  const relatedTo = (uids, name) =>
    uids.length > 0 && (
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
                    <code className="drawer-rel-id">{view ? shortId(state, view) : other}</code>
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

  // The detail's fields that have a value, and of them the plumbing the More fold keeps: a Harness
  // the Agent line already names is one.
  const shown = (data ? FIELDS : []).flatMap(([name, key, isStamp]) => {
    const value = data.fields?.[key];
    const text = Array.isArray(value) ? value.join(", ") : value;
    return text == null || text === "" ? [] : [{ name, key, isStamp, text: String(text) }];
  });
  const repeats = (field) => field.key === "harness" && Boolean(task?.agent?.label?.startsWith(field.text));
  const folded = (field) => PLUMBING.includes(field.key) || repeats(field);
  const more = shown.filter(folded);
  const fields = (inMore) =>
    shown
      .filter((field) => folded(field) === inMore)
      .map(({ name, key, isStamp, text }) => (
        <div key={key} className="drawer-field">
          <dt>{name}</dt>
          <dd>{key === "worktree" ? <PathText id={`${root}-worktree`} path={text} /> : isStamp ? stamp(text) : text}</dd>
        </div>
      ));

  const repoName = state.repos.find((repo) => repo.key === task?.repo)?.name ?? task?.repo;
  // The epic's own task in the task's repo, which its name opens, when the board holds one.
  const lane = task?.epic && state.epics.find((each) => each.key === task.epic);
  const epic = lane && { title: lane.title, uid: lane.uids?.[lane.repos.indexOf(task.repo)] ?? lane.uids?.[0] };
  const part = { state, dispatch, task };
  // The parts that have nothing to say once the detail is in: each is one quiet line at the end, so
  // what the task holds leads. One still loading, or that failed, keeps its place and its heading.
  const quietReply = useQuietReply(task);
  const quiet = {
    description: Boolean(data) && !data.description_html && !data.notes_html,
    activity: Boolean(data && task) && feedEntries(state, task).length === 0,
    reply: Boolean(data) && quietReply,
    history: Boolean(data) && !data.history?.length,
  };
  // The view says a draft by its pull's state (views._pull, pulls._state).
  const draft = task?.pr?.state === "draft";

  if (!task) {
    // Before the board has loaded there is nothing to say of the address's task; after it has, a
    // task it does not hold is named, and the drawer's Close works like any close.
    if (!state.repos.length) return null;
    return (
      <aside
        id={root}
        className="drawer"
        role="complementary"
        aria-label={`Task ${uid}`}
        ref={box}
        tabIndex={-1}
        onFocus={() => (inside.current = true)}
        onBlur={(event) => (inside.current = box.current?.contains(event.relatedTarget) ?? false)}
      >
        <section id={`${root}-head`} className="drawer-head">
          <div className="drawer-top">
            <code className="drawer-id">{uid}</code>
            <span className="drawer-space" />
            <button type="button" id={`${root}-close`} className="drawer-close" aria-label="Close" title="Close (Esc)" onClick={close}>
              ×
            </button>
          </div>
          <p className="drawer-note">The task {uid} is not on the board.</p>
          <p>
            <button type="button" className="drawer-btn" onClick={close}>
              Close
            </button>
          </p>
        </section>
      </aside>
    );
  }

  return (
    <aside
      id={root}
      className="drawer"
      role="complementary"
      aria-label={`Task ${task.id}`}
      ref={box}
      tabIndex={-1}
      onClick={follow}
      onFocus={() => (inside.current = true)}
      onBlur={(event) => (inside.current = box.current?.contains(event.relatedTarget) ?? false)}
    >
      <section id={`${root}-head`} className="drawer-head">
        <div className="drawer-top">
          <code className="drawer-id" title={task.id}>
            {task.id}
          </code>
          <Tooltip.Root>
            <Tooltip.Trigger
              className="drawer-mini"
              aria-label={`Copy id ${task.id}`}
              data-copied={copied || undefined}
              onClick={copy}
            >
              <svg className="drawer-icon" viewBox="0 0 16 16" aria-hidden="true">
                <path d={copied ? COPIED_ICON : COPY_ICON} />
              </svg>
            </Tooltip.Trigger>
            <Tooltip.Portal>
              <Tooltip.Positioner sideOffset={6}>
                <Tooltip.Popup className="tool-tip">Copy id</Tooltip.Popup>
              </Tooltip.Positioner>
            </Tooltip.Portal>
          </Tooltip.Root>
          <span className="drawer-copied" role="status">
            {copied ? "Copied" : ""}
          </span>
          <span className="drawer-chip" data-state={task.state}>
            {task.label}
          </span>
          {draft && <DraftBadge id={`${root}-draft`} words="Draft PR" />}
          <span className="drawer-space" />
          <button type="button" id={`${root}-close`} className="drawer-close" aria-label="Close" title="Close (Esc)" onClick={close}>
            ×
          </button>
        </div>
        <h2 className="drawer-title">{task.title}</h2>
        {task.agent && <p className="drawer-note">{task.agent.label}</p>}
      </section>
      <section id={`${root}-actions`} className="drawer-actions">
        <ActionBar {...part} />
      </section>
      {/* Polite: a request that arrives while the drawer is open is read out once it is drawn. */}
      <section id={`${root}-permission`} aria-live="polite">
        {/* One card a task: what it says changed is of its own task's request. */}
        {task.request && <PermissionCard key={task.uid} {...part} />}
      </section>
      {!quiet.description && (
        <section id={`${root}-description`} className="drawer-part drawer-md">
          <h3 className="drawer-name">Description</h3>
          {data ? (
            <>
              {data.description_html && <div className="drawer-render" dangerouslySetInnerHTML={{ __html: data.description_html }} />}
              {data.notes_html && <div className="drawer-render drawer-notes" dangerouslySetInnerHTML={{ __html: data.notes_html }} />}
            </>
          ) : failed ? (
            <p className="drawer-note" role="alert">
              The task’s details could not be loaded.{" "}
              <button type="button" className="drawer-btn" onClick={fetchDetail}>
                Retry
              </button>
            </p>
          ) : (
            <p className="drawer-note" role="status">
              Loading the description…
            </p>
          )}
        </section>
      )}
      {(data ? Boolean(data.ticket) : task.ticket) && (
        <section id={`${root}-ticket`} className="drawer-part drawer-md">
          <div className="drawer-ticket-top">
            <h3 className="drawer-name">
              Ticket
              {data?.ticket?.path && (
                <code className="drawer-ticket-path" title={data.ticket.path}>
                  {" · "}
                  {data.ticket.path.split("/").pop()}
                </code>
              )}
            </h3>
            <button type="button" className="drawer-btn" onClick={openDoc}>
              Open as doc
            </button>
          </div>
          {doc && (
            <p className="drawer-note" role="alert">
              {doc}
            </p>
          )}
          {data?.ticket ? (
            <div className="drawer-render" dangerouslySetInnerHTML={{ __html: data.ticket.html }} />
          ) : (
            <p className="drawer-note" role={failed ? "alert" : "status"}>
              {failed ? "The ticket could not be loaded." : "Loading the ticket…"}
            </p>
          )}
        </section>
      )}
      <section id={`${root}-fields`} className="drawer-part">
        <h3 className="drawer-name">Fields</h3>
        <dl className="drawer-fields">
          <dt>Repo</dt>
          <dd>{repoName}</dd>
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
          {relatedTo(task.needs, "Needs")}
          {relatedTo(task.dependents, "Blocks")}
          {fields(false)}
        </dl>
        {more.length > 0 && (
          <details id={`${root}-more`} className="drawer-more">
            <summary>More</summary>
            <dl className="drawer-fields">{fields(true)}</dl>
          </details>
        )}
      </section>
      {!quiet.activity && (
        <section id={`${root}-activity`} className="drawer-part">
          <h3 className="drawer-name">Activity</h3>
          <ActivityFeed {...part} />
        </section>
      )}
      {!quiet.reply && (
        <section id={`${root}-reply`} className="drawer-part">
          <h3 className="drawer-name">Reply</h3>
          <ReplyBox {...part} />
        </section>
      )}
      {!quiet.history && (
        <section id={`${root}-history`} className="drawer-part">
          <h3 className="drawer-name">History</h3>
          {data?.history?.length ? (
            <ol className="drawer-history">
              {data.history.map((entry, at) => (
                <li key={at}>
                  {entry.at && <time className="drawer-note">{stamp(entry.at)}</time>} {entry.field}:{" "}
                  {entry.from ?? "—"} → {entry.to ?? "—"}
                </li>
              ))}
            </ol>
          ) : (
            <p className="drawer-note" role={failed ? "alert" : "status"}>
              {failed ? "The history could not be loaded." : "Loading the history…"}
            </p>
          )}
        </section>
      )}
      {Object.values(quiet).some(Boolean) && (
        // Each empty part keeps its id, where the address and the keys find it, on one shared line.
        <div className="drawer-empties drawer-note">
          {[
            quiet.description && (
              <section key="description" id={`${root}-description`}>
                No description
              </section>
            ),
            quiet.activity && (
              <section key="activity" id={`${root}-activity`}>
                <ActivityFeed {...part} quiet />
              </section>
            ),
            quiet.reply && (
              <section key="reply" id={`${root}-reply`}>
                <ReplyBox {...part} />
              </section>
            ),
            quiet.history && (
              <section key="history" id={`${root}-history`}>
                No history yet
              </section>
            ),
          ]
            .filter(Boolean)
            .flatMap((one, at) => (at ? [<span key={`gap-${at}`} aria-hidden="true">{" · "}</span>, one] : [one]))}
        </div>
      )}
    </aside>
  );
}
