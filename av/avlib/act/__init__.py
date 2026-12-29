"""What the av server writes: the actions of a board's tasks, the one `bd` call each fix in Needs
attention runs, and the merge of a pull request a task tracks.

Every write the server makes goes through this module (and the `runs` and `supervisor` modules it calls), and
the routes package only routes and checks who asks. A press names a verb and a bead id the project's tracker
holds, and nothing else a page wrote reaches a call: a Start may name a harness of acp's table, which is
checked against it, a Trust and start the folder the panel showed, and an Allow or a Deny the permission
request the card showed, each compared and never run. Two presses carry text the user typed in av's panel,
and they alone, a Reply and a New task: messages.py says how each reaches a call.

A task's actions (`landing.ACTIONS`) run only in the states that offer them: before anything runs, the task's
state is read as the board computes it (board.collect, then board.task_state and board.actions), and a
press the state does not offer is refused with the state named, so a stale page runs nothing.

- Start and Trust and start set the task in progress only while it is open (`--if-status open`: a
  second press finds it started and does nothing), make its worktree (runs), record the run, write the
  brief to the task's subject and start its agent there in the background (supervisor). The session is
  recorded and the task's subject bound to it, so av requests on the task reach the agent. A worktree
  that cannot be made sets the task back to open; a start that fails leaves the worktree and the run,
  and the task shows Failed. An agent whose session bd will not record is stopped at once, since no press
  could reach it: the task shows Stopped, and Resume starts a fresh one.
- Copy attach command hands the task's session over to the harness's own TUI in whatever terminal the
  user pastes it in, in two steps (`handoff.prepare`/`confirm`, over their own routes): the panel
  prepares the command, puts it on the clipboard, then confirms, and only the confirm records the
  hand-off (runs.TERMINAL, "copied", or "cut" when it cut a turn, whose command then hands the TUI
  handoff.CONTINUE_TEXT) and lets the server's agent go, so one process writes the session at a time
  and a refused clipboard leaves the agent held. The command is `(cd '<worktree>' && <the row's resume
  command>)`; a handed card carries it inline (`state.handoff_command`), to copy again with no second
  release. The task shows Handed to a terminal until Resume takes it back. A Reply reaches the TUI
  through the harness's own delivery (deliver, harness.py), since no agent of the server holds the
  session. Where the row has no resume command, a press is refused with the reason the board shows
  (board.no_terminal). No terminal tab is opened. The `terminal` step verb is the same two steps
  in one server-side call, for callers that already hold the command.
- Open is that hand-off's other answer (`handoff.open_in_terminal`, wired by landing's dispatch with its
  link render): the same record and release first, then the av-attach link (`attach.link`, written only
  as `attach.parse` accepts one) instead of the command, and
  the panel launches it at once. Where the hand-off cannot land it answers no link, so a terminal never opens
  on a session this server still holds. The link asks for is a session resume only: no page can make it start
  or run anything else.
- Stop ends the agent; the task shows Stopped. Resume continues its session in its harness, the
  worktree brought back from its branch when it was removed; when the conversation cannot be
  continued a fresh agent is briefed from the task's notes and its changes, and the answer says so.
  While an agent process works in the worktree Resume refuses, naming its pid; a shell or an editor
  there does not refuse it (`procs.blockers`), and the override_blocker verb (`av override-blocker`)
  records a confirmed pid allowed to stay, spent by the Resume it lets through.
- Try again starts a failed start again, or sends a failed turn's message again.
- Request review starts a reviewer agent of the default harness on the task's pull request, in a
  worktree of its own detached at the pull's head; when its turn ends the reviewer is ended, the
  worktree removed and the task's agent told to fix the findings (act/review.py).
- Allow and Deny, Reply, View changes and New task: messages.py says what each does.
- Cancel, from the panel's Confirm alone, stops the agent, closes the task's open pull request, removes
  its worktree unless files there are not committed or a process still works in it (`procs.users`), keeps its
  branch, and closes the task with board.CANCEL_REASON; a plan's epic closes its live tickets with it first
  (plans.cancelling), and its Cancel dialog names them. Reopen opens it again, its worktree brought back when it
  has a run, and a plan's epic the tickets closed with that reason (plans.reopened).

While an agent runs, its task's update time moves once an hour (`lifecycle.HEARTBEAT`), so the sweep's
stale-claim rule never releases a task whose agent is alive.

A fix of Needs attention (`landing._CALLS`) is one bd call, undone by bd itself, which is why one press runs it.

A merge is not undone, and has its own route: landing.py says what is checked before gh's merge call
and what is cleaned up after it.

A press whose call ran brings the project's board page up to date before it answers (`show`), so
the open board shows it with no watcher running: the server's directory watch reloads the page.

Four moments of a task's life are told to listeners (hooks.py): an agent's status change, a task's end
at a Cancel or a merge, a Reopen, and a look at the board, which the code that looks hands to `settle`.
Each feature keeps its listeners in a module of its own, and the lists are filled once, at the end of
landing.py, which holds the dispatch (`step`, `create_plan`, `_RUN`) the wiring hangs from.

The init re-exports nothing: callers import the submodule that owns a name, so reading one sibling
does not load the rest.
"""
