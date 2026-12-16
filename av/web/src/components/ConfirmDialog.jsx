// What a Cancel, a Merge or a Stop will do, before it runs: a dialog over the board that reads the
// effects from the server, waits for one Confirm and shows the server's answer in place. Nothing
// that changes anything is posted before that press, and Esc or the safe button closes the dialog
// with nothing run. A merge also needs the owner's passkey, given in a window of the server's own:
// the server checks it, and the dialog only says what came of it. The frame is dialogFrame.jsx, the
// passkey passkey.js, and Cancel and Merge are each their own file. Stop reads nothing from the
// server before its Confirm, so the dispatcher's own file carries it below.
import { useEffect, useRef, useState } from "react";
import * as api from "../api.js";
import { confirmId } from "../ids.js";
import { settled, taskOf } from "../state/store.js";
import { Cancel } from "./CancelDialog.jsx";
import { answered, Frame, plain, saidBy, useGuard, useMounted } from "./dialogFrame.jsx";
import { Merge } from "./MergeDialog.jsx";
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

// What a Stop will do, before it runs: the one sentence the server gives the verb, one Confirm
// guarded like the other dialogs', and the answer in place. Nothing is stopped before the press,
// and a failed stop stays confirmable in the dialog.
function Stop({ task, dispatch }) {
  // ready, posting, or over once the server answered the Confirm
  const [phase, setPhase] = useState("ready");
  const [said, setSaid] = useState(plain("Nothing is stopped until you press Confirm stop."));
  const guard = useGuard();
  const mounted = useMounted();
  const sent = useRef(false);
  const tip = task.actions.find(({ verb }) => verb === "stop")?.tip;

  useEffect(() => {
    guard.arm();
  }, []);

  const confirm = async () => {
    if (phase !== "ready" || sent.current || guard.held) return;
    sent.current = true;
    setPhase("posting");
    setSaid(plain(""));
    const answer = await api.post("/act", { task, verb: "stop" });
    // A dialog closed meanwhile cannot say it: a refusal is then the board's to show.
    if (!mounted.current) return void dispatch(settled(task.uid, "stop", saidBy(answer), answer?.done === true));
    setSaid(answered(answer));
    if (answer?.done === true) {
      setPhase("over");
      return;
    }
    // A failed stop stays in the dialog, confirmable again.
    sent.current = false;
    guard.arm();
    setPhase("ready");
  };
  return (
    <Frame
      name="stop"
      title={`Stop ${task.id}?`}
      task={task}
      dispatch={dispatch}
      safe={phase === "over" ? "Close" : "Keep working"}
      said={said}
      effects={tip ? confirmId("stop", "effects") : ""}
      confirm={
        (phase === "ready" || phase === "posting") && {
          id: confirmId("stop", "go"),
          label: "Confirm stop",
          busy: phase === "posting" ? "Stopping…" : "",
          off: phase === "ready" && guard.held,
          held: phase === "ready" && guard.held,
          danger: true,
          describedBy: tip ? confirmId("stop", "effects") : undefined,
          press: confirm,
        }
      }
    >
      {tip && (
        <ul id={confirmId("stop", "effects")} className="confirm-effects">
          <li>{tip}</li>
        </ul>
      )}
    </Frame>
  );
}
