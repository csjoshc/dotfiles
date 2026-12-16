// What a Merge will do, before it runs: the pull request the server read, the owner's passkey when
// the merge needs one, and the answer in a few lines once it came. Nothing merges before a Confirm
// and a passkey.
import { useEffect, useRef, useState } from "react";
import * as api from "../api.js";
import { confirmBody, ENROL_SAID, mergeOf } from "../confirm.js";
import { confirmId } from "../ids.js";
import { settled } from "../state/store.js";
import { answered, Frame, plain, refusal, saidBy, useGuard, useMounted } from "./dialogFrame.jsx";
import { CHROME_FLOOR, canPasskey, usePasskey } from "./passkey.js";

// A sentence of a merge's answer that says a step after the merge was left undone or went wrong
// (act/landing.py): the worktree kept or nothing removed (runs.teardown), a branch not deleted, the
// checkout left alone, a task untold.
const UNDONE = /left alone|still runs|was kept|were kept|was not|were not|nothing was|could not|did not|may have moved|not told|refused/i;
// The answer's sentences: each ends at a full stop that a space and a capital follow. A path or a
// version inside one has no space after its dots.
const sentences = (text) => text.split(/(?<=\.)\s+(?=[A-Z])/).filter(Boolean);

/**
 * What a merge came to in a few lines: what merged, then each step left undone as a warning, or the
 * sentence that tells which tasks were told to catch up. The whole answer stays behind Details.
 */
export function mergedSummary(pull, said) {
  const told = sentences(said).filter((line) => line.startsWith("Told "));
  const undone = sentences(said).filter((line) => UNDONE.test(line));
  const lines = [{ line: `Pull request ${pull.repo} #${pull.number} merged into ${pull.base}.`, warns: false }];
  lines.push(...undone.slice(0, 1).map((line) => ({ line, warns: true })));
  if (undone.length > 1) lines.push({ line: `${undone.length - 1} more under Details.`, warns: true });
  else lines.push(...told.slice(0, 1).map((line) => ({ line, warns: false })));
  if (!undone.length && / was removed\b/.test(said)) lines.splice(1, 0, { line: "Its worktree and branch were removed.", warns: false });
  return lines;
}

const IN_WINDOW = "Use your passkey in the window that opened: nothing merges until you do.";
// The merge post's own budget, above the server's bound: the challenge is good for the passkey TTL
// (120 s, av/avlib/passkey.py) and the post may wait on its answer until then, then gh's merge and the
// clean-up run, each git or gh call given 15-30 s. The default 15 s is under that sum, and a merge
// that outlived it was shown failed while it succeeded. The managed merge's lock can wait longer
// than any budget; a post cut off then leaves the merge running, which a re-press explains.
const MERGE_MS = 5 * 60_000;
// gh's word for a pull's mergeability, as the panel says it.
const VERDICT = { MERGEABLE: "can merge", CONFLICTING: "cannot merge: it conflicts", UNKNOWN: "not known yet" };
const verdict = (word) => VERDICT[word] || String(word || "unknown").toLowerCase().replaceAll("_", " ");
const CHECK_WORD = { pass: "passed", fail: "failed", pending: "running" };

// What the dialog says after reading the pull: why it may not merge, else how its passkey step goes.
function reading(pull, step) {
  if (pull.blocked) return refusal(pull.blocked);
  if (!step || step.ready) return plain(step?.ready || "The server did not say how a merge is confirmed.");
  if (!step.registered) return plain(`A merge needs your passkey, and ${ENROL_SAID}.`);
  return plain("Nothing merges until you press Confirm merge and use your passkey.");
}

// The pull's own facts: what gh read, the mergeability verdict, the head, and each check.
function PullFacts({ pull }) {
  return (
    <dl id={confirmId("merge", "pull")} className="confirm-facts">
      <dt>Pull request</dt>
      <dd>
        {pull.repo} #{pull.number}
      </dd>
      <dt>Title</dt>
      <dd>{pull.title}</dd>
      <dt>Into</dt>
      <dd>{pull.base}</dd>
      <dt>State</dt>
      <dd>{pull.state}</dd>
      <dt>Mergeability</dt>
      <dd id={confirmId("merge", "mergeable")}>{verdict(pull.mergeable)}</dd>
      <dt>Head</dt>
      <dd id={confirmId("merge", "head")} className="confirm-sha">
        {pull.head || "unknown"}
      </dd>
      <dt>Checks</dt>
      <dd id={confirmId("merge", "checks")}>
        {pull.checks?.length ? (
          <ul className="confirm-checks">
            {pull.checks.map(({ name, state }, at) => (
              <li key={`${name}-${at}`} data-state={state}>
                {name}: {CHECK_WORD[state]}
              </li>
            ))}
          </ul>
        ) : (
          "None"
        )}
      </dd>
    </dl>
  );
}

// The dialog's own state, each decided here rather than in the component that draws it.
const mergeOff = (step, blocked) => !step || Boolean(step.ready) || Boolean(blocked);
const registersFor = (off, step) => !off && !step.registered;
const pressable = (phase, held, blocked) => phase === "ready" && !held && !blocked;
const worthRetrying = (phase, blocked) => phase === "failed" || Boolean(blocked);

