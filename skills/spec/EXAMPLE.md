# Examples

These examples show the level of detail, not a required format.

## Command-line feature

**Request:** Add a `--dry-run` option to an existing file organizer.

**Brief:** Show the moves that would occur without changing files.
Use the existing output and error conventions.
Test the reported moves and confirm the input files remain unchanged.

## Small refactor

**Request:** Consolidate duplicate filename normalization without changing output.

**Brief:** Reuse one private helper in both callers and preserve their public interfaces.
Run the existing tests and check empty, whitespace, and mixed-case inputs against the current behavior.

## Async workflow

**Request:** Show results for the selected item in a dialog.

**Brief:** The dialog displays only results for its current selection.
Closing or selecting another item invalidates the previous request.
Show loading and failure states for the current request.
Test two requests that finish in reverse order and a response that arrives after closing the dialog.

## Pipeline handoff

When `/todo` requests tickets, use the [ticket contract](../shared/TICKET_CONTRACT.md).
Keep the behavior, its checks, and required consumer changes together.
