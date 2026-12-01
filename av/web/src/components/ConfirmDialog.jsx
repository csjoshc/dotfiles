// What a Cancel or a Merge will do, before it runs: a dialog over the board that reads the effects
// from the server, waits for one Confirm and shows the server's answer in place. Nothing that
// changes anything is posted before that press, and Esc or the safe button closes the dialog with
// nothing run. A merge also needs the owner's passkey, given in a window of the server's own: the
// server checks it, and the dialog only says what came of it.
import { useCallback, useEffect, useRef, useState } from "react";
import { Dialog } from "@base-ui/react/dialog";
import { cancelBody, cancelPlanOf, cancelSays, confirmBody, mergeOf, passkeyWindow } from "../confirm.js";
import * as api from "../api.js";
import { closeDialog, settled, taskOf } from "../state/store.js";
import "./ConfirmDialog.css";
import { PathText } from "./Copy.jsx";
import { GUARD } from "./guard.js";

// Milliseconds between two looks at the passkey window, and how long after it closed the server
// may still say that it answered.
const WATCH = 250;
const GRACE = 1000;

const saidBy = (answer) => (typeof answer?.said === "string" && answer.said) || "The server did not say why.";
const plain = (text) => ({ text, error: false });
const refusal = (text) => ({ text, error: true });
const answered = (answer) => ({ text: saidBy(answer), error: answer?.done !== true });

/**
 * A dialog's guard: `held` from `arm`, when its content showed, until it has been shown long enough
 * to confirm. While it is held the Confirm says that it is off.
 */
function useGuard() {
  const [held, setHeld] = useState(true);
  const wait = useRef(0);
  useEffect(() => () => clearTimeout(wait.current), []);
  return {
    held,
    arm() {
      clearTimeout(wait.current);
      setHeld(true);
      wait.current = setTimeout(() => setHeld(false), GUARD);
    },
  };
}

/** Whether the component is still in the page: an answer that comes after it left is not drawn. */
function useMounted() {
  const mounted = useRef(true);
  useEffect(
    () => () => {
      mounted.current = false;
    },
    [],
  );
  return mounted;
}

/**
 * Ask the server whether the passkey window answered `ticket`. The window is the server's own page
 * on another origin and tells this page nothing, so the server is asked: `/register` answers once
 * the window has answered the challenge it is posted, whatever the challenge is for, or once the
 * challenge ran out, and stores nothing unless the window made a passkey. That is `{heard: true,
 * answer}`. A post the server refused, or one that never reached it, says nothing of the window:
 * `{heard: false, said}`. `api.post` gives the two one shape, so this post is made here.
 */
async function windowAnswer(task, ticket) {
  try {
    const answer = await fetch(`${api.base}/register`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ repo: task.repo, bead: task.id, ticket }),
    });
    if (answer.ok) return { heard: true, answer: await answer.json() };
    const text = (await answer.text()).trim();
    let said = "";
    try { said = JSON.parse(text)?.said ?? ""; } catch { /* not the refusal shape */ }
    return { heard: false, said: said || text || `the server answered ${answer.status}` };
  } catch {
    return { heard: false, said: "the server did not answer" };
  }
}

/** State paired with a ref updated synchronously on every write, so async callbacks always read the latest value. */
function useRefState(initial) {
  const [value, setValue] = useState(initial);
  const ref = useRef(value);
  const set = useCallback((next) => {
    ref.current = next;
    setValue(next);
  }, []);
  return [value, set, ref];
}

/**
 * The passkey window for one challenge at a time, and the question that waits on it (`windowAnswer`).
 * One question stays out while the owner opens the window again. A question that failed is no
 * answer: it is asked again when the window closes, and nothing is told before the server answered
 * one, unless it could not be asked at all.
 * `phase` is idle, window (open, or just closed), or unanswered (closed, and the server, asked,
 * heard nothing): nothing was posted that merges, and the window can be opened again.
 */
