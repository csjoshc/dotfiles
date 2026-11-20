// The open task's actions. A stub: one plain button for each action its view offers.
import { runAction } from "../actions.js";

export function ActionBar({ task }) {
  return task.actions.map(({ verb, label }) => (
    <button key={verb} type="button" id={`drawer-${task.short}-action-${verb}`} onClick={() => runAction(task, verb)}>
      {label}
    </button>
  ));
}
