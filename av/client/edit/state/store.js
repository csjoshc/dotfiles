// The store: the four slices composed into the client's one state, and `invariants` checked
// after every action. It holds no rule of its own for any action: it hands each slice's
// reducer the whole state as it was, and no slice sees another's next value. The Redux
// pattern in plain modules — the `redux` package is not used, there is no build to bundle
// it. Pure: no DOM, and no import but the four slices.
//
// The reducers' answers are kept as they come back: a box in `saving` carries the text its
// save was asked on under a key of its own, outside its seven, so the state is never copied
// through JSON or `structuredClone`, which would drop it. `invariants` reads the box's seven
// keys alone.

import * as file from "./file.js";
import * as mode from "./mode.js";
import * as block from "./block.js";
import * as notice from "./notice.js";

export const slices = [file, mode, block, notice];

export const initial = {
  file: file.initial,
  mode: mode.initial,
  block: block.initial,
  notice: notice.initial,
};

// Every slice's reducer is handed the same `state` and `action`. A new object of the four
// next values when one of them is another object, the very `state` when none is — so an
// action no slice knows returns the same state object.
export function reducer(state, action) {
  let changed = false;
  const next = {};
  for (const slice of slices) {
    next[slice.name] = slice.reducer(state, action);
    changed = changed || next[slice.name] !== state[slice.name];
  }
  return changed ? next : state;
}

// The five rules of the state section, checked after every action. Nothing returned while
// they hold; a broken one throws an Error that says in words which rule broke. Rule 5's
// "set" means not null.
export function invariants(state) {
  if (state.file.editable === true && state.file.rev !== state.file.drawn) {
    throw new Error("invariant 1: the file is editable while its revision is not the one the page drew");
  }
  if (state.mode.name === "edit" && state.file.editable !== true) {
    throw new Error("invariant 2: Edit is on for a file that is not editable");
  }
  const box = state.block;
  if (box === null) return;
  if (box.phase === "open" && box.was !== file.textAt(state, box.lines)) {
    throw new Error("invariant 3: an open box's old text is not the file's text at its lines");
  }
  if (box.phase === "saving" && box.draft === box.was) {
    throw new Error("invariant 4: a saving box's draft is the old text it was asked to change");
  }
  if ((box.disk !== null) !== (box.phase === "stale") || (box.from !== null) !== (box.phase === "asking")) {
    throw new Error("invariant 5: the text on disk is set outside stale, or the asking phase outside asking");
  }
}

// One store. `dispatch` reduces and hands the result to `invariants`: a throw drops the
// action and the state stays; else the result is the state, and when it is another object
// every listener is called before `dispatch` returns. A listener may call `dispatch`.
// `subscribe` adds a listener and answers a function that removes it. `actions` holds every
// creator of the four slices. `reduce` and `first` are for the tests; the page calls
// `createStore()` with none.
export function createStore(reduce = reducer, first = initial) {
  let state = first;
  const listeners = new Set();
  return {
    getState: () => state,
    dispatch(action) {
      const next = reduce(state, action);
      invariants(next);
      if (next !== state) {
        state = next;
        for (const listener of [...listeners]) listener();
      }
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    actions: { ...file.actions, ...mode.actions, ...block.actions, ...notice.actions },
  };
}
