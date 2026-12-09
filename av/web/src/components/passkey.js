// The owner's passkey, as a dialog asks for it: a window of the server's own, one challenge at a
// time, and the question that waits on it. Nothing here merges: the server answers what came of a
// challenge, and the dialog only says it.
import { useCallback, useEffect, useRef, useState } from "react";
import * as api from "../api.js";
import { passkeyWindow } from "../confirm.js";
import { useMounted } from "./dialogFrame.jsx";

// Milliseconds between two looks at the passkey window, and how long after it closed the server
// may still say that it answered.
const WATCH = 250;
const GRACE = 1000;

// The board's passkey windows are Chrome-only (BOM.md): Chromium has WebAuthn, and no other browser
// is supported. The dialog says the floor up front, and none is opened where it cannot be answered.
export const CHROME_FLOOR = "Merging from the board needs Chrome.";
export const canPasskey = () => Boolean(window.PublicKeyCredential && navigator.credentials?.get);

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
export function usePasskey(task) {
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
     * Open the window for `ticket`, or show the one already open for it. While the dialog is still
     * open `heard` is told what came of it, once: `{answer, lapsed}`, what the server said when the
     * window answered or the challenge ran out, and whether the window had been closed with no
     * answer by then (the challenge then ran out with no passkey given); or `{unasked}`, why the
     * server could not be asked once the window had closed. "" when the window for `ticket` is open,
     * else what kept it from opening: the browser's popup block, or another challenge's window still
     * open, which one ceremony at a time is never started beside.
     */
    open(ticket, heard) {
      // A browser without WebAuthn can answer no challenge: open none for it.
      if (!canPasskey()) return false;
      const waiting = held.current.ticket === ticket;
      const open = held.current.win;
      if (open && !open.closed) {
        open.focus();
        // The same challenge shows its window; another's is answered or closed before a new one.
        if (waiting) Object.assign(held.current, { heard });
        return waiting ? "" : "Another passkey window is still open: answer or close it first.";
      }
      const win = window.open(passkeyWindow(location.port, ticket), "av-passkey", "popup,width=440,height=320");
      if (!win) return "The browser opened no passkey window. Allow pop-ups for this page, then press again.";
      // The window needs no way back to the board, and gets none.
      win.opener = null;
      if (waiting) Object.assign(held.current, { win, heard });
      else held.current = { ticket, win, heard, out: false, failed: "" };
      move("window");
      if (!held.current.out) ask();
      return "";
    },
  };
}
