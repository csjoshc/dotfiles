// The open task, beside the board. The nine parts in order — head, actions, permission, description,
// ticket, fields, activity, history, reply — with the four that are components of their own mounted
// in theirs, and task.json fetched once for the task and handed to the store. Reply is the drawer's
// footer, outside the region the parts scroll in, so it stays at the bottom of the drawer while they
// scroll. The drawer reads like a page and is not a modal: the board beside it stays usable, Esc
// closes it, and the arrows step it through the tasks the view's order shows. It follows the task's
// live changes; one that leaves the board closes it with a notice.
import { useCallback, useEffect, useRef, useState } from "react";
import { runAction } from "../actions.js";
import * as api from "../api.js";
import { MOVES, SEND_CHORD, shells, stepFrom, typing } from "../keys.js";
import { elementOf } from "../state/selectors.js";
import { drawerPart, drawerRoot } from "../ids.js";
import { closeDrawer, detail, openDrawer, select, settled, taskOf } from "../state/store.js";
import { ActionBar } from "./ActionBar.jsx";
import { ActivityFeed, feedEntries } from "./ActivityFeed.jsx";
import { DrawerFields } from "./DrawerFields.jsx";
import { DrawerHead, MissingDrawerHead } from "./DrawerHead.jsx";
import { DrawerDescription, DrawerEmpties, DrawerHistory, DrawerTicket } from "./DrawerParts.jsx";
import { DeniedNotice, PermissionCard } from "./PermissionCard.jsx";
import { ReplyBox, useQuietReply } from "./ReplyBox.jsx";
import "./Drawer.css";

// task.json carries what no live event does (description, ticket, history), and every event for the
// open task swaps its view. Reading on each one re-POSTs on chatter, so a burst reads once after it
// settles; a switch to another task reads at once.
const DETAIL_QUIET = 150;

// How long a hand-off has stood, as the chip says it: minutes under an hour, then hours, then days.
function ageWords(seconds) {
  if (seconds == null) return "for a while";
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `for ${Math.floor(seconds / 60)} min`;
  if (seconds < 86400) return `for ${Math.floor(seconds / 3600)} h`;
  return `for ${Math.floor(seconds / 86400)} d`;
}

/**
 * The hand-off a task carries: how long its command has stood, the channel its replies travel by
 * with how many are held on it, and Reclaim once the command may be lost.
 */
function HandedChip({ task, root }) {
  const hand = task.handoff;
  if (!hand) return null;
  return (
    <div id={`${root}-handoff`} className="drawer-handoff">
      <span className="drawer-chip" data-aged={hand.aged || undefined}>
        Handed to a terminal {ageWords(hand.age)}
        {hand.channel && hand.held != null ? ` · Replies by ${hand.channel}: ${hand.held} held` : ""}
      </span>
      {hand.aged && (
        <button
          type="button"
          id={`${root}-reclaim`}
          className="av-button"
          onClick={() => runAction(task, "take_back")}
        >
          Reclaim
        </button>
      )}
    </div>
  );
}

// The open permission request, and the one this turn denied unshown beside it.
function PermissionSection({ root, task, ...part }) {
  return (
    <section id={`${root}-permission`} aria-live="polite">
      {task.request && <PermissionCard key={task.uid} state={part.state} dispatch={part.dispatch} task={task} chord={part.chord} />}
      {task.denied && <DeniedNotice task={task} />}
    </section>
  );
}

