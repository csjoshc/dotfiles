# The beads board

Read this before explaining or acting on board behavior.
Document and app pages do not need it.

## Contents

- [Board and views](#board-and-views)
- [Tasks, states and actions](#tasks-states-and-actions)
- [The board's agent](#the-boards-agent)
- [Tracker writes](#tracker-writes)

`av board` registers the repo with av and opens the one board, filtered to that repo; `av board --all` opens it whole, over every registered repo.
The one board is one page at one address: an older per-repo board address redirects to it and refuses board actions, and there is no separate hub.
A watcher reads the tracker every two seconds while the board is in use, and the board updates in place when a task changes.
The watcher ends half an hour after the last change; from then on, and for a board no one has open, the av server refreshes every board among its pages every 5 minutes.

## Board and views

The header switches between three views: Board, List and Graph.
Board shows five columns: To do (Ready, Waiting and Held), Working (Starting and Working), Needs you (Needs you, Failed and Stopped), In review, and Done (Done and Cancelled).
Done is folded to the last 7 days; its show button unfolds it, and the List holds the older ones.
By epic splits the board into one lane for each epic, with the tasks of no epic last.
List shows every task as a row with its state, id, title, repo, epic, agent and last activity.
Graph lays the tasks out by what they wait on, prerequisites before dependents.
The filter bar has one select each for state, repo, epic, agent and activity, each value with its count, and a search field.
The search matches words in a task's id, title and epic; `field:value` narrows a word to `state`, `repo`, `epic`, `agent` or `id`, as in `repo:dotfiles state:review`.
Clear empties them all.
The view, the grouping, the filters, the search and the open task are kept in the address, so a reload or a shared link shows the same board.

A card shows the state, the id and the title.
A click, or Enter on a focused card or row, selects the task and opens its drawer.
The drawer sits beside the board and holds the task's head, its actions, a permission card when its agent asks one, the description, the ticket, its fields, the agent's activity, a reply box and the history.
The action bar has one button per action, the main one filled, and each button's tooltip says what a press will change.
`?` lists the board's keys: `/` focuses the filter, `n` opens New task, `j` and `k` or the arrow keys step through the tasks in the view's order, Enter opens the selected task, `1`, `2` and `3` switch to Board, List and Graph, and Esc closes the topmost thing — a dialog, then the open drawer, then the selection. `c` stays av's comment key on every page.
In the reply box, Cmd or Ctrl+Enter sends.
`+ Add task` stands in the ungrouped board's To do, in a board with no epic's To do, and in each epic lane's band; a finished epic's band has none.
Every `+ Add task` press opens the same New task dialog the header's New task opens, seeded with its lane's repo and, for an epic lane, that epic as the parent.
The seeded repo is the filtered repo or the board's first for the loose column, and the repo of the epic's bead the filter shows, or of its first, for an epic lane.
The dialog's repo picker stays visible, its Epic / parent choice lists the picked repo's epics, and Create can start the new task with the chosen agent in the same press.
A created task is named in the dialog with its bead id and repo, and a task the current filter hides offers Clear filters there.
The header's New task opens the same dialog with the repo, the epic or parent, the title, the details and the agent.
The header's Needs you button counts the tasks that wait on you, over the whole board, and a press filters the board to them; the tab's title carries the same count.
A desktop alert tells you when a task newly needs you or its agent asks a permission; the Alerts button turns them off and on, and the choice is kept in the browser.
Attention opens the trackers' findings, each with its fix or the command to copy.

## Tasks, states and actions

Each task shows one state, worked out on every read and never stored, and offers only the actions that state allows; the server refuses a press the task's state no longer offers, so a stale page runs nothing.

| State | What it means | Actions |
|---|---|---|
| Ready | Nobody works on it and nothing it depends on is open | Start (Trust and start when Codex does not trust the folder yet), Cancel; a plan's epic has the plan's one Start, and any other parent with live children has none |
| Starting | Its agent is starting | Cancel |
| Waiting on X | Not started, and a task it depends on is still open (or it is deferred) | Cancel |
| Claimed outside the board | Someone else holds it, a `/todo` drive or an agent using `bd` | Release, which gives the claim back so the task returns to Ready; disabled while the claim carries a lease |
| Working | Its agent runs in the task's own worktree; the chip names the step. A ticket a /todo drive runs shows Working too, its chip naming the drive's agent | Reply, View changes, Copy attach command, Stop, Cancel; a plan's child ticket offers no action |
| Needs you | Its agent asks permission to run something, ended its turn and waits for an answer, or has said nothing for twenty minutes while its turn still runs. A Reply interrupts such a turn | Allow and Deny on a permission, else Reply; View changes, Copy attach command, Stop, Cancel |
| Failed | The agent did not start, or its turn ended in an error; the chip gives the cause in plain words, which a server restart keeps | Try again, View changes, Cancel |
| Stopped | Its work exists and no agent of the server runs it (stopped, the server or machine went down, or a restart could not continue its conversation). The chip says Handed to a terminal after a Copy attach command, and Behind main after another task merged | Resume, Reply, View changes, Copy attach command, Cancel |
| In review | A pull request is open on its branch (or the one its `external_ref` names). Its chip says when its agent asks a permission or failed, while a review of it runs, or after one that did not start | Merge (none for a draft), View changes, Request review while none runs, Reply, Resume when no agent runs, Copy attach command, Cancel; Allow and Deny when its agent asks a permission, and Try again when its agent failed, each in Reply's place |
| Done | Closed any way but the board's Cancel: merged, landed, or closed by hand | none |
| Cancelled | Cancelled from the board; its branch is kept | Reopen |

What each action changes, as the button's tooltip says it:

- Start: makes the worktree `.worktrees/<id>` on a new branch `task/<id>` cut from origin's default branch, sets the task in progress (a second press finds it started), records the run (worktree, branch, base, harness, session id) in the bead's metadata, and starts the agent in the background with the task's title, details and ticket. No terminal is needed.
- Trust and start: offered in Start's place when `~/.codex/config.toml` does not trust the repository; the press is the consent, and codex-acp trusts that one session's folder in memory. The file is never written. A `codex resume` pasted in a terminal is Codex's own ask: it may ask to trust the folder, and when you accept, Codex itself writes `[projects."<repo>"]` to `~/.codex/config.toml`.
- Allow and Deny: answer the permission request shown on the card above the buttons, exactly as the agent sent it, with its once-only options; "always allow" is never sent, and a request the board cannot show whole is denied at once.
- Reply: sends the typed text to the task's agent as its next message, and on a Stopped task resumes the agent first.
- View changes: opens the diff of the task's branch against its base, uncommitted changes included, as a page beside the task; comments on it go to the task's agent.
- Copy attach command (a clipboard icon): ends the server's hold on the conversation and puts on the clipboard the command that continues it in the harness's own TUI, e.g. `(cd '<worktree>' && codex resume <session>)`. A press while a turn runs marks the hand-off cut. For Codex the copied command then carries the prompt `Continue where you left off.` Paste it in any terminal, and the subshell leaves your shell where it was. The button says Copied, and the task shows Handed to a terminal. The board then watches the worktree: a process there that the released agent did not leave running marks the command pasted. Once the terminal's agent ends, no process working there any more, the board takes the conversation back and continues it itself. Stop and the other actions work on it again. A terminal that starts and ends between two looks, a minute apart, is never seen. A task taken with `av tb take` is never taken back by itself. A command never pasted changes nothing; when a worktree's processes cannot be listed, nothing is marked, taken back, cleaned up or resumed. A hand-off an earlier server marked attached is taken back all the same. One not yet marked is neither marked nor taken back; it shows Handed to a terminal until a Resume takes it back at once. Quit the TUI first, so one process writes the conversation. Only Codex and opencode have a command that continues the conversation; for the other harnesses, freebuff-terminal included, the icon is disabled with the reason. No terminal tab is opened.
- Stop: interrupts the turn and ends the agent. The worktree, branch and any pull request stay.
- Resume: continues the agent's own conversation, with its history, in the same worktree (brought back from the branch when it was removed). It refuses while another process works in the worktree, naming it (a TUI the task was handed to, a session an `av tb take` runs, anything else). Only a process whose working directory is in the worktree is seen; one writing the conversation from elsewhere is not. Only when the conversation is gone does a fresh agent start, briefed from the task's notes and diff, and the answer says so. A refusal that keeps the conversation starts nothing new.
- Try again: retries the failed start, or sends the failed turn's message again. The message and the cause are kept on disk beside the task's subject, so a server restart loses neither. A reattached agent whose turn failed shows Failed again, and Try again sends the message once more.
- Request review: starts a reviewer agent of the default harness on the task's pull request. It runs in a worktree of its own detached at the pull's head (`.worktrees/review-<id>`). It is told to review the pull request with pr-review, post the findings as review comments and change nothing itself. When its turn ends, the reviewer is ended and its worktree removed. The task's agent is sent one message to run pr-fix on the comments and push the fixes, a stopped agent resumed for it first. A reviewer's failed turn ends it the same way without the message, and a Cancel or a merge ends it too.
- New task: a title, details and optionally a harness other than Codex, from the New task dialog; the task lands in Ready, and Start offers that harness first.
- Merge: the Merge dialog shows the pull request as `gh` reads it; on `Confirm merge` the server checks it again (open, not a draft, mergeable, containing its base) and opens a small window on `http://localhost:<shell port>` that asks for the owner's passkey (Touch ID, Windows Hello or a phone), in Chrome. Only that assertion, over a challenge issued for that pull's repository, number and head, hands the head to the shared managed merge (`lib/tools/managed_merge.py`), which rechecks the candidate's test-impact evidence under the machine's per-repository-and-base lock, submits `gh pr merge` pinned to that head, and releases the lock before the clean-up. A merge from this machine's terminal stage path takes the same lock. Then it cleans up: the agent ends, and the worktree and its local branch go. The branch `task/<id>` is deleted on origin by its full ref under a lease on the merged head, and the primary checkout fast-forwards its default branch. Uncommitted files keep their worktree and are named, an agent that will not end keeps it too, as does any process still working in it (a TUI the attach command started, a shell), named with its pid, and a checkout that is off its default branch or has tracked changes is left alone; each step is a sentence in the dialog.
- Cancel: the Cancel dialog lists what it will stop, close, remove and keep; after `Confirm cancel` it stops the agent, closes any open pull request, removes the worktree (kept, with the files or processes named, when it holds uncommitted files or a process still works in it), keeps the branch locally and on origin, and closes the task as Cancelled. A plan's epic closes its live tickets first, and the dialog names each by id and title.
- Reopen: puts a cancelled task back to Stopped when it has a run (its worktree comes back from the branch) or to Ready when it never started.

The first Merge needs a passkey: while none is registered, `Confirm merge` offers Register a passkey instead, in the same window. Register it before any agent runs, since the first one is trusted on first use; the one passkey serves every board on that server. Without `cryptography` in av's runtime (`dt up av-runtime`) Merge is disabled and says so.
The passkey stops an agent from merging through av's routes, since only the owner's touch or face makes an assertion; it does not stop a local program that edits av's code or its state.
A merge from the board is the user's own act, and the merge gate still stops yours.

A merge made from the board also brings the other started tasks that share its base up to date, once each.
One with a live agent, or whose conversation is handed to a terminal, is sent one message naming the pull request's number and its base branch.
It says to fetch origin, merge the base, rerun the tests, and push when the branch has a pull request.
One with no agent is marked instead, its chip saying Behind main while it is stopped.
The next Resume tells it the same message and takes the mark off.
Try again does the same when it resumes the conversation.
On a failed turn whose agent still runs it sends the kept message alone and leaves the mark.
A task a /todo drive runs is its drive's to move, and a merge made anywhere but the board tells nothing.

A worktree a Merge or a Cancel kept because a process still worked in it is removed once nothing runs in it.
Each look at the board retries the teardown, a merge's deleting the task's branch again where git finds it merged, and says so in the server's log alone.
The retry removes only the run's own worktree.
Files that are not committed keep the worktree as they did at the press, and a Reopen cancels what the task was owed.

A `/todo` plan shows as its epic and its tickets: the epic, a bead whose ticket file is the plan's DAG under `.agent-local/plan/`, carries the plan's one Start.
That Start runs one agent that drives the plan in the feature worktree and on the feature branch the DAG names.
They are made when not there, and the press is refused when the DAG names none or a process already works in the one it names.
Its tickets show their state and offer no action of their own.
A plan driven outside the board leaves its epic Ready with no Start, the chip saying a /todo drive runs it.
Merge and Cancel act on the plan's pull request and its feature branch as on a task's.
A Cancel closes the plan's live tickets with the epic, and a Reopen opens again the ones its Cancel closed.

## The board's agent

The av server is one ACP (Agent Client Protocol) client: it runs each started task's agent as a process it owns, in the task's worktree, and reads the states above from the session's updates.
The harness is Codex by default; New task and Start offer another, kept in the run so Resume uses the same one:

| Harness | Runs as | Copy attach command |
|---|---|---|
| codex (default) | `@agentclientprotocol/codex-acp`, the repo's pin | `codex resume <session>` |
| opencode | `opencode acp` (no launcher); the model is the one the opencode TUI last used | `opencode --session <session>` |
| freebuff-terminal | `freebuff` in the terminal you start; the board never hosts it | none: take the task with `av tb take` |

Every harness continues a Stopped conversation where its ACP server can; one that cannot gets the fresh briefed agent.
Each session starts in its harness's most permissive mode where the agent offers one, relying on the repo's guards and hooks, so a permission card shows only what the agent still asks.
A harness is offered only once its live smoke has shown the merge gate refusing a merge inside its ACP sessions; otherwise, or when its binary or adapter is missing, the board names why.
Freebuff has no ACP server: its `freebuff-terminal` row is terminal-started, and the board says to take the task with `av tb take` instead of starting it.

A started agent is told the task, its worktree and branch, to change nothing outside them, and that when the work is complete and its tests pass it commits, pushes the branch and opens a pull request against the base; the task then shows In review.
While it runs, the server moves the bead's update time once an hour, so the sweep never releases its claim.
A Reply, a comment on its View changes page and a permission answer reach the agent's session: over ACP while the server holds it, and through the harness's own delivery (as for any av request) while it is handed to a terminal.
A running turn holds back the av server's restart onto new code.
A restart reattaches the agents: the new server process continues each conversation with no new message, so the board shows no change.
A task shows Stopped after a restart only when its conversation could not be continued (the harness cannot, the agent refuses, or the worktree is gone); the server log names the task and why, and Resume continues it as usual.
A server that stops for any other reason ends its agents, and their tasks show Stopped until Resume.
A turn its agent has not spoken in for twenty minutes is marked silent.
The task shows Needs you while the turn still runs, and the agent's next word puts it back to Working.
A Reply sent after the mark interrupts the turn, so the reply prompts next instead of queueing behind a turn that may never end.
A turn that ended by itself, asking nothing and leaving no pull request open or drafted on the task's branch, is continued.
It is sent one message ("Continue until the task is done, tests pass and a PR is open; ask if you're blocked."), three times at most in a row.
The next such end leaves the task at Needs you.
A reply, an Allow or Deny, a Resume or a Try again, and a turn that ends with a question each start the count again.
A turn a merge's update began is never continued over a question still open.
The count is the server's memory alone, so a restart clears it.
While a started task has a live agent, or a conversation handed to a terminal, the server refreshes its board every minute and asks gh again.
A pull request the agent opened, or one opened from that terminal, then shows within a minute.
A finding's fix button in Attention runs its one `bd` fix at one press: a close, `bd reclaim --id <id>` for a quiet claim, or `bd update <id> --status open --assignee "" --force` for a quiet task in progress that carries no lease.
A comment on the board is answered by acting on the bead with `bd`; the board's page is never edited.
The graph runs in dependency order (`bd dep add <later> <earlier>`), and the drawer shows the ticket file a bead names (`bd update <id> --spec-id <path.md>`), with Open as doc to open it as a page.
A bead tracks a pull request through `bd update <id> --external-ref gh-<number>`: the drawer links it.

`av board sweep` prints what on the board needs attention, one finding per line as `<bead or ->`, the rule and `<bd command or ->`, separated by tabs (`--json` adds the sentence saying what is wrong); the board lists the same findings under Attention.
The rules: a live bead whose pull request merged, a live bead whose pull request closed unmerged, a live bead whose `/todo` ticket landed (its file says `Stage: COMPLETE`), a claim with no update for 2 days, a live parent whose children are all closed (unless its pull request is still open), a `spec_id` naming a `.md` file that is not there, and beads closed 90 days ago or more.
`av board sweep` runs nothing. For a finding with a command, run the command from the project's root; for one without (`-`), ask the user what to do.
Old closed beads take two commands: first `bd export -o <file>` under `.agent-local/archive/beads/`, and `bd prune` only once that export holds each of them (`bd import <file>` brings them back). The `bd prune` command deletes beads for good: run it only when the user says so.
The board applies three of the fixes on its own, each time it is refreshed (every `av board`, the watcher, and the av server's round every 5 minutes): it closes a live bead whose pull request merged or whose ticket landed, when nothing keeps it open, and it releases a claim with no update for 2 days.
The bead says so: the close reason names the pull request (`PR #<number> merged`) or what landed (`landed <commit> on <branch>`), and a released bead gets a note that the board released it, written only once the tracker shows the release. `bd reopen <id>` undoes the close and a new claim (`bd update <id> --claim`) the release; a note on a bead you still hold keeps its claim.
A fix `bd` refuses stays a finding, and so does every other rule.


## Tracker writes

The board shows only what `bd` holds, and nothing writes a bead for you. When you work on one, say so in the tracker as you go:

- Start: `bd update <id> --claim` (in progress, under your name).
- Progress: `bd note <id> "<what is done, what is next>"`; `- [ ]` boxes in the description show in the drawer, ticked or not.
- Waiting on another bead: `bd dep add <id> <blocker>`; hand it back with `bd unclaim <id>`.
- Done: `bd close <id> --reason "<what shipped>"`.

An agent session can also take a live task over itself: see [Pick up a task (`av tb`)](#pick-up-a-task-av-tb).

