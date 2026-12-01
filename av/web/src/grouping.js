// The grouping the browser keeps between visits, under `av-board-group` in the board origin's
// localStorage: read once as the module loads, applied when the address named no grouping, and
// saved on a press. An address that names a grouping wins, and is never saved: a link shows the
// grouping its sender saw and changes nothing of what the receiver's browser keeps.
import { useEffect } from "react";
import { setGroup } from "./state/store.js";
import { decode } from "./state/url.js";

const KEY = "av-board-group";
const GROUPS = ["none", "epic"];

// Asked once, at load and before the frame writes the address — its own write always names a
// grouping. `decode` answers a `group` key only for an address that names one.
const NAMED = Object.hasOwn(decode(location.hash.slice(1)), "group");

/** Keep the grouping a group switch was just pressed to. A storage that cannot be written forgets it. */
export function saveGroup(group) {
  try {
    localStorage.setItem(KEY, group);
  } catch {
    // The pick is simply not kept; the board still switches.
  }
}

/**
 * One of App's effects: applies the kept pick once, at load, when the address named no grouping.
 * A kept value that is neither grouping is ignored — the store's default stands — and so is a
 * storage that cannot be read.
 */
export function useGrouping(state, dispatch) {
  useEffect(() => {
    if (NAMED) return;
    let pick;
    try {
      pick = localStorage.getItem(KEY);
    } catch {
      return;
    }
    if (GROUPS.includes(pick)) dispatch(setGroup(pick));
  }, [dispatch]);
}
