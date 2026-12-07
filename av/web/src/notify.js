// The board's alerts: the Needs you count in the tab's title, the one desktop notification a new
// permission request or a task that newly enters Needs you raises, and the owner's choice, kept in
// localStorage. App runs `useAlerts` on every render as one of EFFECTS; it draws nothing itself.
import { useEffect, useRef, useState } from "react";
import { keep, kept } from "./state/kept.js";
import { needsYou, waitsOnOwner } from "./state/selectors.js";
import { dismissNotice, openDrawer, setAlerts, taskOf } from "./state/store.js";

// The owner's switch in localStorage: "false" says off; anything else, the default, is on.
const KEY = "av-board-alerts";
// How long an alert waits. A task that stops needing the owner inside the wait — the request
// answered, the turn the pickup plan continues by itself — raises no notification.
const WAIT_MS = 2000;
const TITLE = "Board";

/** The browser's say on notifications: "granted", "denied" or "default"; null where it has no API. */
const permissionOf = () => (typeof Notification === "undefined" ? null : Notification.permission);
const granted = () => permissionOf() === "granted";

/** Read the owner's alert switch from localStorage: only "false" turns it off. */
export const readAlerts = () => kept(KEY, (raw) => raw !== "false", true);

/** One of App's effects: the alerts, run on every render with the store's state and dispatch. */
export function useAlerts(state, dispatch) {
  // The browser's permission can change while the page is open: an owner who allows the site
  // again in the browser's settings makes the queued alerts live without a reload. The effect
  // below reads the permission itself, so this only makes it run again when the answer may have
  // changed.
  const [heard, setHeard] = useState(0);
  useEffect(() => {
    const read = () => setHeard((n) => n + 1);
    window.addEventListener("focus", read);
    document.addEventListener("visibilitychange", read);
    return () => {
      window.removeEventListener("focus", read);
      document.removeEventListener("visibilitychange", read);
    };
  }, []);

  useEffect(() => {
    keep(KEY, String(state.alerts));
  }, [state.alerts]);

  // The choice another open tab wrote reaches this one through the storage event: a switch off in
  // one tab stops the alerts in every tab on this origin.
  useEffect(() => {
    const hear = (event) => {
      if (event.key === KEY) dispatch(setAlerts(event.newValue !== "false"));
    };
    window.addEventListener("storage", hear);
    return () => window.removeEventListener("storage", hear);
  }, [dispatch]);

  // The count in the tab's title, of the whole board whatever a filter shows.
  const count = needsYou(state.tasks);
  useEffect(() => {
    document.title = count ? `(${count}) ${TITLE}` : TITLE;
  }, [count]);

  // The newest state, for the timer and the click, which fire after this render's is stale.
  const latest = useRef(state);
  latest.current = state;
  // uid -> {timer, requestId}: an alert waiting out its wait; a null requestId stands for the wait's.
  const pending = useRef(new Map());
  // uid -> {notification, requestId}: a notification shown and still open, keyed the same way.
  const shown = useRef(new Map());
  // The uids of the tasks waiting on the owner at the last reconcile; null until the first one ran,
  // so a task that was already waiting at load is no news.
  const was = useRef(null);

  useEffect(() => {
    const held = pending.current;
    const open = shown.current;
    return () => {
      for (const p of held.values()) clearTimeout(p.timer);
      for (const up of open.values()) up.notification.close();
      held.clear();
      open.clear();
    };
  }, []);

  useEffect(() => {
    // Whether `uid` still waits on the owner, in the way `requestId` records: a null one checks the
    // wait, a set one the request it was armed on.
    const waits = (uid, requestId) => {
      const task = taskOf(latest.current, uid);
      return requestId == null ? waitsOnOwner(task ?? {}) : task?.request?.id === requestId;
    };

    const arm = (uid, requestId) => {
      const timer = setTimeout(() => {
        pending.current.delete(uid);
        if (!waits(uid, requestId)) return;
        const task = taskOf(latest.current, uid);
        if (!task) return;
        const notification = new Notification(`${task.id}: ${task.title}`, {
          body: task.request?.wants?.replace("wants to", "asks to") || task.label || "",
          tag: uid,
        });
        notification.onclick = () => {
          window.focus();
          const now = taskOf(latest.current, uid);
          dispatch(openDrawer(uid, now?.request ? "permission" : "reply"));
        };
        shown.current.set(uid, { notification, requestId: task.request?.id ?? null });
      }, WAIT_MS);
      pending.current.set(uid, { timer, requestId });
    };

    const waiting = new Set(state.tasks.filter(waitsOnOwner).map((t) => t.uid));

    if (!(state.alerts && granted())) {
      // Off or not allowed: the queued notices go silently, and nothing armed or open stays so.
      for (const notice of state.notices) dispatch(dismissNotice(notice));
      for (const held of pending.current.values()) clearTimeout(held.timer);
      pending.current.clear();
      for (const up of shown.current.values()) up.notification.close();
      shown.current.clear();
      // The baseline waits for the first snapshot here too, or a grant before it lands would count
      // the load's waiting tasks as news.
      if (state.repos.length) was.current = waiting;
      return;
    }

    // Replace a superseded request alert. A pending wait alert already reads the latest task.
    for (const notice of state.notices) {
      const { uid, requestId } = notice;
      if (waits(uid, requestId)) {
        const held = pending.current.get(uid);
        const open = shown.current.get(uid);
        const alreadyArmed = held && (held.requestId === requestId || (held.requestId == null && waits(uid, null)));
        if (!alreadyArmed && open?.requestId !== requestId) {
          if (held) clearTimeout(held.timer);
          if (open) {
            open.notification.close();
            shown.current.delete(uid);
          }
          arm(uid, requestId);
        }
      }
      dispatch(dismissNotice(notice));
    }

    // An alert still pending for a task that stopped waiting inside the wait is dropped.
    for (const [uid, held] of pending.current) {
      if (!waits(uid, held.requestId)) {
        clearTimeout(held.timer);
        pending.current.delete(uid);
      }
    }
    // A notification still open for a task that stopped waiting is closed.
    for (const [uid, up] of shown.current) {
      if (!waits(uid, up.requestId)) {
        up.notification.close();
        shown.current.delete(uid);
      }
    }
    // A task that newly waits since the last reconcile alerts, unless its uid does already. The
    // baseline is the waiting set as the snapshot first drew it: before it arrives there is no last
    // reconcile, so nothing armed can count the load's own entries as news.
    const seen = was.current;
    if (state.repos.length) was.current = waiting;
    if (seen) {
      for (const uid of waiting) {
        if (!seen.has(uid) && !pending.current.has(uid) && !shown.current.has(uid)) arm(uid, null);
      }
    }
  }, [state.alerts, heard, state.notices, state.tasks, state.repos, dispatch]);
}
