// What a press on a task's action does. The drawer's bar and a card's button both call `runAction`,
// so a verb does the same wherever it is pressed.
import { openDialog, openDrawer } from "./state/store.js";

// The store's dispatch. App hands it over when it mounts, before any button can be pressed.
let dispatch = () => {};
export const bindActions = (to) => {
  dispatch = to;
};

// The verbs that run nothing by themselves: two open the dialog that confirms them, and two open
// the drawer at the part where the owner answers.
const DIALOGS = ["cancel", "merge"];
const PARTS = { reply: "reply", answer: "permission" };

/**
 * Run `verb` on the task `task` is the view of. Any verb but the four above does nothing yet.
 * @param {{uid: string}} task
 * @param {string} verb one of the view's `actions`, or its `primary`
 * @param {object} [extra] what a verb's post needs beyond the task: a harness, a request's id
 */
export function runAction(task, verb, extra) {
  if (DIALOGS.includes(verb)) dispatch(openDialog(verb, task.uid));
  else if (Object.hasOwn(PARTS, verb)) dispatch(openDrawer(task.uid, PARTS[verb]));
}
