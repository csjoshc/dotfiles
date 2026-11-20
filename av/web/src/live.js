// The board's live events: one EventSource on the page's /events, each event dispatched as the
// store's action of the same name. The browser connects again by itself after a drop, and the server
// opens every connection with a `snapshot`, so a reconnect catches up with nothing more here.
import { base } from "./api.js";
import { activity, agent, permission, removed, repo, snapshot, task } from "./state/store.js";

// The server's event names (views.EVENTS), each the store's action that takes its payload.
const EVENTS = { snapshot, task, agent, permission, removed, repo, activity };

/**
 * Open the stream. `dispatch` is handed each event's action, and `connected` is told true each time
 * the stream opens and false each time it drops. Answers the function that closes the stream.
 * @param {(action: object) => void} dispatch
 * @param {(up: boolean) => void} connected
 */
export function listen(dispatch, connected) {
  const source = new EventSource(`${base}/events`);
  for (const [name, action] of Object.entries(EVENTS)) {
    source.addEventListener(name, (event) => dispatch(action(JSON.parse(event.data))));
  }
  source.addEventListener("open", () => connected(true));
  source.addEventListener("error", () => connected(false));
  return () => source.close();
}
