// Milliseconds a request or a dialog's content is shown before its answers take a press: a click or
// an Enter on its way to something else must answer nothing. PermissionCard and ConfirmDialog hold
// their buttons this long; the board's test hook says it, so the browser tests read the same number.
export const GUARD = 600;
