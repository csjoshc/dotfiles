// The New task modal the header's New task opens: a Base UI dialog over the board holding the
// repo, the title, the details and the agent. Create posts one /create; on its success the dialog
// closes and the new card is selected and scrolled into view when its event arrives, and on a
// refusal or a server that does not answer the dialog stays open with the server's sentence. Text
// typed is a draft kept for the next open; the page's reload is the draft's end.
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Dialog } from "@base-ui/react/dialog";
import { createPlan, createTask } from "../actions.js";
import { closeDialog, select } from "../state/store.js";
import "./NewTaskDialog.css";

// The draft text and in-flight create belong to the page across reopens; repo and agent are read
// again each time so they follow the filter and the plan, never a stale choice.
let held = { title: "", details: "", revision: 0, sending: false };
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
// event after the dialog has closed. Scoped to `.board-canvas` so non-board views attach nothing.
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

export function NewTaskDialog({ state, dispatch }) {
  const titleRef = useRef(null);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const { title, details, sending } = useSyncExternalStore(subscribe, snapshot);
  const [repo, setRepo] = useState(() => state.filters.repo || state.repos[0]?.key || "");
  const [plan, setPlan] = useState(null); // what /create-plan answered: harnesses, default, caps
  const [harness, setHarness] = useState("");
  const [titleNote, setTitleNote] = useState("");
  const [said, setSaid] = useState(""); // the server's sentence, on a refusal or no answer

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

  const close = () => {
    dispatch(closeDialog());
    // The store's change unmounts the dialog outright, so the library's own return of the focus
    // never runs; the focus goes back to the button the dialog opened from here.
    requestAnimationFrame(() => document.getElementById("header-new-task")?.focus());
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
    update({ sending: true });
    const answer = await createTask({ repo, title: name, details: current.details, harness });
    update({ sending: false });
    if (!answer.done) {
      if (mounted.current) setSaid(answer.said || "Nothing was created");
      return;
    }
    const sameDraft = snapshot().revision === revision;
    if (sameDraft) update({ title: "", details: "" });
    dispatch(select(`${repo}/${answer.bead}`));
    bringIntoView(answer.bead);
    if (sameDraft && listeners.size > 0) close();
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
            finalFocus={() => document.getElementById("header-new-task")}
          >
          <Dialog.Title className="new-task-heading">New task</Dialog.Title>
          <div className="new-task-fields">
            <label className="new-task-field">
              <span className="new-task-label">Repo</span>
              <span className="new-task-control">
                <select
                  id="new-task-repo"
                  className="av-field new-task-select"
                  value={repo}
                  onChange={(event) => {
                    update((was) => ({ ...was, revision: was.revision + 1 }));
                    setRepo(event.target.value);
                  }}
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
              <span className="new-task-label">Title</span>
              <input
                id="new-task-title"
                ref={titleRef}
                className="av-field"
                type="text"
                value={title}
                maxLength={titleCap}
                aria-describedby={
                  [titleNote && "new-task-title-note", atCap && "new-task-title-cap"]
                    .filter(Boolean)
                    .join(" ") || undefined
                }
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
          </Dialog.Popup>
        </Dialog.Viewport>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
