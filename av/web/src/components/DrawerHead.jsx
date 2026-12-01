// The drawer's sticky head: task id with copy button, state chip, optional Draft badge, close
// button, title, and agent note; also renders the head for a task missing from the board.
import { useEffect } from "react";
import { useCopy } from "./Copy.jsx";
import { COPIED, COPY } from "./icons.js";
import { Tip } from "./Tool.jsx";

// What a draft pull request's badge says when pointed at: why the task offers no Merge. The
// badge takes focus so the sentence is read, not kept under a title.
const DRAFT = "The pull request is a draft: GitHub merges no draft, so Merge is offered once it is marked ready for review.";

/** A draft pull request's badge: `Draft` or `Draft PR`, with the reason Merge is held back in its tip. */
export function DraftBadge({ id, words }) {
  return (
    <Tip
      tip={DRAFT}
      side="bottom"
      align="start"
      popupClassName="tool-tip drawer-draft-tip"
      render={<span id={id} className="drawer-draft" tabIndex={0} />}
    >
      {words}
    </Tip>
  );
}

/** Head for an address pointing at a task not currently on the board. */
export function MissingDrawerHead({ root, uid, onClose }) {
  return (
    <section id={`${root}-head`} className="drawer-head">
      <div className="drawer-top">
        <code className="drawer-id">{uid}</code>
        <span className="drawer-space" />
        <button type="button" id={`${root}-close`} className="drawer-close" aria-label="Close" title="Close (Esc)" onClick={onClose}>
          ×
        </button>
      </div>
      <p className="drawer-note">The task {uid} is not on the board.</p>
      <p>
        <button type="button" className="drawer-btn" onClick={onClose}>
          Close
        </button>
      </p>
    </section>
  );
}

export function DrawerHead({ root, task, draft, onClose }) {
  const { copied, copy, reset } = useCopy();
  useEffect(reset, [task.uid, reset]);
  return (
    <section id={`${root}-head`} className="drawer-head">
      <div className="drawer-top">
        <code className="drawer-id" title={task.id}>
          {task.id}
        </code>
        <Tip
          tip="Copy id"
          className="drawer-mini"
          aria-label={`Copy id ${task.id}`}
          data-copied={copied || undefined}
          onClick={() => copy(task.id)}
        >
          <svg className="drawer-icon" viewBox="0 0 16 16" aria-hidden="true">
            <path d={copied ? COPIED : COPY} />
          </svg>
        </Tip>
        <span className="drawer-copied" role="status">
          {copied ? "Copied" : ""}
        </span>
        <span className="drawer-chip" data-state={task.state}>
          {task.label}
        </span>
        {draft && <DraftBadge id={`${root}-draft`} words="Draft PR" />}
        <span className="drawer-space" />
        <button type="button" id={`${root}-close`} className="drawer-close" aria-label="Close" title="Close (Esc)" onClick={onClose}>
          ×
        </button>
      </div>
      <h2 className="drawer-title">{task.title}</h2>
      {task.agent && <p className="drawer-note">{task.agent.label}</p>}
    </section>
  );
}
