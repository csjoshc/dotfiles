// What the sweep found wrong in the trackers. A stub: its root and a Close.
import { closeDialog } from "../state/store.js";

export function Attention({ dispatch }) {
  return (
    <div id="attention-panel" role="dialog" aria-label="Needs attention">
      <button type="button" onClick={() => dispatch(closeDialog())}>
        Close
      </button>
    </div>
  );
}
