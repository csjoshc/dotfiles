# State and control

Rules for code that shares state across processes, threads, clients or restarts, or borrows something the user owns, such as focus, a terminal, a lock or the working directory.
Breaking them shows up as desync and staleness: a stale flag, a resize that bounces back, focus that jumps.
They govern the Orchestration and Shared state over time rows of `standards/FACETS.md`.

1. **One owner per piece of state.**
   Everyone else reads it from the owner or asks the owner to change it.
   A cache names its source and what invalidates it; a second writable copy is a bug waiting for a restart.
2. **Reconcile from the source, not from events.**
   An event means "look now"; each pass compares desired with actual state read from the owner and closes the gap.
   Memory of what was already handled (a seen set, a once-only flag) dies with its process, so a restart must recompute it, not skip.
3. **Name the identity namespace.**
   An id is valid only where it was issued; a restart or reattach can reissue it.
   Pass the owner's id across a boundary, and key per-object memory by an id that survives the restart or accept that it resets.
4. **Borrow and return in one scope.**
   Restore what you took before any wait you do not need it for, and on every exit path (`finally`, `defer`, `trap`).
   Keep the borrowed window as short as the work that needs it.
5. **Bound every wait and test the condition itself.**
   A poll has a deadline and checks the observed condition on data it captured.
   The exit status of a pipe, the reader closing early, or a timeout is not the condition.
6. **One side owns the next step.**
   After starting async work, either wait for its completion signal or stop touching what it now owns; never both act.
   A child task does not outlive the scope that started it.
7. **Make effects idempotent.**
   Applying a set or clear twice must leave the same state, so reconcile passes and retries cannot stack effects.
