// The open task's actions, in the order its view gives them: one button for each, the one that
// moves the task on filled. What a press changes is said in the button's tooltip, which the (i)
// beside it marks, and nowhere else: nothing is printed in the bar. Allow and Deny answer a
// request, so the permission card draws them, with the same button.
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Tooltip } from "@base-ui/react/tooltip";
import { startBody } from "../../../client/capture.js";
import { runAction, startPlan, startable } from "../actions.js";
import "./ActionBar.css";

// Each verb's line drawing on a 16 by 16 grid, as the header's tools are drawn.
const DRAWINGS = {
  allow: "M3.5 8.5l3 3 6-7",
  cancel: "M8 2.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11zM6 6l4 4M10 6l-4 4",
  deny: "M4.5 4.5l7 7M11.5 4.5l-7 7",
  diff: "M8 3v5M5.5 5.5h5M5.5 12h5",
  merge: "M5 5.5v5M5 5.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3zM5 13.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3zM11 9a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3zM5 5.5c0 2 1.5 2 4.5 2",
  release: "M4 7.5h8v6H4zM6 7.5V5a2 2 0 0 1 3.9-.7",
  reopen: "M5.5 4.5l-3 3 3 3M2.5 7.5h7a3 3 0 0 1 0 6h-2",
  reply: "M6.5 4.5l-3.5 3 3.5 3M3 7.5h6a4 4 0 0 1 4 4v1",
  resume: "M5.5 3.5v9l7-4.5z",
  start: "M5.5 3.5v9l7-4.5z",
  stop: "M4.5 4.5h7v7h-7z",
  // Copy attach command: a clipboard.
  terminal: "M6 3.5H4v10h8v-10h-2M6 2.5h4v2H6z",
  trust_start: "M5.5 3.5v9l7-4.5z",
  try_again: "M12.5 8a4.5 4.5 0 1 1-1.3-3.2M12.5 3v2.5H10",
};
// A verb with no drawing of its own: one a later plan adds.
const OTHER = "M3.5 8h9M9 4.5L12.5 8 9 11.5";
export const CROSS = DRAWINGS.deny;

const STARTS = ["start", "trust_start"];
// The permission card's two.
export const ANSWERS = ["allow", "deny"];
// How long "Copied" stays in the place of the label.
const COPIED = 1600;

/**
 * One action's button with its tooltip. A button that is off keeps the focus and says why in the
 * tooltip and in its description; one whose press is out says so in words and takes no other.
 * The tip is shown while the pointer or the focus is on its own button and takes no press itself.
 * @param {object} props
 * @param {{short: string}} props.task
 * @param {{verb: string, label: string, primary: boolean, disabled: string, tip: string}} props.action
 * @param {string} [props.label] the words on the button, the action's own unless given
 * @param {string} [props.says] what the tip says a press changes, the action's own `tip` unless given
 * @param {boolean} [props.filled] whether the button is the filled one, the action's `primary` unless given
 * @param {string} [props.off] why the button takes no press, beyond the action's own `disabled`
 * @param {boolean} props.busy the press is out and not yet answered
 * @param {() => void} props.press
 * @param {(element: Element) => () => void} props.watch the button's ref (useFocusKept)
 * @param {{current: Element | null}} props.group the element that holds the button and the other buttons beside it
 */
