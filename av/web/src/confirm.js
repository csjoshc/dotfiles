// The board's Start, Cancel and Merge contract: how the client reads what the server answers before
// each, and what it posts for each. A pure module: it imports nothing and reads no page.

const isText = (value) => typeof value === "string";
// Whether a Start plan says a passkey is registered: only an explicit false blocks it.
const passkeyRegistered = (answer) => answer?.passkey?.registered !== false;

// What a Start or a Merge says when a press needs a passkey and none is registered: where one comes
// from, both in a terminal and from the board's own merge dialog.
export const ENROL_SAID = "none is registered yet: run `av passkey register` in a terminal, or register one from a merge dialog";

// What a Start is picked from: the task's bead, and what the server read for it (act.start_plan): each
// harness with why it cannot start here ("" when it can), the one chosen first, and the folder each
// asks to trust first. null for an answer of another shape. All of it is text to show.
export function startPlanOf(bead, answer) {
  if (!answer || typeof answer !== "object" || !Array.isArray(answer.harnesses) || !isText(answer.chosen)) return null;
  const harnesses = answer.harnesses.map((row) => (row && isText(row.name) && isText(row.available)
    ? { name: row.name, available: row.available } : null));
  const trust = answer.trust && typeof answer.trust === "object" ? answer.trust : null;
  if (!harnesses.length || harnesses.includes(null) || !trust || !Object.values(trust).every(isText)) return null;
  // The board's words for each verb a press may post: the button names the verb it posts even when
  // no action the task offers spells it.
  const verbs = answer.verbs && typeof answer.verbs === "object" ? answer.verbs : null;
  if (!verbs || !["start", "trust_start"].every((verb) => isText(verbs[verb]?.label) && isText(verbs[verb]?.tip))) return null;
  return { bead, harnesses, chosen: answer.chosen, trust: { ...trust },
    verbs: { start: { ...verbs.start }, trust_start: { ...verbs.trust_start } },
    passkey: { registered: passkeyRegistered(answer) } };
}

// What a Start posts for the harness picked: Trust and start, with the folder the plan named, when
// that harness asks to trust one first, else Start. The server reads the trust again, and refuses
// when the folder it names is not the one shown.
export function startBody(starting, harness) {
  const folder = Object.hasOwn(starting.trust, harness) ? starting.trust[harness] : null;
  return folder === null
    ? { verb: "start", bead: starting.bead, harness }
    : { verb: "trust_start", bead: starting.bead, harness, folder };
}

// What the Cancel dialog is open for: the task's bead, and what the server read a Cancel of it would
// do (act.cancel_plan), a plan epic's live tickets with it. null for an answer of another shape.
export function cancelPlanOf(bead, answer) {
  if (!answer || typeof answer !== "object" || typeof answer.agent !== "boolean") return null;
  const pull = answer.pull;
  const pullOk = pull === null || (pull && Number.isInteger(pull.number) && pull.number > 0 && isText(pull.url));
  if (!pullOk || !isText(answer.worktree) || !isText(answer.branch) || !Array.isArray(answer.kept) || !answer.kept.every(isText)) return null;
  const extras = cancelExtras(answer);
  if (!extras) return null;
  return { bead, agent: answer.agent, pull: pull && { number: pull.number, url: pull.url }, worktree: answer.worktree,
    kept: [...answer.kept], branch: answer.branch, ...extras };
}

// A Cancel plan's extras beyond its shape: whether origin holds the branch (only then may the panel
// promise the branch stays on GitHub too), and a plan epic's live tickets, which its Cancel closes
// first; another task names none. Null for an answer of another shape.
function cancelExtras(answer) {
  if (answer.origin !== undefined && typeof answer.origin !== "boolean") return null;
  const children = answer.children;
  if (children !== undefined && !(Array.isArray(children) && children.every((c) => c && isText(c.id) && isText(c.title)))) return null;
  return { ...(answer.origin && { origin: true }),
    ...(children && { children: children.map(({ id, title }) => ({ id, title })) }) };
}

