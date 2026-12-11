# Hook and skill principles

Canonical reference for when to invoke each enforcement skill and when
to promote it to a hook. Referenced by `onboard`,
and any agent that asks "should this be a hook?".

## Contents

- Why hooks backfire
- Hook criteria
- Skill trigger matrix
- The decision rule
- Mechanical rule or judgement call
- Advisory vs. blocking
- Hook catalogue
- Override protocol
- Guard sync
- Escalation for new hooks

## Why hooks backfire

A hook becomes counter-productive when it does any of these:

1. Fires on every save → agent learns to dismiss output → signal dies.
2. Adds > 500ms per invocation on a hot event → session slows measurably.
3. Dumps verbose output into the context window → poisons later turns.
4. Cascades into its own tool calls (especially `PreToolUse: Bash` → Bash).
5. Can be silently bypassed → bypass becomes the norm.
6. Enforces a stale rule nobody owns.
7. Over-enforces on spikes, prototypes, research code.

## Hook criteria (all five required)

Promote a skill to a hook only if:

- [ ] Check runs in < 500ms on a warm system
- [ ] Event is rare (PR creation, commit, session open — not every edit)
- [ ] Signal is high (low false-positive rate in practice)
- [ ] Cost of the miss is high (shipped bug, false claim, policy breach)
- [ ] Bypass is explicit (user action, not agent reasoning)

If any criterion fails, keep it as a skill invoked on demand.

## Skill trigger matrix

| Skill / companion | Best trigger | Avoid when | Hook? |
|---|---|---|---|
| `verify` | Before completion, PR, or commit of a fix | Mid-TDD loop | No - verification gaps are reported as warnings |
| `caveman` | Context > 50%, bulk reports | First reply, specs, errors | No - the agent cannot measure its own context; invoke on demand |
| Shared change-quality pass | Before source edits, first working slice, final diff | Read-only work | No - called by instructions and implementation/completion skills |
| `cleanup/REDUNDANCY_WATCHER.md` | Detailed redundancy audit | Routine small edits | No - read as a cleanup companion |
| `cleanup/LAYER_BOUNDARY_CRITIC.md` | Import-boundary audit with a layer map | No layer map | No - read as an audit companion |
| `tdd/MOCK_CONTRACT.md` | New boundary mock in prod test | Pure-fn tests, spikes | No - read during TDD |
| `tdd/MUTATION.md` | End of TDD cycle, pre-PR audit | Every save (too slow) | No — on demand |
| `onboard/WORKFLOW_GATES.md` | First turn of a session | Every prompt | No - link it from the project AGENTS.md, which every harness loads |
| Self code review | Before `gh pr create` | Draft PRs | No - `pr-create` Phase 0 runs it |
| `ticket-review` AC→Test table | User asks for a pre-build ticket audit | Default `/todo` drive | No - optional specialist |
| `pr-fix` staleness | After each review-comment fix | No PR open | No — internal |
| `cleanup` Phase 0 | On-demand audit, pre-PR self-review | After every edit | No |

## The decision rule

> Hook if the cost of the miss is high AND the check is cheap AND the
> event is rare. Skill otherwise.

Examples applied:

- Missing verification evidence → report the gap in `verify` and the PR, without blocking delivery.
- `mutation-critic` on every save → HIGH cost (tautological test), but
  EXPENSIVE check (seconds) and FREQUENT event → **skill**.
- Reuse checks before implementation → codebase search and judgment, not a mechanical violation → **shared change-quality pass**, not a hook on every write.

## Mechanical rule or judgement call

Sort a recurring mistake before choosing where its fix lives.
A mechanical violation (fixed pattern, banned API, import shape, file location) gets a deterministic check: a lint rule, a commit hook or a CI job.
A judgement call (consistency, fit with surrounding code) goes in the project's standards file, which review reads.
The decision rule above then says whether that check also runs as an agent hook.