export function Action({ task, action, label = action.label, says = action.tip, filled = action.primary, off = "", busy, press, watch, group }) {
  const [open, setOpen] = useState(false);
  const own = useRef(null);
  const id = `drawer-${task.short}-action-${action.verb}`;
  const reason = action.disabled || off;
  const tip = reason || says;
  // The tip is placed against the whole group, so it lies under the group, or over it, and never
  // over another button of it, also when the group takes another row; and it starts where its own
  // button does.
  const along = () => own.current.getBoundingClientRect().left - group.current.getBoundingClientRect().left;
  return (
    // Not a popup to point at: the tip closes when the pointer leaves its button, and a press on a
    // place it is drawn over goes to what is under it.
    <Tooltip.Root open={open} onOpenChange={setOpen} disableHoverablePopup>
      {/* The button and its (i) are one place to point at: the tip opens over either. */}
      <Tooltip.Trigger ref={own} render={<span className="action" />}>
        <button
          ref={watch}
          type="button"
          id={id}
          className="av-button action-button"
          data-variant={filled ? "primary" : undefined}
          aria-busy={busy || undefined}
          // Not the disabled attribute: a disabled button takes no focus, and its reason is where
          // the keyboard and a screen reader find it.
          aria-disabled={reason ? true : undefined}
          aria-description={tip}
          onClick={() => {
            if (!reason && !busy) press();
          }}
        >
          <svg className="action-icon" viewBox="0 0 16 16" aria-hidden="true">
            <path d={DRAWINGS[action.verb] ?? OTHER} />
          </svg>
          <span className="action-label">{label}</span>
          {busy && <span className="action-busy">running…</span>}
        </button>
        <span
          className="action-info"
          id={`${id}-info`}
          aria-hidden="true"
          // A press on the (i) shows the tip and is no press of the button: the trigger around
          // both would close the tip on it.
          onPointerDown={(event) => event.stopPropagation()}
          onClick={(event) => {
            event.stopPropagation();
            setOpen(true);
          }}
        >
          i
        </span>
      </Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Positioner anchor={group} side="bottom" align="start" alignOffset={along} sideOffset={6} collisionPadding={8}>
          <Tooltip.Popup className="action-tip" id={`${id}-tip`}>
            {tip}
          </Tooltip.Popup>
        </Tooltip.Positioner>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}

/**
 * Keeps the focus off the page when a focused control leaves it: the answer is the ref of each
 * control, and the element `root` refers to takes the focus after the draw that removed one.
 * Never the next button: a second Enter would press an action the owner did not read.
 */
export function useFocusKept(root) {
  const lost = useRef(false);
  useLayoutEffect(() => {
    if (!lost.current) return;
    lost.current = false;
    if (document.activeElement === document.body) root.current?.focus();
  });
  // React detaches a ref before it takes the element off the page, while it still holds the focus.
  return useCallback(
    (element) => () => {
      if (document.activeElement === element) lost.current = true;
    },
    [],
  );
}

// The board's own words for `verb`: this task's action, else the same action of another task. The
// start plan names the verb a press will post, and no words for it.
function wordsOf(state, task, verb) {
  for (const each of [task, ...state.tasks]) {
    const found = each.actions.find((action) => action.verb === verb);
    if (found) return found;
  }
  return undefined;
}

export function ActionBar({ state, task }) {
  const root = useRef(null);
  const watch = useFocusKept(root);
  const [plan, setPlan] = useState(null); // what the server read for a Start of this task
  const [picked, setPicked] = useState(""); // the harness chosen in the select
  const [copied, setCopied] = useState(false);
  const running = state.pending[task.uid] ?? [];
  const actions = task.actions.filter(({ verb }) => !ANSWERS.includes(verb));
  const starting = actions.find(({ verb }) => STARTS.includes(verb))?.verb ?? "";

  // The plan is read when the drawer shows a task that can start, and again when what a start
  // would be changes; a press made before it answered reads it itself.
  useEffect(() => {
    setPlan(null);
    setPicked("");
    if (!starting) return undefined;
    let current = true;
    startPlan(task).then((read) => {
      if (current && read.plan) setPlan(read.plan);
    });
    return () => {
      current = false;
    };
  }, [task.uid, task.harness, starting]);

  if (!actions.length) return null;
  const able = plan ? startable(plan) : [];
  const harness = picked || able[0] || task.harness;
  const none = plan && !able.length
    ? `No agent is installed that can start here: ${plan.harnesses.map((row) => row.available).join("; ")}`
    : "";
  // What a press of Start posts for the agent picked: the verb, and the folder it trusts first. The
  // button says that verb's words, where the board gives them, and its tip names the folder.
  const posted = plan ? startBody(plan, harness) : null;
  const press = (verb) => {
    const extra = STARTS.includes(verb) && plan ? { harness, plan } : undefined;
    runAction(task, verb, extra).then((answer) => {
      if (!answer?.copied) return;
      setCopied(true);
      setTimeout(() => setCopied(false), COPIED);
    });
  };
  // Read out by a screen reader: the words the buttons show, which a change of a button is not.
  const out = actions.filter(({ verb }) => running.includes(verb)).map(({ label }) => `${label}: running…`);
  const said = copied ? "Copied" : out.join(" ");

  return (
    <Tooltip.Provider>
      <div className="action-bar" ref={root} tabIndex={-1} role="group" aria-label="Actions">
        {actions.map((action) => {
          const starts = action.verb === starting;
          const said = (starts && posted && wordsOf(state, task, posted.verb)) || action;
          return (
            <span className="action-slot" key={action.verb}>
              <Action
                task={task}
                action={action}
                label={copied && action.verb === "terminal" ? "Copied" : said.label}
                says={starts && posted?.folder ? `${said.tip}\n${posted.folder}` : said.tip}
                off={starts ? none : ""}
                busy={running.includes(action.verb)}
                press={() => press(action.verb)}
                watch={watch}
                group={root}
              />
              {starts && (
                <select
                  ref={watch}
                  id={`drawer-${task.short}-harness`}
                  className="av-field action-harness"
                  aria-label="Agent to start"
                  value={harness}
                  onChange={(event) => setPicked(event.target.value)}
                >
                  {plan ? (
                    plan.harnesses.map((row) => (
                      <option key={row.name} value={row.name} disabled={Boolean(row.available)}>
                        {row.available ? `${row.name}: ${row.available}` : row.name}
                      </option>
                    ))
                  ) : (
                    <option value={task.harness}>{task.harness}</option>
                  )}
                </select>
              )}
            </span>
          );
        })}
        <span className="action-status" role="status">
          {said}
        </span>
      </div>
    </Tooltip.Provider>
  );
}
