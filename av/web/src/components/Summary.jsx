// A card's summary, drawn in the card's popover beside the card, into the free space on its right (on
// its left where the window has none), so it never covers the next card of its column: the full id,
// the state's label (its one status line), the whole title the card cuts, each open task it waits on (short id and
// title), the agent's label and its activity line, the first lines of the task's summary, and the
// button of its primary action. Clicks are stopped at the popup: a press inside is no click on the card, or a press on the
// button would select and open the task too.
import { useEffect, useState } from "react";
import { Popover } from "@base-ui/react/popover";
import { Tooltip } from "@base-ui/react/tooltip";
import { runAction, startPlan, startable } from "../actions.js";
import { startBody } from "../confirm.js";

// The verbs a Start's press may post: the one the plan's pick decides.
const STARTS = ["start", "trust_start"];

// The page's own tab stops, in order: what Tab visits while no summary is open. A summary and the
// popover's focus guards are no part of that order.
export const pageStops = () =>
  [...document.querySelectorAll("a[href],button,input,select,textarea,[tabindex]")].filter(
    (el) =>
      el.tabIndex >= 0 &&
      !el.disabled &&
      el.checkVisibility() &&
      !el.closest("[data-base-ui-focus-guard], .card-summary"),
  );

export function Summary({ task, blockers = [], close }) {
  // `answer` is the one primary that is no action of the view: it opens the permission request.
  const action = task.actions.find((each) => each.verb === task.primary);
  const cardId = `card-${task.short}`;
  // For a start the button names the verb its press posts, which the harness the plan picks first
  // decides: Trust and start when that one asks to trust a folder, though the task's own does not.
  const [plan, setPlan] = useState(null);
  const starting = STARTS.includes(task.primary);
  useEffect(() => {
    setPlan(null);
    if (!starting) return undefined;
    let current = true;
    startPlan(task).then((read) => {
      if (current && read.plan) setPlan(read.plan);
    });
    return () => {
      current = false;
    };
  }, [task.uid, task.primary, task.harness, starting]);
  const posted = plan ? startBody(plan, startable(plan)[0] ?? plan.chosen) : null;
  const words = posted ? plan.verbs?.[posted.verb] : null;
  // What a press changes, said before it as the action bar says it: the tip of the verb pressed.
  const tip = words?.tip ?? action?.tip ?? "";
  const buttonId = `card-${task.short}-action-${task.primary}`;
  return (
    <Popover.Portal>
      <Popover.Positioner
        side="right"
        align="start"
        sideOffset={8}
        collisionPadding={8}
        // Right or left of the card, never under it, where it would cover the next card.
        collisionAvoidance={{ side: "flip", align: "shift", fallbackAxisSide: "none" }}
      >
        <Popover.Popup
          id={`summary-${task.short}`}
          className="card-summary"
          // The summary opens under focus, but the focus stays on the card: Enter there opens the
          // task, and the next Tab is what lands on this popup's action button.
          initialFocus={false}
          onClick={(event) => event.stopPropagation()}
          onBlur={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget)) close();
          }}
          onKeyDown={(event) => {
            if (event.key !== "Tab") return;
            // The popup sits in a portal at the body's end, so a plain Tab from its button would
            // leave the page's focus order. Back rests on the card again; forward moves to
            // whatever would follow the card in the page's own order.
            const card = document.getElementById(cardId);
            if (!card) return;
            event.preventDefault();
            if (event.shiftKey) {
              card.focus();
              return;
            }
            const stops = pageStops();
            stops[stops.indexOf(card) + 1]?.focus();
          }}
        >
          <header className="summary-head">
            <Popover.Title render={<code className="summary-id" />}>{task.id}</Popover.Title>
            <span className="summary-label" data-state={task.state}>
              {task.label}
            </span>
          </header>
          <p className="summary-title">{task.title}</p>
          {blockers.length > 0 && (
            <ul className="summary-blockers">
              {blockers.map(({ id, title }) => (
                <li key={id} className="summary-blocker">
                  <code>{id}</code>
                  <span>{title}</span>
                </li>
              ))}
            </ul>
          )}
          {task.agent && <p className="summary-agent">{task.agent.label}</p>}
          {/* A waiting task's line says what its label and blockers say already. */}
          {task.line && task.state !== "waiting" && task.line !== task.label && <p className="summary-line">{task.line}</p>}
          {task.summary && <p className="summary-text">{task.summary}</p>}
          {task.primary && (
            <Tooltip.Root disableHoverablePopup>
              <Tooltip.Trigger
                render={<button type="button" />}
                className="summary-action"
                id={buttonId}
                aria-description={tip || undefined}
                onClick={(event) => {
                  event.stopPropagation();
                  runAction(task, task.primary, plan ? { plan } : {});
                }}
              >
                {words?.label ?? action?.label ?? "Answer"}
              </Tooltip.Trigger>
              {tip && (
                <Tooltip.Portal>
                  <Tooltip.Positioner side="bottom" align="start" sideOffset={6} collisionPadding={8}>
                    <Tooltip.Popup className="action-tip" id={`${buttonId}-tip`}>
                      {tip}
                    </Tooltip.Popup>
                  </Tooltip.Positioner>
                </Tooltip.Portal>
              )}
            </Tooltip.Root>
          )}
        </Popover.Popup>
      </Popover.Positioner>
    </Popover.Portal>
  );
}