/** Fetch task.json for the open task, aborting superseded reads and reporting failure for Retry. */
function useTaskDetail(task, uid, dispatch) {
  const [failed, setFailed] = useState(false);
  const abortDetail = useRef(null);
  const run = useRef(0);
  const fetchDetail = useCallback(() => {
    if (!task) return;
    abortDetail.current?.abort();
    const controller = new AbortController();
    abortDetail.current = controller;
    const at = ++run.current;
    api.task(task, { signal: controller.signal }).then(
      (json) => {
        if (run.current === at) dispatch(detail(uid, json));
      },
      () => {
        if (run.current === at && !controller.signal.aborted) setFailed(true);
      },
    );
  }, [task, uid, dispatch]);
  const shown = useRef(null);
  useEffect(() => {
    setFailed(false);
    const switched = shown.current !== uid;
    shown.current = uid;
    const timer = switched ? null : setTimeout(fetchDetail, DETAIL_QUIET);
    if (switched) fetchDetail();
    return () => {
      clearTimeout(timer);
      // The read still out is the view this effect saw; a newer event starts its own.
      run.current++;
      abortDetail.current?.abort();
    };
  }, [fetchDetail, uid]);
  return { failed, fetchDetail };
}

/** Whether a press is not the drawer's: a dialog is open, or the shell (an Esc that left comment
 * mode) or a field took it. */
const notForBoard = (event, state) =>
  Boolean(state.dialog) || shells(event) || Boolean(typing(event.target));

