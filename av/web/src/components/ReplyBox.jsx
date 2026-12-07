// Where the owner writes to the task's agent. The text goes as one reply on a press of Send or on
// Cmd or Ctrl+Enter; a plain Enter adds a line. A draft is kept for the task while the page lives and
// in localStorage between visits, so a closed drawer and a reload lose nothing; only a landed send
// clears it. Neither a refusal nor a server that does not answer loses the text — the box says what the
// server said instead. A second press while a reply is out sends nothing, and an Enter an input
// method is still composing does not either. Over the server's cap the box says how far over and
// Send is off: nothing is cut without a word. Where the task offers no reply the part is one line
// that says so; a box that holds a draft, or the focus, when the task stops offering one stays, off,
// and says so in words tied to the field.
import { useCallback, useEffect, useId, useRef, useSyncExternalStore } from "react";
import { sendReply } from "../actions.js";
import { textCap } from "../rules.js";
import { forgetDraft, readDraft, saveDraft } from "../state/replyDrafts.js";
import { Tip } from "./Tool.jsx";
import "./ActivityFeed.css";

// A reply belongs to its task for the life of the page, including while its drawer is closed.
const replies = new Map();
const listeners = new Set();
const empty = { text: "", busy: false, said: "", sent: false, focused: false };
const replyOf = (uid) => replies.get(uid) ?? empty;
function setReply(uid, changes) {
  const next = { ...replyOf(uid), ...changes };
  if (next.text || next.busy || next.said || next.sent || next.focused) replies.set(uid, next);
  else replies.delete(uid);
  for (const tell of listeners) tell();
}
// A kept draft read once for a task the page has not drawn yet: a reload opens its box with it.
function useKeptDraft(uid) {
  useEffect(() => {
    if (replies.has(uid)) return;
    const draft = readDraft(uid);
    if (draft) setReply(uid, { text: draft });
  }, [uid]);
}
// A sent confirmation is quiet news; a refusal interrupts.
const noteRole = (sent) => (sent ? "status" : "alert");
// What an answer leaves in the box: the sent text and its draft go, a newer draft and a refusal
// stay, and the note says which.
function applyAnswer(uid, answer, text) {
  const current = replyOf(uid).text;
  const done = Boolean(answer?.done) && current === text;
  const said = answer?.done ? (done ? "Sent" : "") : answer?.said || "The server did not answer";
  setReply(uid, { busy: false, text: done ? "" : current, said, sent: done });
  if (done) forgetDraft(uid);
}
// The task left the board while the reply was out: a landed send takes the box with it, and a
// reply that did not land keeps the draft it was typed from.
function settleGone(uid, answer, text) {
  const current = replyOf(uid).text;
  if (answer?.done && current === text) {
    setReply(uid, { busy: false, text: "", said: "", sent: false, focused: false });
    forgetDraft(uid);
  } else {
    setReply(uid, { busy: false, focused: false });
  }
}
function subscribe(tell) {
  listeners.add(tell);
  return () => listeners.delete(tell);
}

/** Drop kept reply state (drafts and stale refusals) for tasks no longer on the board. */
export function pruneReplies(live) {
  let changed = false;
  for (const [uid, entry] of replies) {
    if (!live.has(uid) && !entry.busy) {
      // A task that left with no unsent text has no draft to bring back; one with text keeps it.
      if (!entry.text) forgetDraft(uid);
      replies.delete(uid);
      changed = true;
    }
  }
  if (changed) for (const tell of listeners) tell();
}

/** One of App's effects: evicts reply drafts and stale refusals when tasks leave the board. */
export function useReplyCleanup(state) {
  useEffect(() => {
    if (state.repos.length > 0) pruneReplies(state.index);
  }, [state.index, state.repos.length]);
}

/** Whether the task's reply part is its one line: no reply offered, nothing typed, sent or said for
 * it, and no one in its box. `task` may be absent: the drawer asks before it knows the task. */
export function useQuietReply(task) {
  const uid = task?.uid ?? "";
  const reply = useSyncExternalStore(subscribe, () => replyOf(uid));
  if (!task || task.actions.some((action) => action.verb === "reply")) return false;
  return reply === empty;
}

