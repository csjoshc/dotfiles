// The ids the board's parts are named by: drawn by one component and looked up by another, a key
// handler, an aria-describedby or the address. One place, so a rename is one edit and two parts of
// a page cannot disagree about a name.

/** A task's card, as a card, a summary anchor or a dialog's way back names it. */
export const cardId = (short) => `card-${short}`;
/** One part of a task's card, such as `-pr`, `-relation` or `-action-<verb>`. */
export const cardPart = (short, part) => `${cardId(short)}-${part}`;

/** The drawer's root id: its short id, with anything that is not a word or a dash taken out. */
export const drawerRoot = (short) => `drawer-${String(short ?? "task").replace(/[^\w-]/g, "-")}`;
/** One part of the drawer, from the root its sections share. */
export const drawerPart = (root, part) => `${root}-${part}`;

/** A dialog and its parts: the name alone is the dialog itself. */
export const confirmId = (name, part = "") => (part ? `confirm-${name}-${part}` : `confirm-${name}`);
