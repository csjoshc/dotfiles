// The New task modal the header's New task opens: a Base UI dialog over the board holding the
// repo, the epic or parent, the title, the details and the agent. Create posts one /create with
// the parent ("" for none); on success the new card is selected and scrolled into view, and a
// landed message stays instead of closing, saying whether the optional start ran. A refusal or a
// server that does not answer keeps the dialog open with the server's sentence. Text typed is a
// draft kept for the next open; the page's reload is the draft's end.
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Dialog } from "@base-ui/react/dialog";
import { createPlan, createTask, runAction } from "../actions.js";
import { parseQuery } from "../state/query.js";
import { passes } from "../state/selectors.js";
import { closeDialog, select, setFilter, setQuery } from "../state/store.js";
import "./NewTaskDialog.css";

// The draft text, the in-flight create and its landed message belong to the page across reopens,
// so a create finishing after a close and reopen still lands in the open dialog; repo and agent
// are read again each time so they follow the filter and the plan, never a stale choice.
let held = { title: "", details: "", revision: 0, sending: false, landed: null };
const listeners = new Set();
const snapshot = () => held;
function update(changes) {
  held = typeof changes === "function" ? changes(held) : { ...held, ...changes };
  for (const tell of listeners) tell();
}
function subscribe(tell) {
  listeners.add(tell);
  return () => listeners.delete(tell);
}

let stopWatching = null;

// Scroll a new card into view once it is drawn on the board: it lands through the board's live
// event while the landed message shows. Scoped to `.board-canvas` so non-board views attach nothing.
const bringIntoView = (bead) => {
  stopWatching?.();
  stopWatching = null;
  const canvas = document.querySelector(".board-canvas");
  if (!canvas) return;
  const card = () =>
    [...canvas.querySelectorAll(".card")].find(
      (el) => el.querySelector(".card-id")?.getAttribute("title") === bead,
    );
  const found = card();
  if (found) {
    found.scrollIntoView({ block: "nearest" });
    return;
  }
  const stop = () => {
    watching.disconnect();
    clearTimeout(timer);
    if (stopWatching === stop) stopWatching = null;
  };
  const watching = new MutationObserver(() => {
    if (!canvas.isConnected) {
      stop();
      return;
    }
    const el = card();
    if (el) {
      stop();
      el.scrollIntoView({ block: "nearest" });
    }
  });
  const timer = setTimeout(stop, 10_000);
  watching.observe(canvas, { childList: true, subtree: true });
  stopWatching = stop;
};

// The parent choices are a repo's epics as bead ids: a uid is `<repo>/<bead>`, aligned by index.
const parentOptionsFor = (epics, forRepo) =>
  (epics ?? [])
    .map((entry) => {
      const at = entry.repos?.indexOf(forRepo) ?? -1;
      const uid = at >= 0 ? entry.uids?.[at] : undefined;
      return uid ? { value: uid.slice(forRepo.length + 1), title: entry.title, key: entry.key } : null;
    })
    .filter(Boolean);

// A parent the repo does not offer is no parent, whatever a stale choice or seed said.
const effectiveParentOf = (options, parent) =>
  options.some((option) => option.value === parent) ? parent : "";

// A seed names the repo and parent to start from; a seed repo the board lacks falls back as usual.
const initialRepoOf = (stateValue) => {
  const wanted = stateValue.dialog?.seed?.repo;
  return wanted && stateValue.repos.some((entry) => entry.key === wanted)
    ? wanted
    : stateValue.filters.repo || stateValue.repos[0]?.key || "";
};
const initialParentOf = (stateValue) => stateValue.dialog?.seed?.parent ?? "";

const repoNameOf = (stateValue, repoKey) =>
  stateValue.repos.find((entry) => entry.key === repoKey)?.name ?? repoKey;

// Where the focus goes on close: back to whoever opened the dialog (a lane's add press keeps the
// owner's place), or to the header's New task button when that element is gone.
const backToOpener = (opener) =>
  opener?.isConnected ? opener : document.getElementById("header-new-task");

const titleDescribedBy = (hasNote, isAtCap) =>
  [hasNote && "new-task-title-note", isAtCap && "new-task-title-cap"].filter(Boolean).join(" ") ||
  undefined;

