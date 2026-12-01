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
  const [plan, setPlan] = useState(null);
  useEffect(() => {
    setPlan(null);
    if (!enabled) return undefined;
    const controller = new AbortController();
    startPlan(task, { signal: controller.signal }).then((read) => {
      if (!controller.signal.aborted && read?.plan) setPlan(read.plan);
    });
    return () => controller.abort();
  }, [task.uid, task.harness, enabled, key]);
  return plan;
}
