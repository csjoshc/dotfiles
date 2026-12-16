// What the server refused, in its own words, and what else the board must say once (a task that
// left it): one line each, kept until its close is pressed or, for a refused press, until its
// button is pressed again, which the store takes as the refusal answered. A refusal the pressed
// view tells beside its button (`inline`, the attention panel's fix) is not repeated here, and
// neither is a success (`done`), which its pressed view confirms inline where it was pressed.
import { drawerPart, drawerRoot } from "../ids.js";
import { dismissNotice, taskOf } from "../state/store.js";
import { CROSS } from "./icons.js";
import "./Toasts.css";

// A refusal has no id of its own: each object gets a key when it is first drawn, so a line that
// goes takes no other line's place.
const keys = new WeakMap();
let drawn = 0;
const keyOf = (refusal) => keys.get(refusal) ?? keys.set(refusal, ++drawn).get(refusal);

export function Toasts({ state, dispatch }) {
  const close = (refusal, line) => {
    // The focus the closed line's button held goes to the next line's, else to the button that
    // was refused, else to the list: never to the page.
    const next = (line.nextElementSibling ?? line.previousElementSibling)?.querySelector("button");
    const short = taskOf(state, refusal.uid)?.short;
    const pressed = document.getElementById(drawerPart(drawerRoot(short), `action-${refusal.verb}`));
    (next ?? pressed ?? line.parentElement).focus();
    dispatch(dismissNotice(refusal));
  };
  return (
    <div id="toasts" tabIndex={-1} role="region" aria-label="Notices">
      {state.refusals.filter((refusal) => !refusal.inline && !refusal.done).map((refusal) => (
        <div key={keyOf(refusal)} className="av-status toast" data-state="error" role="alert">
          <span className="toast-said">{refusal.said}</span>
          <button
            type="button"
            className="toast-close"
            aria-label="Close"
            onClick={(event) => close(refusal, event.currentTarget.parentElement)}
          >
            <svg className="action-icon" viewBox="0 0 16 16" aria-hidden="true">
              <path d={CROSS} />
            </svg>
          </button>
        </div>
      ))}
    </div>
  );
}
