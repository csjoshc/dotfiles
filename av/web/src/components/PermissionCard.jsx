// What the task's agent asks leave for: what it wants, who asks and when, the request exactly as
// the server drew it, and the answers the agent offers. Allow once and Deny are drawn here and
// nowhere else, and take no press in the card's first moment: a click on its way to something
// else must not answer a request nobody read.
import { useLayoutEffect, useRef } from "react";
import { runAction } from "../actions.js";
import { ANSWERS, Action, useFocusKept } from "./ActionBar.jsx";

// Milliseconds a request is shown before its answers take a press.
const GUARD = 600;
const stamp = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

export function PermissionCard({ state, task }) {
  const { request } = task;
  const root = useRef(null);
  const shown = useRef(0);
  const watch = useFocusKept(root);
  const id = `drawer-${task.short}-permission`;
  const running = state.pending[task.uid] ?? [];

  // A new request starts the wait again: the card then shows another command.
  useLayoutEffect(() => {
    shown.current = performance.now();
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

  // The request carries no time. The agent's log does: its latest entry about a permission is this
  // request's, in the drawer's own detail or among the entries heard since.
  const heard = [...(state.detail?.activity ?? []), ...(state.activity[task.uid] ?? [])];
  const asked = new Date(heard.findLast((entry) => entry.kind === "permission")?.at ?? "");
  const when = Number.isNaN(asked.getTime()) ? null : asked;

  const answer = (verb) => {
    if (performance.now() - shown.current < GUARD) return;
    // The id the card showed, as text: the server answers that request and no newer one.
    runAction(task, verb, { request: String(request.id) });
  };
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
        {request.shown}
      </pre>
      {request.note && <p className="permission-note">{request.note}</p>}
      <div className="permission-answers">
        {task.actions
          .filter(({ verb }) => ANSWERS.includes(verb))
          .map((action) => (
            <Action
              key={action.verb}
              task={task}
              action={action}
              label={action.verb === "allow" ? "Allow once" : action.label}
              filled={action.verb === "allow"}
              busy={running.includes(action.verb)}
              press={() => answer(action.verb)}
              watch={watch}
            />
          ))}
      </div>
    </div>
  );
}
