// One task on the Board view, in two rows: the title on top (two lines at most; the summary holds the
// whole of it), and under it the state dot, the id (whole, as `mark.id` gives it: without its repo's
// prefix while one repo is shown), the chip of a state the column does not say
// alone (Failed, Stopped, behind main, what it waits on, claimed outside), the pull request's number
// with Draft when it is one, the epic (ungrouped only, `epic` its title), the agent, and the tag of
// its place in a selection's chain. A click selects the task and opens its drawer, Enter on a focused
// card does the same; hover or focus opens the card's summary, which holds the primary action.
import { memo, useState } from "react";
import { Popover } from "@base-ui/react/popover";
import { hover, openDrawer, select } from "../state/store.js";
import { Summary, pageStops } from "./Summary.jsx";

const ALONE = { blockers: [] };

// The chip of a state its column holds beside others, from the label the server gives it; "" for a
// state the column names by itself. A task that waits on others names the first open one by its
// short id, and how many more.
function subState(task, blockers) {
  switch (task.state) {
    case "failed":
      return "Failed";
    case "stopped":
      if (task.label === "Stopped, behind main") return "Behind main";
      return task.label === "Handed to a terminal" ? "In a terminal" : "Stopped";
    case "waiting":
      return blockers.length
        ? `Waiting on ${blockers[0].id}${blockers.length > 1 ? ` +${blockers.length - 1}` : ""}`
        : task.label;
    case "held":
      return "Claimed outside";
    default:
      return "";
  }
}

export const Card = memo(function Card({ task, dispatch, tag = "", picked = false, dimmed = false, epic = "", mark = ALONE }) {
  const [open, setOpen] = useState(false);
  const summaryId = `summary-${task.short}`;
  const sub = subState(task, mark.blockers);
  const openTask = () => {
    dispatch(select(task.uid));
    dispatch(openDrawer(task.uid));
  };
  const classes = ["card", picked && "selected", (tag || picked) && "related", dimmed && "dim"]
    .filter(Boolean)
    .join(" ");
  const body = (
    <div
      id={`card-${task.short}`}
      className={classes}
      data-state={task.state}
      tabIndex={0}
      aria-label={`${task.id} ${task.title} — ${task.label}`}
      // The selection shown to assistive technology as the graph's nodes show it.
      aria-pressed={picked}
      onClick={openTask}
      onMouseEnter={() => dispatch(hover(task.uid))}
      onMouseLeave={() => dispatch(hover(null))}
      // Focus opens the summary at once; blur closes it unless focus moved into it.
      onFocus={() => setOpen(true)}
      onBlur={(event) => {
        const popup = document.getElementById(summaryId);
        if (!popup?.contains(event.relatedTarget)) setOpen(false);
      }}
      onKeyDown={(event) => {
        const { key, shiftKey, currentTarget } = event;
        if (key === "Enter") {
          event.preventDefault();
          openTask();
        } else if (key === "Tab") {
          // Tab lands on the summary's button when it holds one. Otherwise, and on Shift+Tab, the
          // focus moves on in the page's own order: the popover's focus guards around an open
          // summary would hand it back to a card whose summary holds no button.
          const button = !shiftKey && open && document.getElementById(summaryId)?.querySelector("button");
          const stops = pageStops();
          const next = button || stops[stops.indexOf(currentTarget) + (shiftKey ? -1 : 1)];
          if (next) {
            event.preventDefault();
            next.focus();
          }
        }
      }}
    >
      <span className="card-title">{task.title}</span>
      <span className="card-meta">
        <i className="card-dot" aria-hidden="true" />
        <code className="card-id" title={task.id}>
          {mark.id ?? task.id}
        </code>
        {sub && (
          <span className="card-chip card-sub" data-state={task.state} title={task.label}>
            {sub}
          </span>
        )}
        {task.pr && (
          <span className="card-pr" id={`card-${task.short}-pr`}>
            #{task.pr.number}
            {task.pr.state === "draft" && <span className="card-chip card-draft">Draft</span>}
          </span>
        )}
        {epic && (
          <span className="card-chip card-epic" title={epic}>
            {epic}
          </span>
        )}
        {task.agent && <span className="card-chip card-agent">{task.agent.harness}</span>}
        <span className="card-relation" id={`card-${task.short}-relation`}>
          {tag}
        </span>
      </span>
    </div>
  );
  return (
    <Popover.Root
      open={open}
      onOpenChange={(next, details) => {
        // A click on the card selects and opens the task; it is no popover press.
        if (details.reason === "trigger-press") {
          details.cancel();
          return;
        }
        setOpen(next);
      }}
    >
      <Popover.Trigger render={body} nativeButton={false} openOnHover delay={300} closeDelay={400} />
      {open && <Summary task={task} blockers={mark.blockers} close={() => setOpen(false)} />}
    </Popover.Root>
  );
});