function usePasskey(task) {
  const [phase, move, now] = useRefState("idle");
  const mounted = useMounted();
  // The challenge whose answer is waited for: its window, who is told what came of it, whether
  // the question is out now, and what the last one that failed said.
  const held = useRef({ ticket: "", win: null });
  // The wait on the challenge is over: its `heard` is told what came of it.
  const over = (came) => {
    const { heard, win } = held.current;
    held.current = { ticket: "", win };
    move("idle");
    heard(came);
  };
  const ask = async () => {
    const waited = held.current;
    waited.out = true;
    const got = await windowAnswer(task, waited.ticket);
    if (held.current !== waited) return;
    waited.out = false;
    if (!mounted.current) return;
    if (got.heard) return void over({ answer: got.answer, lapsed: now.current === "unanswered" });
    waited.failed = got.said;
    // Asked after the window closed and its moment passed: there is nothing left to wait for.
    if (now.current === "unanswered") over({ unasked: got.said });
  };
  useEffect(() => {
    if (phase !== "window") return undefined;
    let closed = 0; // when the window was first seen closed
    const watch = setInterval(() => {
      const waited = held.current;
      if (!waited.ticket) return;
      if (!waited.win?.closed) {
        closed = 0;
        return;
      }
      if (!closed) {
        closed = performance.now();
        // The window posts its answer before it closes: a question that failed while it was
        // open is asked again now.
        if (!waited.out) ask();
        return;
      }
      if (performance.now() - closed < GRACE) return;
      // A moment later the server has said that the window answered, or it still waits and no
      // passkey was given, or it could not be asked.
      if (waited.out) move("unanswered");
      else over({ unasked: waited.failed });
    }, WATCH);
    return () => clearInterval(watch);
  }, [phase]);
  // A dialog that closes leaves its passkey window be: the window has no opener (see `open`), and
  // Chrome refuses a close from a page that is not its opener, logging "Unsafe attempt to initiate
  // navigation". The window closes itself once it has answered; the owner closes one left waiting.
  return {
    phase,
    /**
     * Open the window for `ticket`. While the dialog is still open `heard` is told what came of
     * it, once: `{answer, lapsed}`, what the server said when the window answered or the challenge
     * ran out, and whether the window had been closed with no answer by then (the challenge then
     * ran out with no passkey given); or `{unasked}`, why the server could not be asked once the
     * window had closed. False when the browser opened no window.
     */
    open(ticket, heard) {
      const waiting = held.current.ticket === ticket;
      // A second press while the window is open shows it: one challenge has one window.
      if (waiting && held.current.win && !held.current.win.closed) {
        held.current.win.focus();
        return true;
      }
      const win = window.open(passkeyWindow(location.port, ticket), "av-passkey", "popup,width=440,height=320");
      if (!win) return false;
      // The window needs no way back to the board, and gets none.
      win.opener = null;
      if (waiting) Object.assign(held.current, { win, heard });
      else held.current = { ticket, win, heard, out: false, failed: "" };
      move("window");
      if (!held.current.out) ask();
      return true;
    },
  };
}

/**
 * The dialog's frame: its name, the task it is about, and the choice that runs nothing first in the
 * focus. `confirm` is the Confirm's own props, or nothing while none is offered.
 */
