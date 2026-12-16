// What a Cancel, a Merge or a Stop will do, before it runs: a dialog over the board that reads the
// effects from the server, waits for one Confirm and shows the server's answer in place. Nothing
// that changes anything is posted before that press, and Esc or the safe button closes the dialog
// with nothing run. A merge also needs the owner's passkey, given in a window of the server's own:
// the server checks it, and the dialog only says what came of it. The frame is dialogFrame.jsx, the
// passkey passkey.js, and each dialog its own file.
import { taskOf } from "../state/store.js";
import { Cancel } from "./CancelDialog.jsx";
import { Frame, plain } from "./dialogFrame.jsx";
import { Merge } from "./MergeDialog.jsx";
import { Stop } from "./StopDialog.jsx";
import "./ConfirmDialog.css";

export { mergedSummary } from "./MergeDialog.jsx";

const TITLES = { merge: "Merge a task", stop: "Stop a task" };

export function ConfirmDialog({ state, dispatch }) {
  const { name, uid } = state.dialog;
  const task = taskOf(state, uid);
  if (!task) {
    const gone = plain("This task is no longer on the board.");
    return <Frame name={name} title={TITLES[name] ?? "Cancel a task"} dispatch={dispatch} safe="Close" said={gone} />;
  }
  const Kind = name === "merge" ? Merge : name === "stop" ? Stop : Cancel;
  // One dialog, one task: a dialog opened on another task reads that task's effects anew.
  return <Kind key={uid} task={task} dispatch={dispatch} />;
}
