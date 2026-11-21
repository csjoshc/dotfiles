// Where the owner writes to the task's agent. The text goes as one reply on a press of Send or on
// Cmd or Ctrl+Enter; a plain Enter adds a line. A draft is kept for the task while the page lives, so
// a closed drawer loses nothing, and neither a refusal nor a server that does not answer loses the
// text — the box says what the server said instead. A second press while a reply is out sends
// nothing, and an Enter an input method is still composing does not either. Over the server's cap
// the box says how far over and Send is off: nothing is cut without a word. Where the task offers
// no reply the whole part is off, and says so in words tied to the field.
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Tooltip } from "@base-ui/react/tooltip";
import * as api from "../api.js";
import "./ActivityFeed.css";

// The most a request's text holds (kinds.TEXT_CAP), mirrored here so the box can say it before the
// server refuses it.
const CAP = 10_000;

// The unsent text of each task's box, for the life of the page: closing a drawer loses none of it.
const DRAFTS = new Map();

export function ReplyBox({ state, task }) {
  const offered = task.actions.some((action) => action.verb === "reply");
  const [text, setText] = useState(() => DRAFTS.get(task.uid) ?? "");
  // The uids a reply is out for: this task's is the one Send reads busy on — never disabled, so the
  // keyboard's focus stays on the button that was pressed — and it stops no other task's send. The
  // ref is the same set a press is judged on, read before React has drawn the first press.
  const [out, setOut] = useState(new Set());
  const flying = useRef(new Set());
  const [said, setSaid] = useState("");
  const area = useRef(null);
  const held = useRef(task.uid); // the uid the box shows now
  const ids = useId(); // the notes the field is described by: why it is off, over the cap, refused
  const whyId = `${ids}-why`;
  const saidId = `${ids}-said`;
  const overId = `${ids}-over`;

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

  // A step to another task swaps whose draft the box holds.
  useEffect(() => {
    held.current = task.uid;
    setText(DRAFTS.get(task.uid) ?? "");
    setSaid("");
  }, [task.uid]);

  // Opened at its own part — the Reply action, or part=reply in the address — the box takes focus
  // once the drawer's own has landed.
  useEffect(() => {
    if (state.drawer?.part !== "reply") return;
    const at = setTimeout(() => area.current?.focus(), 0);
    return () => clearTimeout(at);
  }, [state.drawer]);

  const over = Math.max(0, text.length - CAP);
  const busy = out.has(task.uid);
  const canSend = offered && text.trim() !== "" && over === 0;

  const change = (event) => {
    setText(event.target.value);
    DRAFTS.set(task.uid, event.target.value);
    setSaid("");
  };

  const send = () => {
    const uid = task.uid;
    const value = text;
    if (!canSend || flying.current.has(uid)) return;
    flying.current.add(uid);
    setOut(new Set(flying.current));
    setSaid("");
    api.post("/reply", { task, text: value }).then((answer) => {
      flying.current.delete(uid);
      setOut(new Set(flying.current));
      if (answer?.done && DRAFTS.get(uid) === value) {
        // Typed on while the reply was out: what is there now is not what was sent, and stays.
        // And a step to another task while it was out still clears the draft it went from.
        DRAFTS.delete(uid);
        if (held.current === uid) setText("");
      } else if (!answer?.done && held.current === uid) {
        setSaid(answer?.said || "The server did not answer");
      }
      // The press that sent it is done with: focus rests on the field the next words go into.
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
        {!offered && (
          <p className="reply-why" id={whyId}>
            {`${task.label}: this task offers no reply.`}
          </p>
        )}
        {said && (
          <p className="reply-said" id={saidId} role="alert">
            {said}
          </p>
        )}
        {over > 0 && (
          <p className="reply-over" id={overId}>
            {over.toLocaleString()} characters over the {CAP.toLocaleString()} a reply holds — send it shorter, or
            in two.
          </p>
        )}
      </div>
    </form>
  );

  if (!offered) {
    // A task whose state offers no reply shows the part off; the why note tied to the field says it
    // in words, and the tip repeats them where the owner points.
    return (
      <Tooltip.Root>
        <Tooltip.Trigger render={<div className="reply-box reply-off-area" />}>{form}</Tooltip.Trigger>
        <Tooltip.Portal>
          <Tooltip.Positioner sideOffset={6}>
            <Tooltip.Popup className="tool-tip">{`${task.label}: this task offers no reply.`}</Tooltip.Popup>
          </Tooltip.Positioner>
        </Tooltip.Portal>
      </Tooltip.Root>
    );
  }
  return <div className="reply-box">{form}</div>;
}
