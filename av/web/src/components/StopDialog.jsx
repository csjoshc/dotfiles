// What a Stop will do, before it runs: the one sentence the server gives the verb, one Confirm
// guarded like the other dialogs', and the answer in place. Nothing is stopped before the press,
// and a failed stop stays confirmable in the dialog.
import { useEffect, useRef, useState } from "react";
import * as api from "../api.js";
import { confirmId } from "../ids.js";
import { settled } from "../state/store.js";
import { answered, Frame, plain, saidBy, useGuard, useMounted } from "./dialogFrame.jsx";

export function Stop({ task, dispatch }) {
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
