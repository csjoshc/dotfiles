// The open task's actions, in the order its view gives them: one button for each, the one that
// moves the task on filled. What a press changes is said in the button's own tooltip and nowhere
// else: the bar prints nothing but why no agent can start. Cancel and Stop, which undo the work, have
// a line of their own at the bar's right end. Allow and Deny answer a request, so the permission card
// draws them, with the same button.
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ENROL_SAID, startBody } from "../confirm.js";
import { drawerPart, drawerRoot } from "../ids.js";
import { STARTS, runAction, startable } from "../actions.js";
import { useFlash } from "./Copy.jsx";
import { useFocusKept } from "./focus.js";
import { ACTION_ICONS, ACTION_OTHER } from "./icons.js";
import { Tip, TipProvider } from "./Tool.jsx";
import { useStartPlan } from "./useStartPlan.js";
import "./ActionBar.css";

// The permission card's two.
export const ANSWERS = ["allow", "deny"];

// What is printed beside a button: the server's reason, and the bar's own unless the bar prints it.
const printReason = (action, off, offPrinted) => [action.disabled, offPrinted ? off : ""].filter(Boolean).join(" ");
// The description of a button: the printed reason's id, else the tip.
const describing = (printed, id, tip) =>
  printed ? { "aria-describedby": `${id}-reason` } : { "aria-description": tip };

// A reason in text beside its button, when there is one.
function PrintedReason({ id, text }) {
  if (!text) return null;
  return (
    <span className="action-reason" id={`${id}-reason`}>
      {text}
    </span>
  );
}
// How long the focus rests on a button before its tip opens: a tip that opened at once would cover
// the part under the bar at each Tab that passes through it.
const DWELL = 700;
// The verbs that undo the task's work: drawn on a line of their own, away from the rest.
const UNDOES = ["cancel", "stop"];

/**
 * One action's button with its tooltip. A button that is off keeps the focus and says why in the
 * tooltip and in its description; one whose press is out says so in words and takes no other.
 * The tip opens while the pointer is on its own button, or once the focus has rested there a
 * moment, and takes no press itself; Esc closes it and nothing else.
 * @param {object} props
 * @param {{short: string}} props.task
 * @param {{verb: string, label: string, primary: boolean, disabled: string, tip: string}} props.action
 * @param {string} [props.label] the words on the button, the action's own unless given
 * @param {string} [props.says] what the tip says a press changes, the action's own `tip` unless given
 * @param {boolean} [props.filled] whether the button is the filled one, the action's `primary` unless given
 * @param {string} [props.off] why the button takes no press, beyond the action's own `disabled`
 * @param {boolean} [props.offPrinted] whether `off` is printed beside the button, the default; the
 *   drawer's bar prints Start's why itself, whole, under the buttons
 * @param {boolean} props.busy the press is out and not yet answered
 * @param {() => void} props.press
 * @param {(element: Element) => () => void} props.watch the button's ref (useFocusKept)
 * @param {{current: Element | null}} props.group the element that holds the button and the other buttons beside it
 */
export function Action({ task, action, label = action.label, says = action.tip, filled = action.primary, off = "", offPrinted = true, busy, press, watch, group }) {
  const [open, setOpen] = useState(false);
  const own = useRef(null);
  const dwell = useRef(0);
  useEffect(() => () => clearTimeout(dwell.current), []);
  const id = drawerPart(drawerRoot(task.short), `action-${action.verb}`);
  const reason = action.disabled || off;
  // In text beside the button, so a sighted reader sees it too, not only in the tip.
  const printed = printReason(action, off, offPrinted);
  const tip = reason || says;
  // The tip is placed against the whole group, so it lies under the group, or over it, and never
  // over another button of it, also when the group takes another row; and it starts where its own
  // button does.
  const along = () => own.current.getBoundingClientRect().left - group.current.getBoundingClientRect().left;
  const change = (next, details) => {
    clearTimeout(dwell.current);
    if (next && details?.reason === "trigger-focus") dwell.current = setTimeout(() => setOpen(true), DWELL);
    else setOpen(next);
  };
  return (
    // Not a popup to point at: the tip closes when the pointer leaves its button, and a press on a
    // place it is drawn over goes to what is under it.
    <Tip
      tip={tip}
      open={open}
      onOpenChange={change}
      disableHoverablePopup
      triggerRef={own}
      render={<span className="action" />}
      anchor={group}
      side="bottom"
      align="start"
      alignOffset={along}
      popupClassName="action-tip"
      popupId={`${id}-tip`}
    >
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
        // A printed reason is read from where it is printed, once; otherwise the tip is the
        // description, what a press changes or why the bar holds it.
        {...describing(printed, id, tip)}
        onClick={() => {
          if (!reason && !busy) press();
        }}
        // Esc closes an open tip where it is: the drawer, which hears an Esc on the page, stays.
        onKeyDown={(event) => {
          if (event.key !== "Escape" || !open) return;
          event.stopPropagation();
          change(false);
        }}
      >
        <svg className="action-icon" viewBox="0 0 16 16" aria-hidden="true">
          <path d={ACTION_ICONS[action.verb] ?? ACTION_OTHER} />
        </svg>
        <span className="action-label">{label}</span>
        {busy && <span className="action-busy">running…</span>}
      </button>
      {/* Why the button is off, in text beside it: the tip alone is hover and focus only. */}
      <PrintedReason id={id} text={printed} />
    </Tip>
  );
}

/**
 * Keeps a wrapping line of buttons from leaving one alone on its last row: when it would, the line
 * is narrowed to end before the button ahead of that one, which then goes down beside it. Looked at
 * again at each draw and whenever the line's room changes. The answer is the line's ref.
 */
