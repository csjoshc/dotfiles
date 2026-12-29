// What a press on a task's action does. The drawer's bar, the permission card and a card's button all
// call `runAction`, so a verb does the same wherever it is pressed: one press is one post, the store
// holds it as pending until the server answers, and a refusal is kept in the server's words.
import { startBody, startPlanOf } from "./confirm.js";
import * as api from "./api.js";
import { openDialog, openDrawer, pending, settled } from "./state/store.js";

// The store's dispatch. App hands it over when it mounts, before any button can be pressed.
let dispatch = () => {};
export const bindActions = (to) => {
  dispatch = to;
};

// The verbs that run nothing by themselves: three open the dialog that confirms them, and two open
// the drawer at the part where the owner answers.
const DIALOGS = ["cancel", "merge", "stop"];
const PARTS = { reply: "reply", answer: "permission" };
/** The verbs a Start press may post; the harness chosen in the start plan decides which. */
export const STARTS = ["start", "trust_start"];

// The presses sent and not yet answered, as `<slot> <verb>`. A second press of one is dropped here,
// whichever button made it: the store's pending shows it, but a button can be pressed twice
// before the store has drawn.
const out = new Set();

/** Read a repo's create plan (available harnesses, default and field caps). */
export const createPlan = (repo, options) => api.post("/create-plan", { repo }, options);

/** Create a new task on the board: the New task dialog posts it. */
export const createTask = (body, options) => api.post("/create", body, options);

/** Send a reply to a task's agent. */
export const sendReply = (task, text, options) => api.post("/reply", { task, text }, options);

/** Post one act verb for a task without a button's own plan or dialog (a bulk Cancel or Stop confirms inline). */
export const actNow = (task, verb, options) => api.post("/act", { task, verb }, options);

/**
 * What the server reads before a Start of `task`: `{plan}`, each harness with why it cannot start
 * here, the one chosen first and the folders to trust, or `{said}` when the server refuses.
 */
export async function startPlan(task, options) {
  const answer = await api.post("/start-plan", { task }, options);
  const plan = startPlanOf(task.id, answer);
  return plan ? { plan } : { said: answer?.said || "The server gave no plan for a start" };
}

/** The harnesses of a start plan that can start here, the one the plan chose first when it can. */
export const startable = (plan) => {
  const names = plan.harnesses.filter((row) => !row.available).map((row) => row.name);
  return names.includes(plan.chosen) ? [plan.chosen, ...names.filter((name) => name !== plan.chosen)] : names;
};

// Start and Trust and start are one press: the harness picked decides which is posted, with the
// folder the plan names for it. The server reads the trust again and refuses a folder that moved.
async function start(task, { harness, plan }) {
  const read = plan ? { plan } : await startPlan(task);
  if (!read.plan) return { done: false, said: read.said };
  // A press with no harness picked takes the one the bar's select would show first.
  const picked = harness ?? startable(read.plan)[0] ?? read.plan.chosen;
  return api.post("/act", { task, ...startBody(read.plan, picked) });
}

// Open answers the av-attach link alone, and only once the server's hand-off has landed: launch it
// then, never on a refusal, so no terminal opens on a session the server still holds.
async function openLink(task) {
  const answer = await api.post("/act", { task, verb: "open" });
  if (!answer.done) return answer;
  // The hand-off has landed by now, so a blocked launch leaves the task handed with no terminal:
  // say so, and name the fallback. No noopener feature: the spec makes that return null even on
  // success, so the handle is cut afterwards instead.
  const launched = window.open(answer.said, "_blank");
  if (launched) launched.opener = null;
  if (!launched) {
    return {
      done: false,
      said: "The browser blocked the terminal window. Use Copy attach command instead: it answers the same link.",
    };
  }
  return answer;
}

// The command is prepared first, copied, and only then confirmed: the server records the hand-off
// and lets its agent go on the confirm, so a clipboard refusal leaves the agent held and the task
// unhanded, and no command is shown that a paste could use while it still is.
async function copy(task) {
  const prepared = await api.post("/hand-off-prepare", { task });
  if (!prepared.done) return prepared;
  if (typeof prepared.said !== "string" || !prepared.said || !prepared.token) {
    return { done: false, said: "The server gave no command to copy. Press Copy attach command again." };
  }
  try {
    await navigator.clipboard.writeText(prepared.said);
  } catch {
    return {
      done: false,
      said: "The browser refused the clipboard. Nothing was copied and the agent is still attached: press Copy attach command again.",
    };
  }
  const confirmed = await api.post("/hand-off-confirm", { task, token: prepared.token });
  if (confirmed.done) return { done: true, copied: true };
  // The clipboard holds a command the server never confirmed: say so plainly, so it is not pasted
  // onto a session the agent still holds.
  return {
    done: false,
    said: `The command reached your clipboard but was not confirmed, so do not paste it: ${confirmed.said} Press Copy attach command again.`,
  };
}

async function changes(task) {
  const answer = await api.post("/diff", { task });
  if (!answer.done || !answer.url) return answer;
  // A blocked launch is no success: the refusal carries the page's own address as the fallback.
  // No noopener, as at Open above: the check needs the launched window's handle.
  const launched = window.open(answer.url, "_blank");
  if (!launched) {
    return {
      done: false,
      said: `The browser blocked the diff window. Open the diff here instead: ${answer.url}`,
    };
  }
  return answer;
}

// What a press posts, by verb: the ones this client has a case for, and every other verb a step of
// the server's, a verb this client has no case for included.
async function answerFor(task, verb, extra) {
  if (STARTS.includes(verb)) return start(task, extra);
  if (verb === "open") return openLink(task);
  if (verb === "terminal") return copy(task);
  if (verb === "diff") return changes(task);
  return api.post("/act", { task, verb, ...(extra.request ? { request: extra.request } : {}) });
}

/**
 * Run `verb` on the task `task` is the view of. Answers what the server said, `{done, said}` (with
 * `copied` for a command that reached the clipboard), or nothing for a verb that only opens a
 * dialog or a part of the drawer, and for a press dropped because the same one is still out.
 * @param {{uid: string, repo: string, id: string}} task
 * @param {string} verb one of the view's `actions`, or its `primary`
 * @param {{harness?: string, plan?: object, request?: string, inline?: boolean, key?: string}} [extra] what a
 *   verb's post needs beyond the task: a Start's harness and the plan it was picked from, a request's
 *   id, `inline` when the pressing view tells the refusal itself, and `key` when a row has its own
 *   identity beyond `task.uid` (such as an attention finding)
 */
export async function runAction(task, verb, extra = {}) {
  if (DIALOGS.includes(verb)) return void dispatch(openDialog(verb, task.uid));
  if (Object.hasOwn(PARTS, verb)) return void dispatch(openDrawer(task.uid, PARTS[verb]));
  const slot = extra.key ?? task.uid;
  const key = `${slot} ${verb}`;
  if (out.has(key)) return undefined;
  out.add(key);
  dispatch(pending(slot, verb));
  // A post that throws must not keep the slot pressed: the button would never answer again.
  try {
    const answer = await answerFor(task, verb, extra);
    const done = answer?.done === true;
    // A success hands its sentence to the store, so the pressed view confirms inline beside its
    // button. Open's sentence is the link it launched, which needs no saying.
    const said = done ? (verb === "open" ? "" : answer?.said || "") : answer?.said || "The server did not say why";
    dispatch(settled(slot, verb, said, done, extra.inline === true));
    return answer;
  } finally {
    out.delete(key);
  }
}
