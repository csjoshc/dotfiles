// The New task modal the header's New task opens: a Base UI dialog over the board holding the
// repo, the title, the details and the agent. Create posts one /create; on its success the dialog
// closes and the new card is selected and scrolled into view when its event arrives, and on a
// refusal or a server that does not answer the dialog stays open with the server's sentence. Text
// typed is a draft kept for the next open; the page's reload is the draft's end.
import { useEffect, useRef, useState } from "react";
import { Dialog } from "@base-ui/react/dialog";
import * as api from "../api.js";
import { closeDialog, select } from "../state/store.js";
import "./NewTaskDialog.css";

// The text a closed dialog keeps for the next open on this page. The repo and the agent are read
// again each time: they follow the filter and the plan, never a stale choice.
const draft = { title: "", details: "", revision: 0 };

// A create is out of whichever open of the dialog sent it — the guard belongs to the create, not to
// the dialog instance, so a reopened dialog reads it as pending and files no second. `told` keeps
// the open dialog's pending sign in step when the create lands or is refused.
const out = { create: false, told: new Set() };

// Scroll a new card into view once it is drawn: it lands through the board's live event after the
// dialog has closed, so a mutation observer is the place that sees it. Nothing scrolls if the card
// never arrives — a create the board loses still leaves the card where it would have been seen.
const bringIntoView = (bead) => {
  const card = () =>
    [...document.querySelectorAll(".card")].find(
      (el) => el.querySelector(".card-id")?.getAttribute("title") === bead,
    );
  const found = card();
  if (found) {
    found.scrollIntoView({ block: "nearest" });
    return;
  }
  const watching = new MutationObserver(() => {
    const el = card();
    if (el) {
      watching.disconnect();
      el.scrollIntoView({ block: "nearest" });
    }
  });
  watching.observe(document.body, { childList: true, subtree: true });
  setTimeout(() => watching.disconnect(), 30_000);
};

export function NewTaskDialog({ state, dispatch }) {
  const titleRef = useRef(null);
  const [repo, setRepo] = useState(() => state.filters.repo || state.repos[0]?.key || "");
  const [title, setTitle] = useState(draft.title);
  const [details, setDetails] = useState(draft.details);
  const [plan, setPlan] = useState(null); // what /create-plan answered: harnesses, default, caps
  const [harness, setHarness] = useState("");
  const [titleNote, setTitleNote] = useState("");
  const [said, setSaid] = useState(""); // the server's sentence, on a refusal or no answer
  const [sending, setSending] = useState(out.create);

  // The pending sign follows the create, which a reopen may not have sent: `out` tells the opens
  // when a create goes out and when it lands.
  useEffect(() => {
    const tell = () => setSending(out.create);
    out.told.add(tell);
    return () => out.told.delete(tell);
  }, []);

  // The plan — the agents and the caps — once, as the dialog opens: the repo the ask names is the
  // one the dialog opened on, and its offers do not change while the dialog is open.
  useEffect(() => {
    let live = true;
    void api.post("/create-plan", { repo }).then((answer) => {
      if (!live) return;
      if (Array.isArray(answer.harnesses)) {
        setPlan(answer);
        setHarness((picked) =>
          answer.harnesses.some((row) => row.name === picked) ? picked : answer.default,
        );
        setTitle((text) => {
          const capped = text.slice(0, answer.caps?.title ?? text.length);
          draft.title = capped;
          return capped;
        });
      } else {
        setSaid(answer.said || "The server did not answer");
      }
    });
    return () => {
      live = false;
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
    const name = title.trim();
    if (!name) {
      setTitleNote("A new task needs a title.");
      titleRef.current?.focus();
      return;
    }
    if (out.create || overCap) return;
    out.create = true;
    out.told.forEach((tell) => tell());
    const revision = draft.revision;
    const answer = await api.post("/create", { repo, title: name, details, harness });
    out.create = false;
    out.told.forEach((tell) => tell());
    if (!answer.done) {
      setSaid(answer.said || "Nothing was created");
      return;
    }
    const sameDraft = draft.revision === revision;
    if (sameDraft) draft.title = draft.details = "";
    dispatch(select(`${repo}/${answer.bead}`));
    bringIntoView(answer.bead);
    if (sameDraft && out.told.size) close();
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
    draft.revision++;
    const text = titleCap === undefined ? event.target.value : event.target.value.slice(0, titleCap);
    draft.title = text;
    setTitle(text);
    setTitleNote("");
    setSaid("");
  };
  const detailsChanged = (event) => {
    draft.revision++;
    draft.details = event.target.value;
    setDetails(event.target.value);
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
                    draft.revision++;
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
                    draft.revision++;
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