Prove each new hook fires: trigger its event once (for a commit hook, make a commit through it) and see it run.

## Advisory vs. blocking

Reserve `halt` for unambiguous, user-visible harms:

- Secrets in staged files
- Upward layer imports with a provided fix suggestion

Everything else belongs in a skill's advisory report, not an advisory harness hook.
The agent or user decides from the evidence; blocking hooks must earn their block with a concrete, cheap alternative.

## Hook catalogue

Add a hook only when a real failure mode points to it.
Every target a staged hook entry names must exist in the tree the hook runs against: a renamed or deleted script, chapter directory or config refuses at the entry that names it, never as a silent skip downstream.
The bundle-check entries are the worked example: each names its chapter directory and packet, and a test asserts both exist.

| Hook | Event | Mode | Timeout |
|---|---|---|---|
| `merge-gate` | `PreToolUse`: shell and MCP merge, approval, protected-branch push and local merge attempts | halt | 5s |
| `safety-check` | `SessionStart` in Claude Code and Devin: cc-safety-net blocks a test command in the session's own environment | warn in context | 10s |
| `reply-gate` | `Stop`: a final reply over the word cap, code fences excluded | block once | 5s |
| `unattended-prompt` | Devin `PermissionRequest`: an approval prompt while the Mac is idle, or the session has had no message from the user, for ten minutes (`UserPromptSubmit` notes the message) | block with what to do instead | 5s |

`reply-gate` is a deliberate exception to "reserve `halt` for unambiguous, user-visible harms".
The owner asked for a mechanical backstop to the brevity rule in `~/AGENTS.md`, which agents drift from in long sessions.
Its answers to the escalation questions below:

- Failure mode: long, unfocused replies that cost the reader attention, which an instruction alone does not hold.
- Frequency: the check runs every turn and adds about 0.2 s, mostly Python startup; it blocks only a reply over `claude.reply.max_words` in `harness/managed.json`.
- False positives: a long answer the user asked for is sent back once.
  The rewrite turn always passes, and the block text tells the agent to write a requested document to a file.
- Miss cost: reader time, not data.
- Skill instead: a skill cannot make the agent stop, and this hook costs at most one extra turn, never a loop.

The hook fires after the first draft is on screen, so it shortens what follows, not that draft.
Length is a proxy for focus; the hook cannot tell a rambling reply from a dense long one.

Open panes automatically only to stage CLI commands the user must run interactively, such as a guarded `gh pr merge`, sudo or authentication.
Paste each command without Enter using `side-pane.sh stage`; keep the command visible in chat too.
Code reviews stay in the current session unless the user explicitly requests a diff pane.

Removed hooks and where their intent lives now:

- `verify-gate`: `harness/apply.py` removes stale registrations; `verify` reports evidence gaps as warnings.
- `diff-pane`: `harness/apply.py` removes its `Stop` registrations (`retired_hooks` in `harness/managed.json`); explicit diff-pane requests use `shared/scripts/side-diff.sh`.
- PR self-review reminder → `pr-create` Phase 0.
- Ticket BUILD reminder → `/todo` state detection.
- Workflow-gates notice → a link from the project AGENTS.md.
- Caveman context reminder → on demand; no hook can see context usage.

Advisory hooks that only print and exit 0 are not shown to the model on
some harnesses. Don't add one; make it block, or make it a skill step.
This covers harness hooks only: a git hook's stderr, such as the `post-checkout`
main-guard warning, reaches the agent in the tool output.
`safety-check` warns without blocking because `SessionStart` context does reach the model in both harnesses it runs in.

Anti-examples (do NOT add these):

- Any hook on `PreToolUse: Write` or `Edit` that greps the codebase
- Any hook that runs the full test suite
- Any hook that invokes `mutation-critic` or `pr-review` on every save
- Any hook blocking with no override path
- Any hook reporting subjective judgments (opinion-as-policy)

## Override protocol

