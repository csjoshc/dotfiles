// Where a new task is written. A stub: its root and a Close.
import { closeDialog } from "../state/store.js";

export function NewTaskDialog({ dispatch }) {
  return (
    <div id="new-task-dialog" role="dialog" aria-label="New task">
      <button type="button" onClick={() => dispatch(closeDialog())}>
        Close
      </button>
    </div>
  );
}
