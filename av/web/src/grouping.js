// The grouping the browser keeps between visits, under `av-board-group` in the board origin's
// localStorage: seeded into the initial state when the address named no grouping, and saved on a
// press. An address that names a grouping wins, and is never saved: a link shows the grouping its
// sender saw and changes nothing of what the receiver's browser keeps.
import { keep, kept } from "./state/kept.js";
import { GROUPS } from "./state/url.js";

const KEY = "av-board-group";

/** Read the kept grouping from localStorage, or `undefined` when absent or unknown. */
export const readGroup = () => kept(KEY, (raw) => (GROUPS.includes(raw) ? raw : undefined), undefined);

/** Keep the grouping a group switch was just pressed to. A storage that cannot be written forgets it. */
export const saveGroup = (group) => keep(KEY, group);
