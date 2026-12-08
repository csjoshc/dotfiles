// Reply drafts kept between visits in the board origin's localStorage. The key is the task's uid,
// which the board states is what is unique: a bead id repeats across repos, and one origin's
// storage is shared by every board it serves. A sent draft is removed, never stored empty, and a
// storage that refuses reads or writes costs only the draft it could not keep.
import { drop, keep, kept } from "./kept.js";

const key = (uid) => `av-reply:${uid}`;

/** The kept draft for `uid`, or "" when none is stored. */
export const readDraft = (uid) => kept(key(uid), (raw) => raw, "");

/** Keep `text` as `uid`'s draft. */
export const saveDraft = (uid, text) => keep(key(uid), text);

/** Forget `uid`'s draft: the reply landed, or there is none left to bring back. */
export const forgetDraft = (uid) => drop(key(uid));