`merge-gate` accepts no marker-file bypass and infers no authorization from prompts.
The owner merges and approves in their own terminal, where the `gh` wrapper asks them to confirm, or in the GitHub UI.
What it blocks and what stays out of scope is listed in the `merge-gate.py` docstring; the code is the single source.
Land work by pushing a branch, opening a PR and letting the owner merge it; `~/dotfiles/skills` has no exception.
On a block the agent stages the command for the owner with `~/dotfiles/skills/shared/scripts/side-pane.sh stage '<cmd>'` and shows it in a code block.
That call types the commands without Enter, so it is the one sanctioned retry; the gate allows it only as a lone call of single-quoted arguments (one per command, joined with ` && `), and `side-pane.sh` refuses multi-line text.
Any other attempt to run the command is a workaround.
Git probes share the gate's `PROBE_BUDGET` (3 s, inside the hook's 5 s timeout); a timeout blocks.

## Guard sync

**Summary:** `/sync hooks` reconciles the machine-wide Git guards and native hook registrations for every installed harness.
Installing hooks in an individual repository is `/onboard` step 0g; the two skills do not overlap.
This is an agent procedure, not another installer or a new skill.
The skill count is unchanged.
The dotfiles repo owns executable Git guards and machine setup facts; `skills/hooks/merge-gate.py` owns the native agent gate.
Retire the older bootstrap repo-crawling installation path in favor of BOM reconciliation; do not reintroduce it under `/sync`.

### Reconcile

1. Discover the `~/dotfiles` checkout, then read its `AGENTS.md`, `BOM.md` Git guards section and settings-migration procedure.
   Use the approved checkout, not an unmerged branch or a copied wrapper.
2. Inventory installed harnesses from `shared/SYMLINK_MAP.md`, plus other harnesses the owner uses, including OMP and VS Code/Copilot.
   Record the active profile, config source and shell PATH for each; skill discovery does not establish hook support.
3. Audit the shared wrapper, Git template and `init.templateDir` against the dotfiles BOM, including every stub it lists.
   Report the current repository's effective hooks too, but install into other repositories through `/onboard` 0g.
   Reconcile `~/dotfiles` here by default, since `/onboard` refuses it as a target.
   Check `core.hooksPath` first, and preserve other hooks; an existing `exec` must not make the guard unreachable.
   Run `harness/apply.py` for the installed harnesses' retired-hook parts to remove obsolete registrations.
4. Read the installed harness version's hook documentation before adding a registration or adapter.
   Register the canonical script by absolute path with a five-second timeout, after verifying its input and blocking-output contracts.
   For Claude, Codex, Devin, OpenCode and OMP, `python3 ~/dotfiles/harness/apply.py <harness>.gate` is the registration; add another harness there, not as a new installer.
   Keep unrelated hooks and settings; a missing hook is added, a conflicting one needs approval.
   Follow bootstrap's backup, format-preservation and concurrent-edit checks.
5. When duplicate registrations exist, identify their effective source, including compatibility imports.
   Propose one native registration and remove only approved duplicate entries for this same gate in the same change.
   Preserve all unrelated imported hooks; do not disable compatibility imports globally.
6. Report each installed harness even when it has no verified blocking-hook adapter.
   Shared CLI guards are partial coverage, not protection of direct MCP calls or arbitrary API clients.
   Do not mark a harness protected merely because its skills directory is linked.

### Native registrations

Matchers, timeouts and commands live in `harness/managed.json`; the table keeps each harness's file and its payload and blocking contract.