function Frame({ name, title, task, dispatch, safe, said, confirm, retry = null, effects = "", children }) {
  const keep = useRef(null);
  const opener = useRef(document.activeElement);
  const inDrawer = useRef(Boolean(opener.current?.closest?.(".drawer")));
  // Where the focus goes when the dialog closes and the button that opened it is gone: to what
  // still stands for the task where that button was. The drawer, when the task's new state took
  // the button out of its bar; the task's card, when the button was in the card's summary, which
  // closed as the dialog took the focus.
  const stands = () => {
    const drawer = document.querySelector(".drawer");
    const card = task && document.getElementById(`card-${task.short}`);
    return (inDrawer.current ? (drawer ?? card) : (card ?? drawer)) ?? true;
  };
  // The Confirm leaves once the server answered it, or gives way to another step's. React detaches
  // its ref while it still holds the focus: the choice that runs nothing takes it then.
  const watch = useCallback(
    (element) => () => {
      if (document.activeElement === element) keep.current?.focus();
    },
    [],
  );
  return (
    <Dialog.Root open onOpenChange={(open) => open || dispatch(closeDialog())}>
      <Dialog.Portal>
        <Dialog.Backdrop className="confirm-backdrop" />
        <Dialog.Popup
          id={`confirm-${name}`}
          className="confirm"
          initialFocus={keep}
          // Described by what the press would do, after the task it is about: what a screen reader
          // reads as the dialog opens.
          aria-describedby={[task && `confirm-${name}-task`, effects].filter(Boolean).join(" ") || undefined}
          // Back to the button that opened the dialog, so the focus is never dropped to the page.
          finalFocus={() => (opener.current?.isConnected ? opener.current : stands())}
        >
          <Dialog.Title className="confirm-title">{title}</Dialog.Title>
          {task && (
            <Dialog.Description id={`confirm-${name}-task`} className="confirm-task">
              {task.title}
              {task.agent && ` · ${task.agent.label}`}
            </Dialog.Description>
          )}
          {children}
          {said.summary && (
            <ul id={`confirm-${name}-summary`} className="confirm-summary" role="status">
              {said.summary.map(({ line, warns }, at) => (
                <li key={line} data-warns={warns || undefined}>
                  {warns && <span className="confirm-warn">Warning: </span>}
                  {withPaths(line, `confirm-${name}-summary-${at}`)}
                </li>
              ))}
            </ul>
          )}
          {said.text && said.summary && (
            // The server's whole answer, a sentence for each step, kept for whoever wants it.
            <details className="confirm-details">
              <summary>Details</summary>
              <p id={`confirm-${name}-said`} className="av-status confirm-said">
                {said.text}
              </p>
            </details>
          )}
          {said.text && !said.summary && (
            <p
              id={`confirm-${name}-said`}
              className="av-status confirm-said"
              role={said.error ? "alert" : "status"}
              data-state={said.error ? "error" : undefined}
            >
              {said.text}
            </p>
          )}
          <div className="confirm-buttons">
            <Dialog.Close ref={keep} id={`confirm-${name}-keep`} className="av-button">
              {safe}
            </Dialog.Close>
            {retry && (
              <button type="button" id={`confirm-${name}-retry`} className="av-button" onClick={retry}>
                Retry
              </button>
            )}
            {confirm && <Confirm key={confirm.id} watch={watch} {...confirm} />}
          </div>
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

/** A dialog's Confirm: pending, it says so in words and takes no press; off, it says why and keeps the focus. */
function Confirm({ id, label, busy = "", off = false, held = false, danger = false, describedBy, press, watch }) {
  return (
    <button
      ref={watch}
      type="button"
      id={id}
      className="av-button"
      data-variant={danger ? "danger" : "primary"}
      // Off only until the dialog has been shown long enough to read: drawn filled, and fainter.
      data-held={held || undefined}
      aria-busy={busy ? true : undefined}
      aria-disabled={off || undefined}
      aria-describedby={describedBy}
      onClick={() => off || press()}
    >
      {busy || label}
    </button>
  );
}

function Cancel({ task, dispatch }) {
  const [plan, setPlan] = useState(null);
  // reading, failed, ready, posting, or over once the server answered the Confirm
  const [phase, setPhase] = useState("reading");
  const [said, setSaid] = useState(plain("Reading what a cancel will do…"));
  const guard = useGuard();
  const mounted = useMounted();
  const sent = useRef(false);
  const run = useRef(0);

  const load = () => {
    const at = ++run.current;
    setPhase("reading");
    setSaid(plain("Reading what a cancel will do…"));
    api.post("/cancel-plan", { task }).then((answer) => {
      if (!mounted.current || run.current !== at) return;
      const read = cancelPlanOf(task.id, answer);
      if (!read) {
        setSaid(refusal(`What a cancel would do could not be read: ${saidBy(answer)}`));
        setPhase("failed");
        return;
      }
      setPlan(read);
      setSaid(plain("Nothing is stopped, closed or removed until you press Confirm cancel."));
      guard.arm();
      setPhase("ready");
    });
  };
  useEffect(() => {
    load();
  }, []);

  const confirm = async () => {
    if (phase !== "ready" || sent.current || guard.held) return;
    sent.current = true;
    setPhase("posting");
    setSaid(plain(""));
    const answer = await api.post("/act", { task, ...cancelBody({ bead: task.id }) });
    // A dialog closed meanwhile cannot say it: a refusal is then the board's to show.
    if (!mounted.current) return void dispatch(settled(task.uid, "cancel", saidBy(answer), answer?.done === true));
    setSaid(answered(answer));
    setPhase("over");
  };
  return (
    <Frame
      name="cancel"
      title={`Cancel ${task.id}?`}
      task={task}
      dispatch={dispatch}
      safe={phase === "over" || phase === "failed" ? "Close" : "Keep working"}
      said={said}
      retry={phase === "failed" ? load : null}
      effects={plan ? "confirm-cancel-effects" : ""}
      confirm={
        (phase === "ready" || phase === "posting") && {
          id: "confirm-cancel-go",
          label: "Confirm cancel",
          busy: phase === "posting" ? "Cancelling…" : "",
          off: phase === "ready" && guard.held,
          held: phase === "ready" && guard.held,
          danger: true,
          describedBy: "confirm-cancel-effects",
          press: confirm,
        }
      }
    >
      {plan && (
        <ul id="confirm-cancel-effects" className="confirm-effects">
          {cancelSays(plan).map((line, at) => (
            <li key={line}>{withPaths(line, `confirm-cancel-effect-${at}`)}</li>
          ))}
        </ul>
      )}
    </Frame>
  );
}

// A folder's absolute path in a sentence: after a space, up to the stop or the colon after it.
const PATH = /(?<=^|\s)(\/[^\s:,;]*[^\s:,;.])/;

/** A sentence with each path in it on one line, cut in its middle and copied at a press; `id` and
 * the path's place in the sentence name each. */
function withPaths(text, id) {
  return text.split(PATH).map((part, at) => (at % 2 ? <PathText key={at} id={`${id}-path-${(at - 1) / 2}`} path={part} /> : part));
}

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

function Merge({ task, dispatch }) {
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
    const step = pull.passkey;
    setRead(pull);
    if (after) setSaid(after);
    else if (!step || step.ready) setSaid(plain(step?.ready || "The server did not say how a merge is confirmed."));
    else if (!step.registered) setSaid(plain("A merge needs your passkey, and none is registered yet."));
    else setSaid(plain("Nothing merges until you press Confirm merge and use your passkey."));
    guard.arm();
    setPhase("ready");
  };
  useEffect(() => {
    load();
  }, []);

  const step = read?.passkey;
  const off = !step || Boolean(step.ready);
  const registers = !off && !step.registered;
  const label = registers ? "Register a passkey" : "Confirm merge";
  const nothing = registers ? "nothing was registered" : "nothing was merged";
  // The window may be opened again at once: only a first press waits for the dialog to be read.
  const held = passkey.phase === "idle" && guard.held;

  const merge = async () => {
    setPhase("posting");
    setSaid(plain(""));
    const answer = await api.post("/merge", { task, ...confirmBody(read) });
    if (!mounted.current) return void dispatch(settled(task.uid, "merge", saidBy(answer), answer?.done === true));
    if (answer?.done === true) {
      // Merged: the pull's state is what gh made it, and the answer is told in a few lines.
      setRead((was) => ({ ...was, pull: { ...was.pull, state: "merged" } }));
      setSaid({ ...answered(answer), summary: mergedSummary(read.pull, saidBy(answer)) });
    } else setSaid(answered(answer));
    setPhase("over");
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
    if (phase !== "ready" || held) return;
    const opened = registers ? passkey.open(step.register, registered) : passkey.open(step.ticket, given);
    setSaid(
      opened
        ? plain(registers ? "Register your passkey in the window that opened." : IN_WINDOW)
        : refusal(`The browser opened no passkey window. Allow pop-ups for this page, then press ${label} again.`),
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
      retry={phase === "failed" ? () => load() : null}
      effects={read && tip ? "confirm-merge-note" : ""}
      confirm={
        ["ready", "again", "posting"].includes(phase) && {
          id: registers ? "confirm-merge-register" : "confirm-merge-go",
          label,
          busy: busy[phase] ?? (passkey.phase === "window" ? "Waiting for your passkey…" : ""),
          off: off || (phase === "ready" && held),
          held: !off && phase === "ready" && held,
          describedBy: off ? "confirm-merge-said" : "confirm-merge-pull",
          press: confirm,
        }
      }
    >
      {read && (
        <>
          <dl id="confirm-merge-pull" className="confirm-facts">
            <dt>Pull request</dt>
            <dd>
              {read.pull.repo} #{read.pull.number}
            </dd>
            <dt>Title</dt>
            <dd>{read.pull.title}</dd>
            <dt>Into</dt>
            <dd>{read.pull.base}</dd>
            <dt>State</dt>
            <dd>{read.pull.state}</dd>
          </dl>
          {tip && (
            <p id="confirm-merge-note" className="confirm-note">
              {tip}
            </p>
          )}
        </>
      )}
    </Frame>
  );
}

export function ConfirmDialog({ state, dispatch }) {
  const { name, uid } = state.dialog;
  const task = taskOf(state, uid);
  if (!task) {
    const gone = plain("This task is no longer on the board.");
    return <Frame name={name} title={name === "merge" ? "Merge a task" : "Cancel a task"} dispatch={dispatch} safe="Close" said={gone} />;
  }
  const Kind = name === "merge" ? Merge : Cancel;
  // One dialog, one task: a dialog opened on another task reads that task's effects anew.
  return <Kind key={uid} task={task} dispatch={dispatch} />;
}
