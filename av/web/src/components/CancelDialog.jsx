// What a Cancel will do, before it runs: the effects the server read, one Confirm, and the answer
// in place. Nothing is stopped, closed or removed before the press.
import { useEffect, useRef, useState } from "react";
import * as api from "../api.js";
import { cancelBody, cancelPlanOf, cancelSays } from "../confirm.js";
import { confirmId } from "../ids.js";
import { settled } from "../state/store.js";
import { answered, Frame, plain, refusal, saidBy, useGuard, useMounted, withPaths } from "./dialogFrame.jsx";

export function Cancel({ task, dispatch }) {
  const [plan, setPlan] = useState(null);
  // reading, failed, ready, posting, or over once the server answered the Confirm
  const [phase, setPhase] = useState("reading");
  const [said, setSaid] = useState(plain("Reading what a cancel will do…"));
  const guard = useGuard();
  const mounted = useMounted();
  const sent = useRef(false);
  const run = useRef(0);

  const load = () => {
    const at = ++run.current;
    setPhase("reading");
    setSaid(plain("Reading what a cancel will do…"));
    api.post("/cancel-plan", { task }).then((answer) => {
      if (!mounted.current || run.current !== at) return;
      const read = cancelPlanOf(task.id, answer);
      if (!read) {
        setSaid(refusal(`What a cancel would do could not be read: ${saidBy(answer)}`));
        setPhase("failed");
        return;
      }
      setPlan(read);
      setSaid(plain("Nothing is stopped, closed or removed until you press Confirm cancel."));
      guard.arm();
      setPhase("ready");
    });
  };
  useEffect(() => {
    load();
  }, []);

  const confirm = async () => {
    if (phase !== "ready" || sent.current || guard.held) return;
    sent.current = true;
    setPhase("posting");
    setSaid(plain(""));
    const answer = await api.post("/act", { task, ...cancelBody({ bead: task.id }) });
    // A dialog closed meanwhile cannot say it: a refusal is then the board's to show.
    if (!mounted.current) return void dispatch(settled(task.uid, "cancel", saidBy(answer), answer?.done === true));
    setSaid(answered(answer));
    if (answer?.done === true) {
      setPhase("over");
      return;
    }
    // A failed Cancel stays in the dialog, confirmable again: closing it to retry would lose the read.
    sent.current = false;
    guard.arm();
    setPhase("ready");
  };
  return (
    <Frame
      name="cancel"
      title={`Cancel ${task.id}?`}
      task={task}
      dispatch={dispatch}
      safe={phase === "over" || phase === "failed" ? "Close" : "Keep working"}
      said={said}
      retry={phase === "failed" ? load : null}
      effects={plan ? confirmId("cancel", "effects") : ""}
      confirm={
        (phase === "ready" || phase === "posting") && {
          id: confirmId("cancel", "go"),
          label: "Confirm cancel",
          busy: phase === "posting" ? "Cancelling…" : "",
          off: phase === "ready" && guard.held,
          held: phase === "ready" && guard.held,
          danger: true,
          describedBy: confirmId("cancel", "effects"),
          press: confirm,
        }
      }
    >
      {plan && (
        <ul id={confirmId("cancel", "effects")} className="confirm-effects">
          {cancelSays(plan).map((line, at) => (
            <li key={line}>{withPaths(line, confirmId("cancel", `effect-${at}`))}</li>
          ))}
        </ul>
      )}
    </Frame>
  );
}