/** Esc closes the drawer; arrows / j / k step through the current view's order. */
function useDrawerKeys(state, dispatch, tasks, now, uid) {
  const latest = useRef({ state, dispatch, tasks, now, uid });
  latest.current = { state, dispatch, tasks, now, uid };
  useEffect(() => {
    const pressed = (event) => {
      const { state: s, dispatch: send, tasks: list, now: at, uid: current } = latest.current;
      // A press another handler took (the feed's arrow patrol) or the shell or a field owns is not the drawer's.
      if (event.defaultPrevented || notForBoard(event, s)) return;
      if (event.key === "Escape") {
        send(closeDrawer());
        return;
      }
      const step = MOVES[event.key];
      // A move is the plain key alone: a modified press is the browser's, not the drawer's.
      if (!step || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
      const next = stepFrom(s, list, at, current, step);
      if (next === undefined) return;
      event.preventDefault();
      send(select(next));
      send(openDrawer(next));
    };
    document.addEventListener("keydown", pressed);
    return () => document.removeEventListener("keydown", pressed);
  }, []);
}

/** Reset the scrolling parts to the top: they scroll inside the aside, so scrolling the aside (the old scroller) into view resets nothing. */
function scrollPartsToTop(box) {
  const scroller = box.current?.querySelector(".drawer-scroll");
  if (scroller) scroller.scrollTop = 0;
  else box.current?.scrollIntoView();
}

/** Manage focus entry, opener restoration, removal detection on unmount, and part scroll. */
function useDrawerFocus(box, state, dispatch, tasks, task, now, uid, root) {
  const inside = useRef(false);
  const opener = useRef(null);
  const last = useRef({ uid, name: "", element: "" });
  const drawn = Boolean(task) || state.repos.length > 0;

  useEffect(() => {
    if (!box.current) return;
    if (opener.current === null && !box.current.contains(document.activeElement)) {
      opener.current = document.activeElement === document.body ? null : document.activeElement;
    }
    box.current.focus();
  }, [box, uid, drawn]);

  useEffect(() => {
    if (!box.current?.contains(document.activeElement)) {
      opener.current = document.activeElement === document.body ? null : document.activeElement;
    }
    last.current = { uid, name: task?.title || task?.id || uid, element: elementOf(state, tasks, task, now) };
  });

  useEffect(
    () => () => {
      const { uid: gone, name, element } = last.current;
      if (element && !document.getElementById(element)) {
        api.board().then(
          ({ tasks: held }) => {
            if (!held.some((view) => view.uid === gone)) {
              dispatch(settled(gone, "removed", `${name} was removed from the board`, false));
            }
          },
          () => {},
        );
      }
      if (inside.current) {
        (document.getElementById(element) ?? opener.current)?.focus?.();
      }
    },
    [dispatch],
  );

  useEffect(() => {
    const part = state.drawer.part && document.getElementById(drawerPart(root, state.drawer.part));
    if (part) part.scrollIntoView();
    else scrollPartsToTop(box);
  }, [box, root, state.drawer]);

  return {
    onFocus: () => {
      inside.current = true;
    },
    onBlur: (event) => {
      inside.current = box.current?.contains(event.relatedTarget) ?? false;
    },
  };
}

export function Drawer({ state, dispatch, tasks, now }) {
  const uid = state.drawer.uid;
  const task = taskOf(state, uid);
  const data = state.detail;
  const [doc, setDoc] = useState("");
  const box = useRef(null);
  const root = drawerRoot(task?.short ?? uid.split("/").pop());

  const { failed, fetchDetail } = useTaskDetail(task, uid, dispatch);
  useEffect(() => setDoc(""), [uid, task]);
  useDrawerKeys(state, dispatch, tasks, now, uid);
  const focus = useDrawerFocus(box, state, dispatch, tasks, task, now, uid, root);

  const quietReply = useQuietReply(task);
  const close = () => dispatch(closeDrawer());
  // One task write for the drawer's forms: the write service's answer, in the shape they read.
  const write = async (body) => {
    const answer = await api.post("/task", { task, ...body });
    return { done: answer?.ok ?? answer?.done ?? false, said: answer?.said || "" };
  };
  if (!task) {
    if (!state.repos.length) return null;
    return (
      <aside id={root} className="drawer" role="complementary" aria-label={`Task ${uid}`} ref={box} tabIndex={-1} {...focus}>
        <MissingDrawerHead root={root} uid={uid} onClose={close} />
      </aside>
    );
  }

  const openDoc = () => {
    api.post("/ticket", { task }).then((answer) => {
      if (answer?.url) window.open(answer.url, "_blank", "noopener");
      else setDoc(answer?.said || "The ticket could not be opened");
    });
  };
  // A link a rendered document carries opens in a tab of its own, never in place of the board.
  const follow = (event) => {
    const link = event.target.closest?.("a[href]");
    if (!link || !box.current.contains(link)) return;
    event.preventDefault();
    window.open(link.href, "_blank", "noopener");
  };

  const part = { state, dispatch, task, chord: SEND_CHORD };
  const draft = task.pr?.state === "draft";
  const quiet = {
    description: Boolean(data) && !data.description_html && !data.notes_html,
    activity: Boolean(data) && feedEntries(state, task).length === 0,
    reply: Boolean(data) && quietReply,
    history: Boolean(data) && !data.history?.length,
  };

  return (
    <aside id={root} className="drawer" role="complementary" aria-label={`Task ${task.id}`} ref={box} tabIndex={-1} onClick={follow} {...focus}>
      <div className="drawer-scroll">
        <DrawerHead root={root} task={task} draft={draft} onClose={close} />
        <HandedChip task={task} root={root} />
        <section id={`${root}-actions`} className="drawer-actions">
          <ActionBar {...part} />
        </section>
        <PermissionSection {...part} root={root} />
        {!quiet.description && <DrawerDescription root={root} data={data} failed={failed} onRetry={fetchDetail} />}
        {(data ? Boolean(data.ticket) : task.ticket) && (
          <DrawerTicket root={root} data={data} failed={failed} doc={doc} onOpenDoc={openDoc} onRetry={fetchDetail} />
        )}
        <DrawerFields root={root} state={state} dispatch={dispatch} task={task} data={data} draft={draft} write={write} />
        {!quiet.activity && (
          <section id={`${root}-activity`} className="drawer-part">
            <h3 className="drawer-name">Activity</h3>
            <ActivityFeed {...part} />
          </section>
        )}
        {!quiet.history && <DrawerHistory root={root} data={data} failed={failed} onRetry={fetchDetail} />}
        <DrawerEmpties root={root} quiet={quiet} part={part} />
      </div>
      {!quiet.reply && (
        <section id={`${root}-reply`} className="drawer-part drawer-reply-footer">
          <h3 className="drawer-name">Reply</h3>
          <ReplyBox {...part} />
        </section>
      )}
    </aside>
  );
}