// The view a create will hold: an open task at the head of To do, under its epic when one was
// picked, held by no agent yet. The board's search reads its first details line as the summary.
function prospectiveTask(pickedRepo, pickedParent, options, titleText, detailsText) {
  const when = new Date().toISOString();
  return {
    column: "todo",
    state: "ready",
    request: null,
    repo: pickedRepo,
    epic: options.find((option) => option.value === pickedParent)?.key ?? null,
    agent: null,
    title: titleText,
    summary: detailsText.split("\n")[0] ?? "",
    line: "",
    pr: null,
    id: "",
    created: when,
    updated: when,
  };
}

// Hidden is judged at submit, against the filters and search as they stand then, by the same
// check the board filters with.
function hidesNewTask(stateValue, pickedRepo, pickedParent, options, titleText, detailsText) {
  const prospective = prospectiveTask(pickedRepo, pickedParent, options, titleText, detailsText);
  return !passes(
    prospective,
    stateValue.epics ?? [],
    stateValue.repos,
    stateValue.filters,
    parseQuery(stateValue.query || ""),
    Date.now(),
  );
}

// The card's own Start path: the plan is fetched inside and refusals come back as said. Inline,
// because the landed line tells the refusal itself; the toast would only repeat it.
async function startCreated(pickedRepo, bead, pickedHarness, wantStart) {
  if (!wantStart) return { started: null, startSaid: "" };
  let answer;
  try {
    answer = await runAction(
      { uid: `${pickedRepo}/${bead}`, repo: pickedRepo, id: bead },
      "start",
      { harness: pickedHarness, inline: true },
    );
  } catch (error) {
    answer = { done: false, said: error?.message || "The server did not say why" };
  }
  const started = answer?.done === true;
  return { started, startSaid: started ? "" : answer?.said || "The server did not say why" };
}

function landedText(landed) {
  const mood = landed.started
    ? ` Started with ${landed.harness}.`
    : landed.started === false
      ? ` Not started: ${landed.startSaid}`
      : "";
  return `Created ${landed.bead} in ${landed.repoName}.${mood}`;
}

function LandedMessage({ landed, onClear, onDone, doneRef }) {
  return (
    <div id="new-task-landed" role="status" className="new-task-landed">
      <p>{landedText(landed)}</p>
      {landed.hidden && <p>It is hidden by the current filter.</p>}
      <div className="new-task-actions">
        {landed.hidden && (
          <button id="new-task-clear-filters" type="button" className="av-button" onClick={onClear}>
            Clear filters
          </button>
        )}
        <button
          id="new-task-done"
          ref={doneRef}
          type="button"
          className="av-button"
          data-variant="primary"
          onClick={onDone}
        >
          Done
        </button>
      </div>
    </div>
  );
}