| Harness | Registration | Contract |
|---|---|---|
| Claude Code | `hooks.PreToolUse` in the active profile's `settings.json` | Command receives `tool_name` and `tool_input`; exit 2 blocks |
| Devin CLI | `hooks.PreToolUse` in `~/.config/devin/config.json` | Same command payload and exit 2 as Claude. Verified live 2026-10-22 for `write_to_process` |
| OMP | Extension `merge-gate.ts` in the active agent dir's `extensions/`, a symlink to `hooks/adapters/omp/merge-gate.ts`; default `~/.omp/agent` | `omp.on("tool_call")` gets `{toolName, input}` and `ctx.cwd`; return `{block, reason}`; a throw or timeout also blocks. Shell is `bash`, MCP is `mcp__<server>_<tool>`. Verified live 2026-10-22 with `omp -p -e` |
| Codex | `hooks.PreToolUse` in `~/.codex/hooks.json` | The adapter `hooks/adapters/codex/merge-gate.sh` translates the gate's exit 2 into `hookSpecificOutput.permissionDecision: deny` because Codex fails open on a nonzero hook exit or unparseable output; every adapter failure path answers deny. MCP tools arrive as `mcp__<server>__<tool>`. Verified live 2026-10-22 on `codex exec` 0.163.0 |
| OpenCode | Plugin file in `~/.config/opencode/plugins/`, symlinked to `hooks/adapters/opencode/merge-gate.ts` | V2 plugin hooks `execute.before` and throws to block; the hook fires for shell, built-in, MCP and code-mode inner tool calls. Shell is `shell`, MCP flattens to `<server>_<tool>` or `<server>.<tool>`. Every adapter failure path blocks, so `--auto` and permission prompts cannot bypass it. Verified live 2026-10-22 on 2.0.32 |
| Cursor, Pi (the separate upstream app), VS Code/Copilot, other installed harnesses | Resolve from the installed version's documentation | Until an adapter is implemented and demonstrated, report `native gate unverified` rather than copying Claude's schema |

Codex trusts a hook definition by hash and skips an untrusted one silently: after installing, changing or re-pointing a Codex registration, run `/hooks` once in a real session.
An untrusted hook is not partial protection; it is no protection.
`--dangerously-bypass-hook-trust` removes the check by design, so treat it as a deliberate bypass, not a testing flag.

Codex hooks receive the session `cwd`; a unified-exec call's separate `workdir` is not included in the payload observed by this gate.
For a Git operation targeting another checkout, use `git -C <checkout> <subcommand>` so the gate classifies that checkout instead of the session repository.
Without an explicit `-C`, a history-changing command is judged against the session `cwd` and remains blocked when that is a protected branch.

Native registrations resolve the same `hooks/merge-gate.py` policy script by absolute path.
Claude Code and Devin register it behind `hooks/merge-gate.sh`, and Codex behind its adapter; both source `hooks/merge-gate-filter.sh`, which allows a shell call naming neither `git` nor `gh` without starting Python, the gate's own first check, as the OMP and OpenCode adapters do in process.
Adapters translate each harness's event and deny contract instead of maintaining another policy parser.
Devin may also import Claude hooks; inspect effective registrations before adding a second copy.
A launcher that selects a config directory or profile has its own settings and extensions.
OMP's supported profile layout is documented in `docs/dt.md#omp-profiles`; pack-declared profiles use `~/.config/bootstrap/harness.d/` from harness/managed.json.
Register the gate in every active one, not only the default; the dir comes from the launcher, so read it before assuming a path.
For another hook-capable harness, adapt only the event payload and deny response; reuse the existing gate rather than maintaining another policy parser.
`hooks/adapters/omp/merge-gate.ts` is the reference adapter: it pipes the payload to `merge-gate.py`, maps exit 2 to a block, and fails closed on any error.
Adapters live in `hooks/adapters/<harness>/` and are linked into the harness, never copied.
If no blocking hook is supported, record that limitation and retain shared CLI coverage.
Windows-native shells need a separately verified wrapper integration; the macOS bootstrap links are not Windows coverage.
The Codex and OpenCode adapters are macOS/Linux verified only: neither has been exercised on Windows, and both assume `python3` on PATH.
Codex Cloud and OpenCode remote sessions run no local hooks at all; only server-side branch protection covers those.

