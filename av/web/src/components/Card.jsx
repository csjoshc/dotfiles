// One task on the Board view. A stub: the title, and the button of the task's primary action. One
// click on the card selects it and opens its drawer.
import { runAction } from "../actions.js";
import { openDrawer, select } from "../state/store.js";

export function Card({ task, dispatch }) {
  const open = () => {
    dispatch(select(task.uid));
    dispatch(openDrawer(task.uid));
  };
  // `answer` is the one primary that is no action of the view: it opens the permission request.
  const label = task.actions.find((action) => action.verb === task.primary)?.label ?? "Answer";
  return (
    <div id={`card-${task.short}`} tabIndex={0} onClick={open}>
      {task.title}{" "}
      {task.primary && (
        <button
          type="button"
          id={`card-${task.short}-action-${task.primary}`}
          onClick={(event) => {
            // A press on the button runs its action alone: it is no click on the card.
            event.stopPropagation();
            runAction(task, task.primary);
          }}
        >
          {label}
        </button>
      )}
    </div>
  );
}
