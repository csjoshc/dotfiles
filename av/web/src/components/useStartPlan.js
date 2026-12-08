// Shared start-plan fetch hook with AbortController cancellation, and the plans it has already read.
import { useEffect, useState } from "react";
import { startPlan } from "../actions.js";

// The plans read, by what they are of. A task looked at again answers from here with no request,
// though the board's revision moved on meanwhile: a plan is of the task's state, the harness it
// runs on and the action offered, so any of those changing says it is another plan.
const plans = new Map();

/** What a start plan is of: the task, its state, its harness, the action offered, and the press's verb. */
export function planKey(task, verb = "") {
  return [task.uid, task.state ?? "", task.harness ?? "", task.primary ?? "", verb].join("\u0000");
}

/**
 * Fetch the start plan for `task` while `enabled` is true, cancelling any superseded or unmounted
 * request. One already read for the same fields is answered from the cache, with no request.
 * @param {{uid: string, repo: string, id: string, state?: string, harness?: string}} task
 * @param {boolean} enabled
 * @param {string} [key] extra dependency key (such as the active start verb)
 */
export function useStartPlan(task, enabled, key = "") {
  const of = planKey(task, key);
  // The plan and the uid it was read for. Clearing in an effect would draw the old task's plan for
  // one frame after a switch; reading it back by uid never shows a plan that is not this task's.
  const [held, setHeld] = useState({ uid: null, plan: null });
  useEffect(() => {
    if (!enabled) {
      setHeld({ uid: task.uid, plan: null });
      return undefined;
    }
    const known = plans.get(of);
    if (known) {
      setHeld({ uid: task.uid, plan: known });
      return undefined;
    }
    const controller = new AbortController();
    startPlan(task, { signal: controller.signal }).then((read) => {
      if (controller.signal.aborted || !read?.plan) return;
      plans.set(of, read.plan);
      setHeld({ uid: task.uid, plan: read.plan });
    });
    return () => controller.abort();
  }, [of, task.uid, enabled]);
  return held.uid === task.uid ? held.plan : null;
}
