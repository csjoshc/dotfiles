// The board's keyboard shortcuts. A stub: its root and a Close.
import { closeDialog } from "../state/store.js";

export function HelpOverlay({ dispatch }) {
  return (
    <div id="help-overlay" role="dialog" aria-label="Keyboard shortcuts">
      <button type="button" onClick={() => dispatch(closeDialog())}>
        Close
      </button>
    </div>
  );
}