export function NewTaskDialog({ state, dispatch }) {
  const titleRef = useRef(null);
  const doneRef = useRef(null);
  // Whoever opened the dialog takes the focus back on close (a lane's add press keeps the owner's
  // place); the header's New task button stands in when it is gone or nothing held focus.
  const opener = useRef(document.activeElement);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const { title, details, sending, landed } = useSyncExternalStore(subscribe, snapshot);
  // Create unmounts its own button for the landed line: Done takes the focus it occupied.
  useEffect(() => {
    doneRef.current?.focus();
  }, [landed]);
  const [repo, setRepo] = useState(() => initialRepoOf(state));
  const [parent, setParent] = useState(() => initialParentOf(state));
  const [plan, setPlan] = useState(null); // what /create-plan answered: harnesses, default, caps
  const [harness, setHarness] = useState("");
  const [startIt, setStartIt] = useState(false);
  const [titleNote, setTitleNote] = useState("");
  const [said, setSaid] = useState(""); // the server's sentence, on a refusal or no answer

  const options = parentOptionsFor(state.epics, repo);
  const effectiveParent = effectiveParentOf(options, parent);

  // The plan — the agents and the caps — once, as the dialog opens: the repo the ask names is the
  // one the dialog opened on, and its offers do not change while the dialog is open.
  useEffect(() => {
    const controller = new AbortController();
    void createPlan(repo, { signal: controller.signal }).then((answer) => {
      if (controller.signal.aborted) return;
      if (Array.isArray(answer.harnesses)) {
        setPlan(answer);
        setHarness((picked) =>
          answer.harnesses.some((row) => row.name === picked) ? picked : answer.default,
        );
        const cap = answer.caps?.title;
        if (cap !== undefined && snapshot().title.length > cap) {
          update((was) => ({ ...was, title: was.title.slice(0, cap) }));
        }
      } else {
        setSaid(answer.said || "The server did not answer");
      }
    });
    return () => {
      controller.abort();
    };
    // `repo` is the ask, and a change of it asks for that repo's plan again: it is a dep.
  }, [repo]);

  const titleCap = plan?.caps.title;
  const detailsCap = plan?.caps.details;
  // The title is cut at the cap; at it a line under the field says what it is.
  const atCap = titleCap !== undefined && title.length >= titleCap;
  // The details keep every character; over the cap they say so and Create waits.
  const overCap = detailsCap !== undefined && details.length > detailsCap;

  const clearFilters = () => {
    for (const field of Object.keys(state.filters)) dispatch(setFilter(field, ""));
    dispatch(setQuery(""));
  };

  const close = () => {
    update({ landed: null });
    dispatch(closeDialog());
  };

  const submit = async () => {
    const current = snapshot();
    const name = current.title.trim();
    if (!name) {
      setTitleNote("A new task needs a title.");
      titleRef.current?.focus();
      return;
    }
    if (current.sending || overCap) return;
    const { revision } = current;
    const pickedRepo = repo;
    const pickedParent = effectiveParent;
    const pickedHarness = harness;
    const wantStart = startIt;
    const hidden = hidesNewTask(state, pickedRepo, pickedParent, options, name, current.details);
    update({ sending: true });
    const answer = await createTask({
      repo: pickedRepo,
      title: name,
      details: current.details,
      harness: pickedHarness,
      parent: pickedParent,
    });
    if (!answer.done) {
      update({ sending: false });
      if (mounted.current) setSaid(answer.said || "Nothing was created");
      return;
    }
    const sameDraft = snapshot().revision === revision;
    if (sameDraft) update({ title: "", details: "" });
    dispatch(select(`${pickedRepo}/${answer.bead}`));
    bringIntoView(answer.bead);
    const { started, startSaid } = await startCreated(
      pickedRepo,
      answer.bead,
      pickedHarness,
      wantStart,
    );
    // Sending ends only here, so Enter cannot create a second task while the start runs. The
    // landed message is held state: closing and reopening mid-create still shows it on success.
    update({
      sending: false,
      landed: {
        bead: answer.bead,
        repoName: repoNameOf(state, pickedRepo),
        harness: pickedHarness,
        started,
        startSaid,
        hidden,
      },
    });
  };

  // Enter in the title is Create, unless an IME is still composing the half-typed text — a keydown
  // some browsers mark by the key code 229 rather than isComposing creates nothing either.
  const enterCreates = (event) => {
    if (event.key === "Enter" && !event.nativeEvent.isComposing && event.nativeEvent.keyCode !== 229) {
      event.preventDefault();
      void submit();
    }
  };
  // Enter in the details is another line; Cmd or Ctrl+Enter is Create. An IME's Enter is neither.
  const chordCreates = (event) => {
    if (
      event.key === "Enter" &&
      (event.metaKey || event.ctrlKey) &&
      !event.nativeEvent.isComposing &&
      event.nativeEvent.keyCode !== 229
    ) {
      event.preventDefault();
      void submit();
    }
  };

  const repoChanged = (event) => {
    const nextRepo = event.target.value;
    update((was) => ({ ...was, revision: was.revision + 1 }));
    setRepo(nextRepo);
    if (!parentOptionsFor(state.epics, nextRepo).some((option) => option.value === parent)) {
      setParent("");
    }
  };

  const titleChanged = (event) => {
    const text = titleCap === undefined ? event.target.value : event.target.value.slice(0, titleCap);
    update((was) => ({ ...was, title: text, revision: was.revision + 1 }));
    setTitleNote("");
    setSaid("");
  };
  const detailsChanged = (event) => {
    update((was) => ({ ...was, details: event.target.value, revision: was.revision + 1 }));
    setSaid("");
  };

  return (
    <Dialog.Root
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      <Dialog.Portal>
        <Dialog.Backdrop className="new-task-backdrop" />
        <Dialog.Viewport className="new-task-viewport">
          <Dialog.Popup
            id="new-task-dialog"
            className="new-task-popup"
            initialFocus={titleRef}
            finalFocus={() => backToOpener(opener.current)}
          >
          <Dialog.Title className="new-task-heading">New task</Dialog.Title>
          {landed ? (
            <LandedMessage landed={landed} onClear={clearFilters} onDone={close} doneRef={doneRef} />
          ) : (
            <>
          <div className="new-task-fields">
            <label className="new-task-field">
              <span className="new-task-label">Repo</span>
              <span className="new-task-control">
                <select
                  id="new-task-repo"
                  className="av-field new-task-select"
                  value={repo}
                  onChange={repoChanged}
                >
                  {state.repos.map((entry) => (
                    <option key={entry.key} value={entry.key}>
                      {entry.name}
                    </option>
                  ))}
                </select>
                <svg className="new-task-caret" viewBox="0 0 16 16" aria-hidden="true">
                  <path d="M4 6l4 4 4-4" />
                </svg>
              </span>
            </label>
            <label className="new-task-field">
              <span className="new-task-label">Epic / parent</span>
              <span className="new-task-control">
                <select
                  id="new-task-parent"
                  className="av-field new-task-select"
                  value={effectiveParent}
                  onChange={(event) => {
                    update((was) => ({ ...was, revision: was.revision + 1 }));
                    setParent(event.target.value);
                  }}
                >
                  <option value="">No epic</option>
                  {options.map((option) => (
                    <option key={option.key} value={option.value}>
                      {option.title}
                    </option>
                  ))}
                </select>
                <svg className="new-task-caret" viewBox="0 0 16 16" aria-hidden="true">
                  <path d="M4 6l4 4 4-4" />
                </svg>
              </span>
            </label>
            <label className="new-task-field">
              <span className="new-task-label">Title</span>
              <input
                id="new-task-title"
                ref={titleRef}
                className="av-field"
                type="text"
                value={title}
                maxLength={titleCap}
                aria-describedby={titleDescribedBy(titleNote, atCap)}
                onChange={titleChanged}
                onKeyDown={enterCreates}
              />
              {titleNote && (
                <span id="new-task-title-note" className="av-status" data-state="error" role="alert">
                  {titleNote}
                </span>
              )}
              {atCap && (
                <span id="new-task-title-cap" className="av-status" role="status">
                  The title holds at most {titleCap} characters.
                </span>
              )}
            </label>
            <label className="new-task-field">
              <span className="new-task-label">Details</span>
              <textarea
                id="new-task-details"
                className="av-field"
                rows={6}
                value={details}
                aria-describedby={overCap ? "new-task-details-note" : undefined}
                onChange={detailsChanged}
                onKeyDown={chordCreates}
              />
              {overCap && (
                <span
                  id="new-task-details-note"
                  className="av-status"
                  data-state="error"
                  role="alert"
                >
                  The details hold at most {detailsCap} characters — {details.length - detailsCap}{" "}
                  over the cap.
                </span>
              )}
            </label>
            <label className="new-task-field">
              <span className="new-task-label">Agent</span>
              <span className="new-task-control">
                <select
                  id="new-task-agent"
                  className="av-field new-task-select"
                  value={harness}
                  disabled={!plan}
                  onChange={(event) => {
                    update((was) => ({ ...was, revision: was.revision + 1 }));
                    setHarness(event.target.value);
                  }}
                >
                  {(plan?.harnesses ?? []).map((row) => (
                    <option
                      key={row.name}
                      value={row.name}
                      disabled={Boolean(row.available)}
                      title={row.available || undefined}
                    >
                      {row.available ? `${row.name} — ${row.available}` : row.name}
                    </option>
                  ))}
                </select>
                <svg className="new-task-caret" viewBox="0 0 16 16" aria-hidden="true">
                  <path d="M4 6l4 4 4-4" />
                </svg>
              </span>
            </label>
            <label className="new-task-field new-task-check">
              <input
                id="new-task-start"
                type="checkbox"
                checked={startIt}
                disabled={sending}
                onChange={(event) => setStartIt(event.target.checked)}
              />
              <span>Start it when created</span>
            </label>
          </div>
          {said && (
            <p id="new-task-said" className="av-status" data-state="error" role="alert">
              {said}
            </p>
          )}
          <div className="new-task-actions">
            <Dialog.Close id="new-task-cancel" className="av-button">
              Cancel
            </Dialog.Close>
            <button
              id="new-task-create"
              type="button"
              className="av-button"
              data-variant="primary"
              aria-busy={sending || undefined}
              disabled={overCap}
              onClick={() => void submit()}
            >
              {sending ? "Creating…" : "Create"}
            </button>
          </div>
            </>
          )}
          </Dialog.Popup>
        </Dialog.Viewport>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
