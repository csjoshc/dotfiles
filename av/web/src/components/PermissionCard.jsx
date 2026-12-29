// What the task's agent asks leave for: what it wants, who asks and when, the request as a block of
// code, and the answers the agent offers. Allow once and Deny are drawn here and nowhere else, and
// take no press in the card's first moment: a click on its way to something else must not answer a
// request nobody read. While they take none they say so, and a request that took the place of the
// one shown is said in words.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { runAction } from "../actions.js";
import { drawerPart, drawerRoot } from "../ids.js";
import { ANSWERS, Action } from "./ActionBar.jsx";
import { useFocusKept } from "./focus.js";
import { GUARD } from "./guard.js";

// What the two answers say of themselves until then.
const HELD = "Ready in a moment: read the request, then answer.";
// Characters of a request the card draws before it marks the rest as not shown. The cut is at a blank
// line, so a block (the command, or a diff) is never left half drawn.
export const SHOWN_CAP = 4000;
// The line a cut request ends with, inside the block: the card's own words, as the server's are not.
const notShown = (left) => `[${left} characters not shown]`;
const stamp = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
/**
 * The request without the fence the server draws it in: a line of backticks above and below, longer
 * than any run of them inside. The card draws a block of code, which needs none. Text in any other
 * shape is shown as it came.
 */
function unfenced(shown) {
  const lines = shown.split("\n");
  const fence = lines[0];
  const fenced = lines.length > 1 && fence.length >= 3 && fence === lines.at(-1) && !fence.replaceAll("`", "");
  return fenced ? lines.slice(1, -1).join("\n") : shown;
}

/**
 * The request as the card draws it: cut at a blank line at or before `SHOWN_CAP`, ending with how much
 * of it is not shown. A request whose first block runs past the cap is drawn whole, since a command
 * nobody can read in full is one nobody can answer.
 */
function within(shown) {
  if (shown.length <= SHOWN_CAP) return shown;
  const cut = shown.lastIndexOf("\n\n", SHOWN_CAP);
  return cut > 0 ? `${shown.slice(0, cut)}\n\n${notShown(shown.length - cut)}` : shown;
}

export function PermissionCard({ state, task }) {
  const { request } = task;
  const root = useRef(null);
  const answers = useRef(null);
  const first = useRef(request.id); // the request the card was first drawn for
  const [read, setRead] = useState(null); // the request that has been shown long enough to answer
  const watch = useFocusKept(root);
  const id = drawerPart(drawerRoot(task.short), "permission");
  const running = state.pending[task.uid] ?? [];
  const held = read !== request.id;

  // A new request starts the wait again: the card then shows another command.
  useEffect(() => {
    const wait = setTimeout(() => setRead(request.id), GUARD);
    return () => clearTimeout(wait);
  }, [request.id]);

  // An answered request takes the card away, with the button that held the focus: the drawer's
  // action bar takes it, or the drawer, so it is never dropped to the page.
  useLayoutEffect(() => {
    const card = root.current;
    const drawer = card.closest(".drawer");
    return () => {
      if (card.contains(document.activeElement)) (drawer?.querySelector(".action-bar") ?? drawer)?.focus();
    };
  }, []);

  const drawn = within(unfenced(request.shown));
  const asked = new Date(request.asked_at ?? "");
  const when = Number.isNaN(asked.getTime()) ? null : asked;

  return (
    <div className="permission" ref={root} tabIndex={-1} role="group" aria-labelledby={`${id}-wants`}>
      <p className="permission-wants" id={`${id}-wants`}>
        {request.wants}
      </p>
      {(task.agent || when) && (
        <p className="permission-who">
          {task.agent?.label}
          {task.agent && when && " · "}
          {when && (
            <>
              asked <time dateTime={when.toISOString()}>{stamp.format(when)}</time>
            </>
          )}
        </p>
      )}
      <pre className="permission-shown" id={`${id}-shown`} tabIndex={0} aria-label="What the agent asks to do">
        <code>{drawn}</code>
      </pre>
      {request.note && <p className="permission-note">{request.note}</p>}
      {/* Said anew for each request that takes the card: the answers under it are another request's now. */}
      {first.current !== request.id && (
        <p key={request.id} className="permission-changed" id={`${id}-changed`} role="alert">
          The request changed. Read it before you answer.
        </p>
      )}
      <div className="permission-answers" ref={answers}>
        {task.actions
          .filter(({ verb }) => ANSWERS.includes(verb))
          .map((action) => (
            <Action
              key={action.verb}
              task={task}
              action={action}
              label={action.verb === "allow" ? "Allow once" : action.label}
              filled={action.verb === "allow"}
              off={held ? HELD : ""}
              busy={running.includes(action.verb)}
              // The id the card showed, as text: the server answers that request and no newer one.
              press={() => runAction(task, action.verb, { request: String(request.id) })}
              watch={watch}
              group={answers}
            />
          ))}
      </div>
    </div>
  );
}

// A request the board could not draw was denied at once, with nothing to answer: say what asked and
// why it could not be shown, beside any request still open. The activity keeps the same words.
export function DeniedNotice({ task }) {
  const { denied } = task;
  if (!denied) return null;
  const id = drawerPart(drawerRoot(task.short), "denied");
  const asked = new Date(denied.at ?? "");
  const when = Number.isNaN(asked.getTime()) ? null : asked;
  return (
    <div className="permission permission-denied" role="group" aria-labelledby={`${id}-wants`}>
      <p className="permission-wants" id={`${id}-wants`}>
        The agent asked{denied.title ? `: ${denied.title}` : " for permission"}.
      </p>
      <p className="permission-note">Denied unshown: {denied.reason}</p>
      {when && (
        <p className="permission-who">
          asked <time dateTime={when.toISOString()}>{stamp.format(when)}</time>
        </p>
      )}
    </div>
  );
}
