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
import { activate, tabAfter } from "./focus.js";
import { Summary } from "./Summary.jsx";
import { cardId, cardPart } from "../ids.js";

const ALONE = { blockers: [] };

// Space opened the card on the way down: its release must not press it again.
const releaseSpace = (event) => {
  if (event.key === " ") event.preventDefault();
};

// The chip of a state its column holds beside others, keyed off state and substate (never label
// wording); "" for a state the column names by itself. Waiting uses the server's label directly.
function subState(task) {
  switch (task.state) {
    case "failed":
      return "Failed";
    case "stopped":
      if (task.substate === "behind") return "Behind main";
      return task.substate === "handed" ? "In a terminal" : "Stopped";
    case "waiting":
      return task.label;
    case "held":
      return "Claimed outside";
    default:
      return "";
  }
}

// The bulk check, when the board offers one: a press of it never opens the card.
function BulkCheck({ task, checked, onBulk }) {
  if (!onBulk) return null;
  return (
    <input
      type="checkbox"
      id={cardPart(task.short, "bulk")}
      className="card-bulk"
      checked={checked}
      aria-label={`Select ${task.id}`}
      onClick={(event) => event.stopPropagation()}
      // Its own keys stay its own: Tab moves on, Enter toggles it, and the card keeps neither.
      onKeyDown={(event) => event.stopPropagation()}
      onChange={() => onBulk(task.uid)}
    />
  );
}

// A handed card carries its attach command inline, so it can be copied again without another
// hand-off: pressing it copies that text alone and never opens the drawer or presses the server.
function HandedCommand({ task }) {
  const command = task.substate === "handed" ? task.handoff?.command : "";
  const [label, setLabel] = useState("");
  if (!command) return null;
  const copy = async (event) => {
    event.stopPropagation();
    try {
      await navigator.clipboard.writeText(command);
      setLabel("Copied");
    } catch {
      setLabel("Copy failed: select the command");
    }
    setTimeout(() => setLabel(""), 2000);
  };
  return (
    <button
      type="button"
      className="card-command"
      id={cardPart(task.short, "command")}
      title={command}
      aria-label={`Copy attach command: ${command}`}
      onClick={copy}
      // The card's own keys are the card's: a press here is the button's alone, and Tab leaves by
      // the page's own order instead of the card's Tab handling trapping it.
      onKeyDown={(event) => event.stopPropagation()}
      onKeyUp={(event) => event.stopPropagation()}
    >
      {label || command}
    </button>
  );
}

// Only the card's own focus opens its summary: a child's (the bulk box) would trap Tab in the popover.
const opensSummary = (event, setOpen) => {
  if (event.target === event.currentTarget) setOpen(true);
};

export const Card = memo(function Card({ task, dispatch, tag = "", picked = false, dimmed = false, epic = "", mark = ALONE, checked = false, onBulk = null }) {
  const [open, setOpen] = useState(false);
  const summaryId = `summary-${task.short}`;
  const sub = subState(task);
  const openTask = () => {
    dispatch(select(task.uid));
    dispatch(openDrawer(task.uid));
  };
  const classes = ["card", picked && "selected", dimmed && "dim"]
    .filter(Boolean)
    .join(" ");
  const keyed = (event) => {
    const { key, shiftKey, currentTarget } = event;
    if (activate(event, openTask)) return;
    if (key !== "Tab") return;
    // Tab lands on the summary's button when it holds one. Otherwise, and on Shift+Tab, the
    // focus moves on in the page's own order: the popover's focus guards around an open
    // summary would hand it back to a card whose summary holds no button.
    const button = !shiftKey && open && document.getElementById(summaryId)?.querySelector("button");
    const next = button || tabAfter(currentTarget, shiftKey);
    if (next) {
      event.preventDefault();
      next.focus();
    } else if (!shiftKey && open) {
      event.preventDefault();
      setOpen(false);
    }
  };
  const body = (
    <div
      id={cardId(task.short)}
      className={classes}
      data-state={task.state}
      tabIndex={0}
      aria-label={`${task.id} ${task.title} — ${task.label}`}
      // The selection shown to assistive technology as the graph's nodes show it.
      aria-pressed={picked}
      // The summary is the card's description while it is open, so a screen reader reaches it.
      aria-describedby={open ? summaryId : undefined}
      onClick={openTask}
      onMouseEnter={() => dispatch(hover(task.uid))}
      onMouseLeave={() => dispatch(hover(null))}
      // Focus opens the summary at once; blur closes it unless focus moved into it.
      onFocus={(event) => opensSummary(event, setOpen)}
      onBlur={(event) => {
        const popup = document.getElementById(summaryId);
        if (!popup?.contains(event.relatedTarget)) setOpen(false);
      }}
      onKeyDown={keyed}
      onKeyUp={releaseSpace}
    >
      <BulkCheck task={task} checked={checked} onBulk={onBulk} />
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
          <span className="card-pr" id={cardPart(task.short, "pr")}>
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
        <span className="card-relation" id={cardPart(task.short, "relation")}>
          {tag}
        </span>
      </span>
      <HandedCommand task={task} />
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
