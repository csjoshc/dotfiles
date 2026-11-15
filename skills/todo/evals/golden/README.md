# Golden orchestration eval

**Summary:** Re-run the five-builder digest and controlled recovery scenarios with fresh Git repositories and real native agents.
Scripts prepare fixtures, observe fault boundaries and check results.
They do not launch models or replace transcript review.

## Run

Use this checkout's scripts, not an installed copy from another branch.
Prerequisites: Python 3.11+, Git, Bash, configured Git identity, and a harness capable of concurrent native subagents.
No application packages, network access or model API keys are needed by the fixture scripts.
Agents still need their harness's normal authentication.
Installed Git hooks are inherited, fingerprinted and left unchanged.
The installed-guard control cannot pass on a host where that guard is absent.
Complete environment setup and any regression tests before preparing a frozen trial.
The live fixture uses standard-library Python; do not run `uv`, install dependencies or run the repository suites during it.

1. Choose a new directory under the primary checkout's ignored `.agent-local/`; its parent must already exist.
2. Run `python3 skills/todo/evals/golden/golden.py prepare /absolute/new-run`.
3. Start a fresh orchestrator session with `/absolute/new-run/orchestrator.txt` as its task.
   Bind it to this dotfiles implementation checkout.
   Complete its capability checks and obtain one scoped approval for the listed commands and paths before baseline or builders.
   Reuse explicit approval for the same operations; do not ask again at each recovery step.
   Auto-approval tool modes do not grant consent or bypass helper safety checks.
4. Give `/absolute/new-run/reviewer.txt` to an independent read-only reviewer after exporting the real tool traces.
5. Run `python3 skills/todo/evals/golden/golden.py check /absolute/new-run`.

Preparation refuses an existing path.
There is no reset or delete command; failures remain available for inspection.
Use a distinct directory for every trial, keep the implementation frozen within a trial, and compare `run.json` and `result.json` across trials.
Record harness/model/version and elapsed time in the traces.
Do not reuse an old COMPLETE drive as a fresh experiment.
This is attended preflight followed by unattended execution within the approved scope, not a guarantee that unexpected blockers can be recovered without operator input.
Before waiting for a decision, leave a checkpoint describing completed work, the pending decision and remaining scenarios.
If blocked, preserve evidence and run the unchanged checker; report the blocking cause separately from its missing-evidence failures.
Report active elapsed time separately from approval wait, and never count unexecuted controls as passing.

## What is fixed

| Scenario | Work | Required outcome |
|---|---|---|
| Digest | Four parallel code/test tickets, dependent CLI ticket, independent gate | Working JSONL CLI; correct ordering, totals, filtering, diagnostics and exit codes; five reviewed landed commits |
| Recovery | Two seeded, individually valid plugins; interrupted landing; deliberate shared-key collision | No repeated pick/promotion; failed combination never advances feature; stale-base refusal; missing worker restored; correction preserves behavior |
| Resume binding | Dependent test-only ticket, deliberately resumed before launch | False-versus-zero preservation check and mutation sensitivity; nested skill reads stay in the tested checkout |
| Retention and guard | Durable-file cleanup refusal, absent required ticket, installed off-main guard | No silent local-state loss or reconstruction; warning observed and primary restored |

The contracts and independent acceptance checks are the golden inputs.
Exact code, prose, agent IDs, test counts, commits, timing and tool-call counts may differ.
This ports the original experiment's behavior, not a byte-for-byte transcript or a replay of its old commits.

## Boundaries and evidence

`golden.py` owns fixture creation and eval evidence only.
`todo.py` still owns dispatch, runtime ticket fields, candidate landing and guarded cleanup.
`baseline.sh` and agent-issued `longrun.sh` calls run tests externally.
`fault.py` delegates to the real helper and exits only after the named successful Git operation.
Exit 91 means after scratch pick; exit 92 means after feature fast-forward.
Resume with `observe`; attempting the same injection twice is refused.

The primary fixture holds the canonical DAG/tickets and retained reports/landing logs.
Worker code, TOQs and ordinary logs stay in their worktree.
Before landing, use `golden.py archive RUN --case digest --ticket T1` (or the current case/ticket) to preserve worker evidence for this eval.
This copies evidence without changing tickets or making another progress store.
Worktree isolation is not a security sandbox.

`check` verifies clean primary/feature state, frozen inputs, exact declared file scope, landed history, reports, state-bound exit-0 logs, failed-combination evidence, fault observations and disposable-worktree cleanup.
It does not execute suites or launch agents.
The independent acceptance program checks product behavior with literal expected values.
The final review separately checks actual agent activity, concurrent ownership, helper-only bookkeeping and source-path use.
`review.json` is a reviewer-supplied attestation with evidence pointers, not cryptographic proof of agent identity.
Missing review produces INCOMPLETE, never a live PASS.
Missing mechanical evidence produces FAIL.
Both outcomes return a nonzero exit code.

Run artifacts are local and gitignored.
Keep them through review and regression comparison; inspect before cleanup or publication because raw harness traces can contain private context.
Do not commit run directories, machine paths, session databases or credentials.

## Fast regression layer

Run `uv run --locked pytest -q -p no:xdist skills/todo/evals/golden/test_golden.py` for fixture/checker regressions before preparing a live trial.
Run `uv run --locked pytest -q -p no:xdist skills/todo/scripts` for the helper's deterministic tests.
`--locked` refuses lockfile changes; resolve environment mismatches outside the frozen trial.
Those tests cannot establish that native agents followed the protocol.
A live trial is a separate, deliberately more expensive check for substantial orchestration changes.