export function ReplyBox({ state, task, chord = "" }) {
  const { uid } = task;
  const offered = task.actions.some((action) => action.verb === "reply");
  const { text, busy, said, sent, focused } = useSyncExternalStore(subscribe, () => replyOf(uid));
  const area = useRef(null);
  const held = useRef(uid);
  held.current = uid;
  const latest = useRef(state);
  latest.current = state;
  const ids = useId(); // the notes the field is described by: why it is off, over the cap, refused
  const whyId = `${ids}-why`;
  const saidId = `${ids}-said`;
  const overId = `${ids}-over`;
  useKeptDraft(uid);

  useEffect(() => {
    if (state.repos.length > 0) pruneReplies(state.index);
  }, [state.index, state.repos.length]);

  useEffect(
    () => () => {
      if (replyOf(uid).focused) setReply(uid, { focused: false });
    },
    [uid],
  );

  // The box takes the size of its text, at most two fifths of the drawer: past that it scrolls. Its
  // border and the gutter the CSS keeps for the scrollbar are no part of what the text holds, so the
  // height set carries them on top of the cap — the field itself reaches it exactly.
  const fit = useCallback(() => {
    const box = area.current;
    if (!box) return;
    const cap = (box.closest(".board-drawer")?.clientHeight ?? window.innerHeight) * 0.4;
    box.style.height = "auto";
    const chrome = box.offsetHeight - box.clientHeight;
    box.style.height = `${Math.min(box.scrollHeight, cap) + chrome}px`;
  }, []);
  useEffect(fit, [text, fit]);
  useEffect(() => {
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, [fit]);

  // Opened at its own part — the Reply action, or part=reply in the address — the box takes focus
  // once the drawer's own has landed.
  useEffect(() => {
    if (state.drawer?.part !== "reply") return;
    const at = setTimeout(() => area.current?.focus(), 0);
    return () => clearTimeout(at);
  }, [state.drawer]);

  // The server's cap, from its rules, so the box can say it before the server refuses the text.
  const cap = textCap(state.rules);
  const over = Math.max(0, text.length - cap);
  const canSend = offered && text.trim() !== "" && over === 0;
  // Why there is no reply, by the state's own word: a label that gives a cause after a colon keeps
  // only what comes before it, so no sentence runs into another.
  const none = `${task.label.split(":")[0]}: this task offers no reply.`;

  const change = (event) => {
    const { value } = event.target;
    setReply(uid, { text: value, said: "", sent: false });
    saveDraft(uid, value);
  };

  const send = () => {
    if (!canSend || replyOf(uid).busy) return;
    setReply(uid, { busy: true, said: "", sent: false });
    sendReply(task, text).then((answer) => {
      if (latest.current.repos.length > 0 && !latest.current.index.has(uid)) {
        settleGone(uid, answer, text);
        return;
      }
      applyAnswer(uid, answer, text);
      if (held.current === uid) area.current?.focus();
    });
  };

  // Cmd or Ctrl+Enter sends; a plain Enter is the line it always was, and a composing key — told by
  // isComposing, or by the 229 an input method reports in its place — is the method's, not the box's.
  const keyed = (event) => {
    if (event.key !== "Enter" || !(event.metaKey || event.ctrlKey)) return;
    if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
    event.preventDefault();
    send();
  };

  const described = [!offered && whyId, said && saidId, over > 0 && overId].filter(Boolean).join(" ");
  const form = (
    <form
      className="reply-form"
      onSubmit={(event) => {
        // The submit is the send: no inline handler could stand under the page's policy, so this is
        // heard by script alone, and it never navigates.
        event.preventDefault();
        send();
      }}
      onKeyDown={keyed}
      onFocus={() => setReply(uid, { focused: true })}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setReply(uid, { focused: false });
      }}
    >
      <textarea
        ref={area}
        className="av-field reply-text"
        aria-label="Reply to the agent"
        aria-describedby={described || undefined}
        placeholder="Say what the agent should do next…"
        rows={3}
        value={text}
        // Not the disabled attribute: a disabled field takes no focus, and the drawer's arrow
        // keys read where focus landed — as Tool does for its off buttons, readOnly plus
        // aria-disabled keeps the field a text field its reason note stays tied to.
        readOnly={!offered}
        aria-disabled={!offered || undefined}
        onChange={change}
      />
      <div className="reply-row">
        <button
          type="submit"
          className="av-button reply-send"
          data-variant="primary"
          // Busy is aria-busy, not disabled: a disabled button drops the keyboard's focus to the
          // page while the reply is out, and a press while it is out is ignored by send().
          disabled={!busy && !canSend}
          aria-busy={busy || undefined}
        >
          {busy ? "Sending…" : "Send"}
        </button>
        <kbd className="reply-chord">{chord}</kbd>
        {!offered && (
          <p className="reply-why" id={whyId}>
            {none}
          </p>
        )}
        {said && (
          <p className="reply-said" id={saidId} role={noteRole(sent)}>
            {said}
          </p>
        )}
        {over > 0 && (
          <p className="reply-over" id={overId}>
            {over.toLocaleString()} characters over the {cap.toLocaleString()} a reply holds — send it shorter, or
            in two.
          </p>
        )}
      </div>
    </form>
  );

  // A task that takes no reply, with nothing typed for it and no one in its box: one line says so.
  const boxHasContent = text !== "" || said !== "" || busy || focused;
  if (!offered && !boxHasContent) {
    return (
      <p className="reply-none" id={whyId}>
        {none}
      </p>
    );
  }

  // The same tree whether the task offers a reply or not: the box is drawn anew under a different
  // parent on the flip, and a remounted field drops the focus to the page. Only the off styling and
  // the tip change: a task whose state offers no reply shows the part off, the why note tied to the
  // field says it in words, and the tip repeats them where the owner points.
  return (
    <Tip
      tip={offered ? "" : none}
      render={<div className={offered ? "reply-box" : "reply-box reply-off-area"} />}
    >
      {form}
    </Tip>
  );
}
