// The dialog a Cancel or a Merge runs in: one frame with the task it is about, the choice that
// runs nothing first in the focus, and a Confirm that says when it is off. The helpers here are
// what both dialogs say about the server's answer.
import { useCallback, useEffect, useRef, useState } from "react";
import { Dialog } from "@base-ui/react/dialog";
import { cardId, confirmId } from "../ids.js";
import { closeDialog } from "../state/store.js";
import { PathText } from "./Copy.jsx";
import { GUARD } from "./guard.js";

export const saidBy = (answer) => (typeof answer?.said === "string" && answer.said) || "The server did not say why.";
export const plain = (text) => ({ text, error: false });
export const refusal = (text) => ({ text, error: true });
export const answered = (answer) => ({ text: saidBy(answer), error: answer?.done !== true });

/**
 * A dialog's guard: `held` from `arm`, when its content showed, until it has been shown long enough
 * to confirm. While it is held the Confirm says that it is off.
 */
export function useGuard() {
  const [held, setHeld] = useState(true);
  const wait = useRef(0);
  useEffect(() => () => clearTimeout(wait.current), []);
  return {
    held,
    arm() {
      clearTimeout(wait.current);
      setHeld(true);
      wait.current = setTimeout(() => setHeld(false), GUARD);
    },
  };
}

/** Whether the component is still in the page: an answer that comes after it left is not drawn. */
export function useMounted() {
  const mounted = useRef(true);
  useEffect(
    () => () => {
      mounted.current = false;
    },
    [],
  );
  return mounted;
}

/**
 * The dialog's frame: its name, the task it is about, and the choice that runs nothing first in the
 * focus. `confirm` is the Confirm's own props, or nothing while none is offered.
 */
export function Frame({ name, title, task, dispatch, safe, said, confirm, retry = null, effects = "", children }) {
  const keep = useRef(null);
  const opener = useRef(document.activeElement);
  const inDrawer = useRef(Boolean(opener.current?.closest?.(".drawer")));
  // Where the focus goes when the dialog closes and the button that opened it is gone: to what
  // still stands for the task where that button was. The drawer, when the task's new state took
  // the button out of its bar; the task's card, when the button was in the card's summary, which
  // closed as the dialog took the focus.
  const stands = () => {
    const drawer = document.querySelector(".drawer");
    const card = task && document.getElementById(cardId(task.short));
    return (inDrawer.current ? (drawer ?? card) : (card ?? drawer)) ?? true;
  };
  // Where the focus goes when the dialog closes. Back to the button that opened it while it stands.
  // When it is gone, what stands takes it - focused here, not returned to the library: the library
  // focuses its return element only when it is tabbable and its first tabbable child otherwise,
  // and a card the roving keys park at tabIndex -1 would hand the focus to its bulk box instead.
  const returnFocus = () => {
    if (opener.current?.isConnected) return opener.current;
    const target = stands();
    if (!target || target === true) return target;
    requestAnimationFrame(() => {
      if (document.activeElement === document.body) target.focus();
    });
    return false;
  };
  // The Confirm leaves once the server answered it, or gives way to another step's. React detaches
  // its ref while it still holds the focus: the choice that runs nothing takes it then.
  const watch = useCallback(
    (element) => () => {
      if (document.activeElement === element) keep.current?.focus();
    },
    [],
  );
  return (
    <Dialog.Root open onOpenChange={(open) => open || dispatch(closeDialog())}>
      <Dialog.Portal>
        <Dialog.Backdrop className="confirm-backdrop" />
        <Dialog.Popup
          id={confirmId(name)}
          className="confirm"
          initialFocus={keep}
          // Described by what the press would do, after the task it is about: what a screen reader
          // reads as the dialog opens.
          aria-describedby={[task && confirmId(name, "task"), effects].filter(Boolean).join(" ") || undefined}
          // Back to the button that opened the dialog, so the focus is never dropped to the page.
          finalFocus={returnFocus}
        >
          <Dialog.Title className="confirm-title">{title}</Dialog.Title>
          {task && (
            <Dialog.Description id={confirmId(name, "task")} className="confirm-task">
              {task.title}
              {task.agent && ` · ${task.agent.label}`}
            </Dialog.Description>
          )}
          {children}
          {said.summary && (
            <ul id={confirmId(name, "summary")} className="confirm-summary" role="status">
              {said.summary.map(({ line, warns }, at) => (
                <li key={line} data-warns={warns || undefined}>
                  {warns && <span className="confirm-warn">Warning: </span>}
                  {withPaths(line, confirmId(name, `summary-${at}`))}
                </li>
              ))}
            </ul>
          )}
          {said.text && said.summary && (
            // The server's whole answer, a sentence for each step, kept for whoever wants it.
            <details className="confirm-details">
              <summary>Details</summary>
              <p id={confirmId(name, "said")} className="av-status confirm-said">
                {said.text}
              </p>
            </details>
          )}
          {said.text && !said.summary && (
            <p
              id={confirmId(name, "said")}
              className="av-status confirm-said"
              role={said.error ? "alert" : "status"}
              data-state={said.error ? "error" : undefined}
            >
              {said.text}
            </p>
          )}
          <div className="confirm-buttons">
            {/* The frame closes itself: base-ui's own close handler does not run for a real click
                here, so the button that runs nothing dispatches the close the dialog listens to. */}
            <Dialog.Close
              ref={keep}
              id={confirmId(name, "keep")}
              className="av-button"
              onClick={() => dispatch(closeDialog())}
            >
              {safe}
            </Dialog.Close>
            {retry && (
              <button type="button" id={confirmId(name, "retry")} className="av-button" onClick={retry}>
                Retry
              </button>
            )}
            {confirm && <Confirm key={confirm.id} watch={watch} {...confirm} />}
          </div>
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

/** A dialog's Confirm: pending, it says so in words and takes no press; off, it says why and keeps the focus. */
export function Confirm({ id, label, busy = "", off = false, held = false, danger = false, describedBy, press, watch }) {
  return (
    <button
      ref={watch}
      type="button"
      id={id}
      className="av-button"
      data-variant={danger ? "danger" : "primary"}
      // Off only until the dialog has been shown long enough to read: drawn filled, and fainter.
      data-held={held || undefined}
      aria-busy={busy ? true : undefined}
      aria-disabled={off || undefined}
      aria-describedby={describedBy}
      onClick={() => off || press()}
    >
      {busy || label}
    </button>
  );
}

// A folder's absolute path in a sentence: after a space, up to the stop or the colon after it.
const PATH = /(?<=^|\s)(\/[^\s:,;]*[^\s:,;.])/;

/** A sentence with each path in it on one line, cut in its middle and copied at a press; `id` and
 * the path's place in the sentence name each. */
export function withPaths(text, id) {
  return text.split(PATH).map((part, at) => (at % 2 ? <PathText key={at} id={`${id}-path-${(at - 1) / 2}`} path={part} /> : part));
}
