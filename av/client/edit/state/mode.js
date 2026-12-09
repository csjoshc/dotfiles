// The `mode` slice: one of "none", "comment" and "edit". Edit is chosen and kept off a file the
// page may not edit; Comment is the shell's and the store only mirrors it — to end it the client
// sends `av:edit`. A slice is `name`, `initial`, `actions` and `reducer(state, action)`; the
// reducer is handed the whole state as it was and answers this slice's next value, the very
// object it was handed when nothing changes.
// Pure: no DOM, no imports.

export const name = "mode";

export const initial = { name: "none" };

export const actions = {
  modeChosen(on) {
    return { type: "modeChosen", on };
  },
  modeMirrored(on) {
    return { type: "modeMirrored", on };
  },
};

export function reducer(state, action) {
  switch (action.type) {
    case "modeChosen":
      if (action.on === true) {
        return state.file.editable === true && state.mode.name !== "edit" ? { name: "edit" } : state.mode;
      }
      return state.mode.name === "edit" ? { name: "none" } : state.mode;
    case "modeMirrored":
      if (action.on === true) return state.mode.name === "comment" ? state.mode : { name: "comment" };
      // Edit stays on when the shell answers `av:edit`: the mirror only ends Comment.
      return state.mode.name === "comment" ? { name: "none" } : state.mode;
    case "fileArrived": {
      // The slice sees the arrival before the file slice's new value exists, so it applies the
      // three conditions of `file.editable` to the action itself.
      const taken = action.rev !== state.file.rev;
      // Blank text is editable now: an empty file takes its first block (file.js says so).
      const editable =
        action.editable === true &&
        action.rev === action.drawn &&
        typeof action.text === "string";
      return state.mode.name === "edit" && taken && !editable ? { name: "none" } : state.mode;
    }
    case "restored":
      // A stored Comment is not restored: the shell opens every page with Comment off, and the
      // store mirrors it, never decides it.
      return typeof action.mode === "object" && action.mode !== null && action.mode.name === "edit" &&
          state.file.editable === true
        ? { name: "edit" }
        : state.mode;
    default:
      return state.mode;
  }
}