// What the Cancel dialog says a Cancel will do, one sentence a line, from what the server read.
export function cancelSays(plan) {
  const kept = plan.kept.length ? `is kept: it holds files that are not committed: ${plan.kept.join(", ")}.` : "is removed.";
  return [
    plan.agent ? "Its agent is stopped." : "No agent runs it.",
    plan.pull ? `Pull request #${plan.pull.number} is closed.` : "It has no open pull request.",
    plan.worktree ? `Its worktree at ${plan.worktree} ${kept}` : "It has no worktree.",
    // The GitHub promise only where origin holds the branch; a branch never pushed is not there to stay.
    ...(plan.branch ? [`Its branch ${plan.branch} stays${plan.origin ? ", here and on GitHub" : " here"}.`] : []),
    ...(plan.children?.length ? [`Its live plan tickets are cancelled: ${plan.children.map((c) => `${c.id} (${c.title})`).join(", ")}.`] : []),
  ];
}

// What the Cancel dialog's Confirm posts: the verb and the bead. The server reads everything again.
export const cancelBody = (cancelling) => ({ verb: "cancel", bead: cancelling.bead });

// What the Merge dialog is open for: the task's bead, and the pull request the server answered for
// it, as {repo, base, number, title, state}, with the mergeability verdict, head commit and checks
// when the server answered them. null for an answer of another shape. The pull is what the server
// read from gh, and it is text to show.
// `passkey` is the passkey step of its Confirm, when the server answered one (passkeyOf).
const PULL_TEXT = ["repo", "base", "title", "state"];
// A check's state as the server names it: one of these, or it is left out.
const CHECK_STATES = ["pass", "fail", "pending"];
const checkOf = (check) => (check && isText(check.name) && CHECK_STATES.includes(check.state)
  ? { name: check.name, state: check.state } : null);
const checksOf = (checks) => {
  if (!Array.isArray(checks)) return {};
  const kept = checks.map(checkOf).filter(Boolean);
  return kept.length ? { checks: kept } : {};
};
// The preflight fields are the server's own text; one it did not answer is shown as unknown.
const preflightOf = (answer) => ({
  ...(isText(answer.mergeable) ? { mergeable: answer.mergeable } : {}),
  ...(isText(answer.head) ? { head: answer.head } : {}),
  ...(isText(answer.blocked) ? { blocked: answer.blocked } : {}),
  ...checksOf(answer.checks),
});
export function mergeOf(bead, answer) {
  if (!answer || typeof answer !== "object") return null;
  if (!Number.isInteger(answer.number) || answer.number < 1) return null;
  if (!PULL_TEXT.every((name) => typeof answer[name] === "string")) return null;
  const { repo, base, number, title, state } = answer;
  const passkey = passkeyOf(answer.passkey);
  return { bead, pull: { repo, base, number, title, state, ...preflightOf(answer) }, ...(passkey ? { passkey } : {}) };
}

// The passkey step the server answered with a pull (_pull in routes/board_posts.py): why Merge cannot run
// here ("" when it can), whether a passkey is registered, the challenge a Confirm's window answers, and
// while none is registered the challenge of the window that registers one. Each challenge is base64url
// and goes into the window's address. null for anything else.
const TICKET = /^[A-Za-z0-9_-]{43}$/;
export function passkeyOf(step) {
  if (!step || typeof step !== "object" || typeof step.ready !== "string" || typeof step.registered !== "boolean") return null;
  if (!TICKET.test(step.ticket) || !(step.registered ? step.register === "" : TICKET.test(step.register))) return null;
  return { ready: step.ready, registered: step.registered, ticket: step.ticket, register: step.register };
}

// Where the passkey window for a challenge is: the shell port under localhost, the origin the RP ID
// allows (passkey.py). The shell's own port, so no address a page wrote is opened.
export const passkeyWindow = (shellPort, ticket) => `http://localhost:${shellPort}/passkey/${ticket}`;

// What Confirm posts: the bead, the number of the pull request the dialog showed, and the passkey
// challenge its window answers. The server merges that number only while the bead still tracks it,
// reads everything else again, and waits for the window's answer.
export const confirmBody = (merging) => ({
  bead: merging.bead, number: merging.pull.number, ...(merging.passkey ? { ticket: merging.passkey.ticket } : {}),
});