function useNoneAlone() {
  const line = useRef(null);
  const fit = useCallback(() => {
    const el = line.current;
    if (!el) return;
    el.style.maxWidth = "";
    const slots = [...el.children];
    if (slots.length < 3) return;
    const top = (slot) => slot.getBoundingClientRect().top;
    const last = top(slots.at(-1));
    if (Math.abs(top(slots.at(-2)) - last) < 1) return;
    el.style.maxWidth = `${slots.at(-3).getBoundingClientRect().right - el.getBoundingClientRect().left}px`;
  }, []);
  useLayoutEffect(fit);
  useEffect(() => {
    const room = line.current?.parentElement;
    if (!room) return undefined;
    const watching = new ResizeObserver(fit);
    watching.observe(room);
    return () => watching.disconnect();
  }, [fit]);
  return line;
}

// The last successful press's own sentence for `uid`, kept by the store marked done.
const confirmedOf = (state, uid) =>
  [...(state.refusals ?? [])].reverse().find((each) => each.uid === uid && each.done)?.said;
// What the status line says: Copied first, then a press still running, then that last success.
const statusOf = (copied, out, confirmed) => (copied ? "Copied" : out.join(" ") || confirmed || "");

// Why Start is off, in the bar's words: no agent can start here, or no passkey is registered yet.
function startWhy(plan, none) {
  if (none) return none;
  if (plan?.passkey && !plan.passkey.registered) return `Start needs your passkey, and ${ENROL_SAID}`;
  return "";
}

// No action area says why, in one line; one that only answers keeps quiet, since the permission card
// offers Reply.
function EmptyActions(task, answers) {
  if (answers) return null;
  return (
    <div className="action-bar" role="group" aria-label="Actions">
      <p className="action-why action-none">No action is available: {task.label || task.state}.</p>
    </div>
  );
}

export function ActionBar({ state, task }) {
  const root = useRef(null);
  const line = useNoneAlone();
  const watch = useFocusKept(root);
  const [picked, setPicked] = useState(""); // the harness chosen in the select
  const { on: copied, flash: flashCopied } = useFlash();
  const running = state.pending[task.uid] ?? [];
  const answers = task.actions.filter(({ verb }) => ANSWERS.includes(verb));
  const actions = task.actions.filter(({ verb }) => !ANSWERS.includes(verb));
  const starting = actions.find(({ verb }) => STARTS.includes(verb))?.verb ?? "";

  // The plan is read when the drawer shows a task that can start, and again when what a start
  // would be changes; a press made before it answered reads it itself.
  const plan = useStartPlan(task, Boolean(starting), starting);
  useEffect(() => {
    setPicked("");
  }, [task.uid, task.harness, starting]);

  if (!actions.length) return EmptyActions(task, answers.length);
  const able = plan ? startable(plan) : [];
  const harness = picked || able[0] || task.harness;
  const none = plan && !able.length
    ? `No agent is installed that can start here: ${plan.harnesses.map((row) => row.available).join("; ")}`
    : "";
  // What a press of Start posts for the agent picked: the verb, and the folder it trusts first. The
  // button says that verb's words, where the board gives them, and its tip names the folder.
  const posted = plan ? startBody(plan, harness) : null;
  // A Start needs the owner's passkey: while none is registered the bar says where one comes from and
  // keeps Start off, since the server refuses it too.
  const why = startWhy(plan, none);
  const press = (verb) => {
    const extra = STARTS.includes(verb) && plan ? { harness, plan } : undefined;
    runAction(task, verb, extra).then((answer) => {
      if (answer?.copied) flashCopied();
    });
  };
  // Read out by a screen reader: the words the buttons show, which a change of a button is not.
  const out = actions.filter(({ verb }) => running.includes(verb)).map(({ label }) => `${label}: running…`);
  const said = statusOf(copied, out, confirmedOf(state, task.uid));

  // One action with what belongs to it: Start's select.
  const slot = (action) => {
    const starts = action.verb === starting;
    const said = (starts && posted && plan.verbs?.[posted.verb]) || action;
    return (
      <span className="action-slot" key={action.verb}>
        <Action
          task={task}
          action={action}
          label={copied && action.verb === "terminal" ? "Copied" : said.label}
          says={starts && posted?.folder ? `${said.tip}\n${posted.folder}` : said.tip}
          off={starts ? why : ""}
          offPrinted={!starts}
          busy={running.includes(action.verb)}
          press={() => press(action.verb)}
          watch={watch}
          group={root}
        />
        {starts && (
          <select
            ref={watch}
            id={drawerPart(drawerRoot(task.short), "harness")}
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
  };
  const moves = actions.filter(({ verb }) => !UNDOES.includes(verb));
  const undoes = actions.filter(({ verb }) => UNDOES.includes(verb));

  return (
    <TipProvider>
      <div className="action-bar" ref={root} tabIndex={-1} role="group" aria-label="Actions">
        {moves.length > 0 && (
          <div className="action-line" ref={line}>
            {moves.map(slot)}
          </div>
        )}
        {/* Why Start is off, whole, where it is read: the tip alone would cut it to its width. */}
        {why && (
          <p className="action-why" id={drawerPart(drawerRoot(task.short), "start-why")}>
            {why}
          </p>
        )}
        {undoes.length > 0 && <div className="action-line action-undoes">{undoes.map(slot)}</div>}
        <span className="action-status" role="status">
          {said}
        </span>
      </div>
    </TipProvider>
  );
}
