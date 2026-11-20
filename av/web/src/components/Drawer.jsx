// The open task, beside the board. A stub: the nine parts in order, the four that are components
// of their own mounted in theirs, and task.json fetched once for the task and handed to the store.
import { useEffect } from "react";
import * as api from "../api.js";
import { detail, taskOf } from "../state/store.js";
import { ActionBar } from "./ActionBar.jsx";
import { ActivityFeed } from "./ActivityFeed.jsx";
import { PermissionCard } from "./PermissionCard.jsx";
import { ReplyBox } from "./ReplyBox.jsx";

export function Drawer({ state, dispatch }) {
  const task = taskOf(state, state.drawer.uid);
  const uid = task?.uid;
  // Once for a task, when its view is there: the address can name a task before the board has
  // loaded, and a live change of the view fetches nothing again.
  useEffect(() => {
    if (!uid) return;
    // The store drops an answer that comes after the drawer moved on. One that fails shows nothing here.
    api.task(task).then((json) => dispatch(detail(uid, json)), () => {});
  }, [uid, dispatch]);
  if (!task) return null;

  const root = `drawer-${task.short}`;
  const part = { state, dispatch, task };
  return (
    <aside id={root} aria-label={`Task ${task.id}`}>
      <section id={`${root}-head`}>
        {task.id} {task.title}
      </section>
      <section id={`${root}-actions`}>
        <ActionBar {...part} />
      </section>
      <section id={`${root}-permission`}>{task.request && <PermissionCard {...part} />}</section>
      <section id={`${root}-description`} />
      <section id={`${root}-ticket`} />
      <section id={`${root}-fields`} />
      <section id={`${root}-activity`}>
        <ActivityFeed {...part} />
      </section>
      <section id={`${root}-reply`}>
        <ReplyBox {...part} />
      </section>
      <section id={`${root}-history`} />
    </aside>
  );
}
