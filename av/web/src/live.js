// The board's live events: one EventSource on the page's /events, each event dispatched as the
// store's action of the same name. The browser connects again by itself after a drop, and the server
// opens every connection with a `snapshot`, so a reconnect catches up with nothing more here.
import { base } from "./api.js";
import { activity, agent, epics, permission, removed, repo, restart, snapshot, task } from "./state/store.js";

// The server's event names (views.EVENTS), each the store's action that takes its payload.
const EVENTS = { snapshot, task, agent, permission, removed, repo, activity, epics, restart };

/**
 * Open the stream. `dispatch` is handed each event's action, and `connected` is told true each time
 * the stream opens and false each time it drops. Answers the function that closes the stream.
 * @param {(action: object) => void} dispatch
 * @param {(up: boolean) => void} connected
 */
export function listen(dispatch, connected) {
  let source = null;
  const open = () => {
    source = new EventSource(`${base}/events`);
    for (const [name, action] of Object.entries(EVENTS)) {
      source.addEventListener(name, (event) => {
        let data;
        try {
          data = JSON.parse(event.data);
        } catch {
          return;
        }
        dispatch(action(data));
      });
    }
    source.addEventListener("open", () => connected(true));
    source.addEventListener("error", () => connected(false));
  };
  open();
  // An open stream can sit quiet through a dropped network, so the browser's own word for it is
  // heard too: offline drops the marker at once, and online opens a fresh stream — which the
  // server opens with a snapshot — instead of waiting for the old one to error.
  const offline = () => connected(false);
  const online = () => {
    source.close();
    open();
  };
  window.addEventListener("offline", offline);
  window.addEventListener("online", online);
  return () => {
    window.removeEventListener("offline", offline);
    window.removeEventListener("online", online);
    source.close();
  };
}