export function Merge({ task, dispatch }) {
  const [read, setRead] = useState(null); // the pull request and its passkey step, as /pull answered
  // reading, failed, ready, again (read once more after a registration), posting (the merge is
  // out), or over once the server answered it
  const [phase, setPhase] = useState("reading");
  const [said, setSaid] = useState(plain("Reading the pull request…"));
  const guard = useGuard();
  const mounted = useMounted();
  const passkey = usePasskey(task);
  const run = useRef(0);
  const tip = task.actions.find(({ verb }) => verb === "merge")?.tip;

  // Read the pull request and its passkey step. `after` is what a registration just said, kept on
  // the line in the place of the dialog's own words.
  const load = async (after) => {
    const at = ++run.current;
    if (!after) {
      setPhase("reading");
      setSaid(plain("Reading the pull request…"));
    }
    const answer = await api.post("/pull", { task });
    if (!mounted.current || run.current !== at) return;
    const pull = mergeOf(task.id, answer);
    if (!pull) {
      setSaid(refusal(`The pull request could not be read: ${saidBy(answer)}`));
      setPhase("failed");
      return;
    }
    setRead(pull);
    setSaid(after || reading(pull.pull, pull.passkey));
    guard.arm();
    setPhase("ready");
  };
  useEffect(() => {
    load();
  }, []);

  const step = read?.passkey;
  // Why the pull may not merge, as the server read it before any passkey was asked: a failing check,
  // a conflict, a draft. Empty when preflight passed.
  const blocked = read?.pull.blocked || "";
  const off = mergeOff(step, blocked);
  const registers = registersFor(off, step);
  const label = registers ? "Register a passkey" : "Confirm merge";
  const nothing = registers ? "nothing was registered" : "nothing was merged";
  // The window may be opened again at once: only a first press waits for the dialog to be read.
  const held = passkey.phase === "idle" && guard.held;

  const merge = async () => {
    setPhase("posting");
    setSaid(plain(""));
    const answer = await api.post("/merge", { task, ...confirmBody(read) }, { ms: MERGE_MS });
    if (!mounted.current) return void dispatch(settled(task.uid, "merge", saidBy(answer), answer?.done === true));
    if (answer?.done === true) {
      // Merged: the pull's state is what gh made it, and the answer is told in a few lines.
      setRead((was) => ({ ...was, pull: { ...was.pull, state: "merged" } }));
      setSaid({ ...answered(answer), summary: mergedSummary(read.pull, saidBy(answer)) });
      setPhase("over");
      return;
    }
    // A failed merge stays in the dialog: Retry reads the pull again, with a fresh passkey challenge.
    setSaid(answered(answer));
    setPhase("failed");
  };
  // Whatever a registration came to, the pull request is read again: its challenges are spent. So
  // are those of a passkey window closed until its time ran out, which merges nothing.
  const again = (after) => {
    setPhase("again");
    load(after);
  };
  // The window closed and the server could not be asked what it did: the dialog cannot say either.
  const unasked = (why) => refusal(`The server could not be asked whether your passkey was given (${why}): ${nothing}.`);
  const registered = (came) => again("unasked" in came ? unasked(came.unasked) : answered(came.answer));
  const given = (came) => {
    if ("unasked" in came) return again(unasked(came.unasked));
    if (came.lapsed) return again(plain("No passkey was given before its time ran out: nothing was merged."));
    return merge();
  };
  const confirm = () => {
    // Preflight first: Touch ID is never spent on a pull that may not merge.
    if (!pressable(phase, held, blocked)) return;
    const opened = registers ? passkey.open(step.register, registered) : passkey.open(step.ticket, given);
    setSaid(
      opened === ""
        ? plain(registers ? "Register your passkey in the window that opened." : IN_WINDOW)
        : refusal(opened || (canPasskey()
          ? `The browser opened no passkey window. Allow pop-ups for this page, then press ${label} again.`
          : `${CHROME_FLOOR} This browser cannot use a passkey: open this board in Chrome.`)),
    );
  };
  const unanswered = passkey.phase === "unanswered" && phase === "ready";
  const busy = { again: "Reading the pull request…", posting: "Merging…" };
  return (
    <Frame
      name="merge"
      title={said.summary ? `Merged ${task.id}` : `Merge ${task.id}?`}
      task={task}
      dispatch={dispatch}
      safe="Close"
      said={unanswered ? plain(`No passkey was given: ${nothing}. Press ${label} to open the window again.`) : said}
      retry={worthRetrying(phase, blocked) ? () => load() : null}
      effects={read && tip ? confirmId("merge", "note") : ""}
      confirm={
        ["ready", "again", "posting"].includes(phase) && {
          id: confirmId("merge", registers ? "register" : "go"),
          label,
          busy: busy[phase] ?? (passkey.phase === "window" ? "Waiting for your passkey…" : ""),
          off: off || (phase === "ready" && held),
          held: !off && phase === "ready" && held,
          describedBy: confirmId("merge", off ? "said" : "pull"),
          press: confirm,
        }
      }
    >
      <p id={confirmId("merge", "floor")} className="confirm-note">
        {CHROME_FLOOR}
      </p>
      {read && (
        <>
          <PullFacts pull={read.pull} />
          {tip && (
            <p id={confirmId("merge", "note")} className="confirm-note">
              {tip}
            </p>
          )}
        </>
      )}
    </Frame>
  );
}
