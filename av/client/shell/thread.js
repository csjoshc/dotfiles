// Reply, Resolve and Reopen on the panel's thread entries. Reply aims the message box at an entry and
// Send carries its id as replyTo, the plumbing a request already has. A done thread folds where it
// sits; the reader's Resolve or Reopen is kept per page in localStorage, as the panel's width and fold
// are, so it survives the page being reopened.

export function mountThread({ pageId, entriesEl, reqs, statusOf, summary, input }) {
  const closedKey = `av-closed:${pageId}`;
  const openedKey = `av-opened:${pageId}`;
  const keptIds = (key) => {
    try {
      const held = JSON.parse(localStorage.getItem(key));
      return new Set(Array.isArray(held) ? held.filter((id) => typeof id === "string") : []);
    } catch { return new Set(); }
  };
  const closed = keptIds(closedKey);
  const reopened = keptIds(openedKey);
  const keepIds = (key, ids) => {
    try { localStorage.setItem(key, JSON.stringify([...ids])); } catch { /* no store: the page keeps its choice */ }
  };
  // A done request closes where it sits, unless the reader reopened it. A failure or an interruption
  // stays open: it is what the reader has to see. Both can still be resolved by hand.
  const resolved = (id) => closed.has(id) || (statusOf(id) === "done" && !reopened.has(id));

  // The line above the form says which entry the next message answers, and Send reads the id here.
  const replyLine = document.createElement("div");
  replyLine.id = "av-reply-to";
  replyLine.hidden = true;
  // No display here: an inline one would beat [hidden]. setReplyTo adds flex only while shown.
  replyLine.style.cssText = "gap: 6px; align-items: center; padding: 6px 8px 0; font-size: 12px; color: var(--ink2);";
  const replyAbout = document.createElement("span");
  replyAbout.style.cssText = "flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;";
  const replyCancel = document.createElement("button");
  replyCancel.type = "button";
  replyCancel.className = "av-button";
  replyCancel.textContent = "Cancel";
  replyCancel.addEventListener("click", () => setReplyTo(null));
  replyLine.append(replyAbout, replyCancel);
  const form = document.querySelector("#av-form");
  form.parentNode.insertBefore(replyLine, form);
  const placeholder = input.placeholder;
  let replyTarget = null;
  function setReplyTo(id) {
    replyTarget = id;
    replyLine.hidden = id === null;
    replyLine.style.display = id === null ? "" : "flex";
    if (id === null) {
      replyAbout.textContent = "";
      input.placeholder = placeholder;
      return;
    }
    const about = summary(reqs.get(id));
    replyAbout.textContent = `Replying to ${about ? `"${about}"` : "your message"}`;
    input.placeholder = "Reply…";
    input.focus();
  }

  // What a closed thread shows: its words and the phases that answered it are folded away, and the
  // button offers Reopen. Read from the panel, so a replay that redraws the entries needs no book of them.
  function state() {
    for (const div of entriesEl.querySelectorAll("[data-req-entry]")) {
      const id = div.dataset.reqEntry;
      const done = resolved(id);
      div.querySelector(".av-text").hidden = done;
      const toggle = div.querySelector(".av-toggle");
      toggle.textContent = done ? "Reopen" : "Resolve";
      const about = summary(reqs.get(id) || {});
      toggle.setAttribute("aria-label", `${done ? "Reopen" : "Resolve"} ${about ? `the thread on "${about}"` : "the thread"}`);
    }
    // A phase is folded only with every request it names: one reopened brings it back.
    for (const div of entriesEl.querySelectorAll("[data-phase-for]")) {
      const ids = div.dataset.phaseFor.split(" ").filter(Boolean);
      div.hidden = ids.length > 0 && ids.every(resolved);
    }
  }

  function closeOrReopen(id) {
    if (resolved(id)) { closed.delete(id); reopened.add(id); }
    else { closed.add(id); reopened.delete(id); }
    keepIds(closedKey, closed);
    keepIds(openedKey, reopened);
    state();
  }

  return {
    entry(div, e) {
      const actions = document.createElement("div");
      actions.style.cssText = "display: flex; gap: 6px; margin-top: 4px;";
      const reply = document.createElement("button");
      reply.type = "button";
      reply.className = "av-button";
      reply.textContent = "Reply";
      reply.addEventListener("click", () => setReplyTo(e.id));
      const toggle = document.createElement("button");
      toggle.type = "button";
      toggle.className = "av-button av-toggle";
      toggle.addEventListener("click", () => closeOrReopen(e.id));
      actions.append(reply, toggle);
      div.append(actions);
    },
    // What answers this phase, so a thread's state folds it with the requests it names.
    phase(div, e) {
      div.dataset.phaseFor = (e.ids || []).join(" ");
    },
    state,
    answers: () => replyTarget,
    filed(target) {
      // Filed: the reply is in the thread, and the next message is not about that entry unless it is asked to be.
      if (replyTarget === target) setReplyTo(null);
    },
  };
}