### Reply gate registrations

`hooks/reply-gate.py --max-words N` reads a Stop-style payload and prints `{"decision": "block", "reason": ...}` for a reply over the cap.
It reads `last_assistant_message` and `stop_hook_active`, passes the rewrite turn, and exits 1 (never 2) on a bad payload.
The registered command is `/bin/sh -c` with a `[ -f script ] || exit 0` guard in front of the tooling interpreter, because Stop exit 2 means "keep going" and python exits 2 for a missing file; a moved or deleted checkout therefore passes instead of looping.
The cap is `claude.reply.max_words` in `harness/managed.json`; `apply.py` writes it into the Claude and Codex commands and the OMP extension reads it there.

| Harness | Registration | Status |
|---|---|---|
| Claude Code | `hooks.Stop` in `settings.json`, `apply.py claude.reply` | Verified live 2026-11-03 on 2.1.318 with `claude -p`: a 58-word reply was sent back once and the rewrite turn passed |
| Codex | `hooks.Stop` in `~/.codex/hooks.json`, `apply.py codex.reply` | Same payload and output per the Codex hooks docs; registered / unverified live (the live probe needs the real auth file, which the safety guard refused). Run `/hooks` once to trust it |
| Devin CLI | none | Imports `~/.claude/settings.json` hooks by default, so the Claude entry may already apply; unverified (a headless run refuses an untrusted workspace) |
| OMP | Extension `reply-gate.js`, a link made by `apply.py omp.reply` | `agent_end` plus `pi.sendUserMessage(..., {deliverAs: "followUp"})` starts one more turn. The extension acts only when `ctx.hasUI`, like the notify extension, so child runners are left alone. Verified live 2026-11-03 on 18.12.2 in an interactive tmux session: a 578-word reply got one follow-up and the rewrite turn passed |
| OpenCode, Cursor, others | none | Not built: no verified way to send a follow-up after a finished turn |

Claude Code, Codex and OMP all send the verdict back as a new turn, so the user sees the first draft and then the rewrite.
Known gaps, kept on purpose ([decision](../../docs/decisions/skills-harness.md#reply-gate-follow-ups-dropped-2026-11-24)): Claude and Codex also gate headless runs (`claude -p`, `codex exec`) while OMP gates interactive sessions only; the notify hooks flag "done" on the first draft; and WSL applies an explicit part list in `lib/platform/config.sh` with no `reply`, so the gate is Mac-only until it is added there.

### Evidence and limits

Report columns: harness/profile, CLI wrapper resolution, repository pre-push hook, native registration source, live blocking evidence and remaining gap.
Use `missing`, `registered / unverified`, `verified`, or `unsupported` only when backed by the installed version's docs.
If testing is deferred, leave live evidence `deferred`; do not run a repair implicitly.
When verification is authorized, use local throwaway repositories and a stub `gh`, then a fresh-session harmless blocked command.
Do not send a real merge, approval or push as a probe.
When no usable model is available, point the harness at a local stub that scripts one tool call: the hook pipeline, tool router and sandbox stay real, so a blocked command still proves the wiring.
Repeat the audit to confirm the approved repair proposes no further edits.

A terminal is not proof of a human: agents can allocate PTYs.
These guards prevent common accidents, not a same-user process deliberately bypassing local files, absolute binaries or APIs.
Server-side authorization is separate and changes only with explicit owner approval.
For the previous accidental PR merge, this workflow would have surfaced the missing live-blocking evidence before work resumed.

## Escalation for new hooks

Before adding another hook, write down:

1. What failure mode does this catch that existing hooks miss?
2. How often will it fire (per session, per week)?
3. What's the false-positive rate on a typical week's work?
4. What's the blast radius of the miss it prevents?
5. Can it be an advisory skill instead?

If answers 1 or 4 are weak, or answer 3 is high, keep it as a skill.
