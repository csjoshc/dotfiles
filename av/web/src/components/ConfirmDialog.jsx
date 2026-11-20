// What a Cancel or a Merge would do, before it runs. A stub: its root, named for the dialog, and a
// Close.
import { closeDialog } from "../state/store.js";

export function ConfirmDialog({ state, dispatch }) {
  const { name } = state.dialog;
  return (
    <div id={`confirm-${name}`} role="dialog" aria-label={`Confirm ${name}`}>
      <button type="button" onClick={() => dispatch(closeDialog())}>
        Close
      </button>
    </div>
  );
}
