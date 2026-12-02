// Shared start-plan fetch hook with AbortController cancellation.
import { useEffect, useState } from "react";
import { startPlan } from "../actions.js";

/**
 * Fetch the start plan for `task` while `enabled` is true, cancelling any superseded or unmounted
 * request.
 * @param {{uid: string, repo: string, id: string, harness?: string}} task
 * @param {boolean} enabled
 * @param {string} [key] extra dependency key (such as the active start verb)
 */
export function useStartPlan(task, enabled, key = "") {
  // The plan and the uid it was read for. Clearing in an effect would draw the old task's plan for
  // one frame after a switch; reading it back by uid never shows a plan that is not this task's.
  const [held, setHeld] = useState({ uid: null, plan: null });
  useEffect(() => {
    if (!enabled) {
      setHeld({ uid: task.uid, plan: null });
      return undefined;
    }
    const controller = new AbortController();
    startPlan(task, { signal: controller.signal }).then((read) => {
      if (!controller.signal.aborted && read?.plan) setHeld({ uid: task.uid, plan: read.plan });
    });
    return () => controller.abort();
  }, [task.uid, task.harness, enabled, key]);
  return held.uid === task.uid ? held.plan : null;
}
