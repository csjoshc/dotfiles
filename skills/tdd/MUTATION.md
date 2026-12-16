---
name: mutation-critic
description: >-
  Checks test sensitivity to plausible incorrect behavior using targeted
  mutations of changed code. Investigates survivors rather than treating
  them as proof of tautology. Use after TDD cycles,
  before PR creation, and during pr-review test analysis.
---

# mutation-critic

## Contents

- When to invoke
- When to skip
- Mutant catalogue
- Workflow
- Integration points
- Hard rules
- Output contract


Mutation checks test sensitivity to specific incorrect behavior.
A survivor may indicate a coverage gap, an equivalent mutation, or an invalid experiment; it does not by itself prove tautology.
A killed mutant does not establish an independent basis for the expected result.

## When to invoke

- After the `tdd` green step when test sensitivity needs evidence, including
  TOQ entries marked `mutation_candidate: true` (see `./SCOPING.md`).
- During `pr-review` Test Analyzer agent
- During `pr-fix` after any fix to code that claims test coverage
- When porting a suite: map every old check to its new assertion and seam, list what moved, tightened or dropped, and give each new safety path a mutant.
  The `git tidy` port's first pass missed one (a refused removal still exited 0) until a test pinned `main()`'s exit code (https://github.com/csjoshc/dotfiles/pull/118).

Targeting: run mutants against `TOQ[i].target` only, not the full changed-file
set. This keeps the mutant pass scoped to the obligation that just turned green.

## When to skip

- Pure data files (JSON, YAML, fixtures)
- Migrations
- Files with only type declarations

## Mutant catalogue

Apply these minimal, semantics-preserving-at-a-glance mutations one at a
time per function:

| Mutation | Example before | Example after |
|---|---|---|
| Boolean flip | `if (user.active)` | `if (!user.active)` |
| Off-by-one low | `for i in range(n)` | `for i in range(n-1)` |
| Off-by-one high | `for i in range(n)` | `for i in range(n+1)` |
| Return early | function body | `return; // rest untouched` |
| Negate comparison | `x > 0` | `x < 0` |
| Swap operator | `a + b` | `a - b` |
| Constant twiddle | `timeout = 5000` | `timeout = 0` |
| Skip invariant | `assert x is not None` | (remove line) |

Apply exactly one mutation per run and select the relevant tests for that obligation.
Record whether the intended assertion detected the incorrect behavior, not merely whether any test failed.

## Workflow

In this repo, area sweeps use the committed harness below; the manual workflow in this section remains for other projects and for single-obligation TOQ checks against changed code, where one targeted mutant per function is the point.
The catalogue above is the manual catalogue: the harness operators differ (an integer becomes +1, a return becomes None), so do not read one as the other's list.

### Phase 1: Target selection

From the diff, extract functions that have tests claiming to cover them:

```bash
git diff --name-only HEAD~1 | xargs -I {} echo "changed: {}"
# Map each changed file to its test file by convention
```

Skip anything that doesn't have a claimed test. Those belong to `tdd` or
the Test Analyzer, not here.

### Phase 2: Mutation pass

For each selected obligation, start with one mutation representing a plausible wrong implementation.
Add another only when it probes a distinct consequential failure.
Use a temporary copy or controlled fixture so the user's working code stays intact.

Use a real mutation runner where available:

```bash
# Python
pip install mutmut
mutmut run --paths-to-mutate "$CHANGED_FILE" --tests-dir tests/

# JS / TS
npx stryker run
```

Fallback when no runner exists: apply a targeted rewrite in the temporary copy,
then re-run the relevant tests there.

### This repo's harness

`lib/tools/mutation.py` with `tests/mutation.toml` is the committed runner for this repo's own suites:

```bash
python3 -B lib/tools/mutation.py plan   --config tests/mutation.toml --area harness
python3 -B lib/tools/mutation.py run    --config tests/mutation.toml --area harness --limit 50
python3 -B lib/tools/mutation.py report .agent-local/mutation/harness.results.jsonl
```

What the numbers mean: a mutant runs the recorded tests that read its file (up to `readers_per_file`, ranked
by the most specific record first, then the fastest; test-impact records no longer carry executed lines, so there is no coverage tier).
One mutant killed by any reader is killed.
Survived means every reader ran clean and passed; a reader that errored or failed its baseline makes the mutant inconclusive, not survived.
A mutant's identity hashes its file's blob id and its reader command, so a resumed run never reuses a verdict from other content or another command.
Verdicts are `killed`, `survived`, `timeout`, `invalid` (the mutant no longer parses) and `inconclusive` (its command
fails unmutated, so it proves nothing). A kill rate is always quoted with its denominators - never a bare percentage.

Reading the output:

- A file listed `no reader` was never read by a recorded passing unit: run `test-impact run` first, or its mutants
  would run nothing. Do not read that as "untested".
- `plan` and `run` headers count distinct mutants and runs (mutant x reader) separately. Quote both numbers, never runs as mutants.
- A file listed `unparseable` produced no mutants at all. It is in no denominator; find out why before quoting the area's rate.
- A low kill rate on one reader is a hypothesis, not a finding. The same mutant often dies under a slower,
  more focused test: retest it against the most specific reader before writing an assertion.
- The `per-reader kill matrix` lines count distinct valid mutants per (reader, file, blob); a
  `zero-kill hypothesis` line (at least 3 valid, none killed) names a pair worth retesting with a
  more focused reader. It is a hypothesis, not a finding, and says nothing about other files.
- Survivors come in four kinds: an equivalent mutant (dead or defensive code), a branch the host cannot run
  (macOS/Windows code on Linux), a mutator artifact (a constant nothing pins), or a real assertion gap. Only the
  last one gets a new assertion, grounded in the documented contract.

### Attribution, measured (2026-12-14)

Every number in this section uses one reader-selection method: files recorded as read by whole test-impact units, subprocess reads included, ranked by specificity (fewest recorded inputs) first, then speed, capped at `readers_per_file` readers whose recorded time is measured and at most `max_reader_seconds` (`tests/mutation.toml`: 3 readers, 60 seconds). Test-impact records no longer carry executed lines, so there is no coverage tier.
Planned mutants are each area's capped stratified sample (`cap` per file in `tests/mutation.toml`), not an exhaustive mutant generation.
No mutant was run for this table, so it carries no kill rate.

| Area | Files | Planned mutants | Runs (mutant x reader) | Files with no usable recorded reader |
|---|---|---|---|---|
| harness | 13 | 208 | 624 | 0 of 13 (0%) - none |
| lib | 30 | 345 | 1,035 | 0 of 30 (0%) - none |
| shell | 22 | 210 | 630 | 0 of 22 (0%) - none |
| lua | 18 | 135 | 405 | 0 of 18 (0%) - none |
| av-web | 72 | 383 | 1,149 | 0 of 72 (0%) - none |

Unparseable files are none in harness, lib, shell, lua and av-web.
No file in any area landed in `no reader` because its only readers were unmeasured or slower than `max_reader_seconds`; the remaining no-reader list is empty everywhere, so there are no names to enumerate.

Against the mutmut baseline the harness delta is the attribution method, not test quality.
That baseline came from mutmut 3.10's in-process trampoline hits: 5,025 of 7,184 harness mutants (70%) had no attributed test, because hits from subprocesses die with the child.
Under the method above, all 13 harness files have a usable recorded reader, including subprocess reads, so the file-level no-reader share is 0 of 13 (0%) and all 2,935 uncapped mutants those files generate sit in attributed files (208 planned after the cap).
The denominators and mutator sets differ (7,184 exhaustive mutmut mutants against 2,935 AST mutants here), so quote the delta as "in-process attribution missed 70%; whole-unit recorded reads miss none of these files", never as a kill-rate comparison.

Inside-container readers were chosen for host runs before host-only selection landed: in the top-3 readers they covered 253 of 630 shell runs (15 of 22 files, 15 as first reader, 2 files with all three readers inside), 180 of 1,035 lib runs (11 of 30 files, 6 as first reader) and 16 of 624 harness runs (1 of 13 files), and none in av-web.
An inside (wsl/windows) command runs in a container and cannot baseline a host slot - `wsl/tests/run.sh` exits 2 on a non-Linux host before running anything - so those runs would have been inconclusive, not evidence.
`readers_by_file` now collects host units only, and the planned mutants and runs above are unchanged in total because every planned file still fills its three reader slots from host units.

The lua row was first measured with a probe that shimmed the lua `not_remove` operator, because `plan --area lua` then crashed with `IndexError: no such group` (the lua pattern has no capture group but the driver read group 1).
That driver bug is fixed on the parent slice, and the row above is committed-harness output reproduced after the rebase onto that fix: 18 files, 135 planned mutants, 405 runs, no file without a usable recorded reader.

Traps learned the hard way:

- Most Python here executes in subprocesses, so in-process attribution (mutmut, coverage-based selection) sees
  only a minority of mutants: one sweep put 70% of harness mutants in "no tests" while the attributed share was
  killed 77% of the time. Never compare two kill rates whose reader selection differs.
- `mutmut` (3.10) needs `dependency_tracking_depth` of 1 or 2; `0` silently disables trampoline hit recording.
  Bare-import packages (`import apply`, not `harness.apply`) also break its key matching: the mutant key and the
  recorded hit must be normalized to the same module name.
- JS regex mutators hit `=>`, JSX tags and the middle of `===`; validate or prefer an AST mutator (Stryker). Stryker
  needs the source layout the imports expect (`av/web` plus `av/client`), not a flattened copy.

Unfinished tracks, dispositioned so they are not rediscovered:

- `mutmut` exhaustive over `lib/` and `skills/**/scripts` is not wired in.
  The scratch-venv patches from the original sweep (basename mutant-key normalization and suffix-tolerant trampoline activation) live on the sweep host, not in this repo.
  The committed harness supersedes mutmut for area sweeps, so use `lib` and `skills-scripts` instead.
  If mutmut is ever rerun, keep `dependency_tracking_depth` at 1 or 2 and exclude the heavy av board tests from stats selection, because they cannot run inside a mutants copy.
  Generation for `lib/` alone took about 19 minutes in the original sweep, so a full run is a budgeted job, not a smoke check.

  ```bash
  python3 -B lib/tools/mutation.py plan --config tests/mutation.toml --area lib
  python3 -B lib/tools/mutation.py plan --config tests/mutation.toml --area skills-scripts
  python3 -B lib/tools/mutation.py run  --config tests/mutation.toml --area skills-scripts --limit 50
  ```

- Shell and PowerShell completion now runs every command through a shell, exactly as test-impact does, so env-prefixed commands (`VAR=val runner ...`) and shell suffixes (`cmd || [ $? -eq 5 ]`) are interpreted by the shell and not guessed as argv.
  `lib/tests/tools/mutation_test.py` proves both shapes by execution (baseline passes, mutant killed) in a real slot.
  Windows-inside units still need their container environment, so a `pwsh` or WSL reader command cannot baseline on a Mac slot and its mutants are inconclusive there, never killed.
  The shell guards in `bin/guard/*.sh` are already covered by the `shell` area (`bin/**/*.sh`), so they have no separate area.

- Stryker over all of `av/web/src` has no committed config in `av/` and is not wired in.
  It needs the `av/` layout (sources import `../../client/...`), so run it from a tree that preserves `av/web` beside `av/client`, with the vitest suite in `av/web` as the test command.
  Until that config exists, the committed substitute is the `av-web` area.

  ```bash
  python3 -B lib/tools/mutation.py run --config tests/mutation.toml --area av-web --limit 50
  ```

- Rex lua has an area now (`rex-lua`, `rex/*.lua` minus `client-keys.lua`).
  `tests/terminal/rex_test.py` runs only `rex/init.lua` and `rex/watch.lua` under system lua against fake-`rex` fixtures, and mutants validate with `luac -p` (or `lua`) when an interpreter is on PATH.
  `client-keys.lua` is excluded: no lua test runs it and it yields no token mutants, so counting it covered would be false.
  The recorded top readers selected for `init.lua`/`watch.lua` are generic terminal tests (herdr/notify suites), not `rex_test.py`, because selection follows recorded reads ranked by specificity and speed, never by name; `rex_test.py` still runs both files unmutated as part of its suite, just not as a chosen mutant reader today.
  The remaining Rex-server check needs the macOS Rex server binary, so it stays an e2e test, not a mutation reader.

- Native-Windows PowerShell contracts are blocked on a Windows host.
  Nothing on the Mac tests the `wsl.exe` boundary, and no `ps1` area is configured for that reason.
  On Windows the contract run is `pwsh -File wezterm/tests/run.ps1`.

- JS `av/client/**` splits in two.
  The subset `av/web/test-components.sh` executes under happy-dom (no server, no browser) has an area now: `av-client` covers `riddle/**` (in that runner's coverage include), `capture.js`, `zoom_steps.js`, and the twelve `edit/` files reachable from `edit-box.test.jsx`'s import graph, planning 22 files and 128 mutants with no file lacking a recorded reader.
  The residual is the other five `edit/` files (`effects/persist.js`, `main.js`, `views/read.js`, `views/riddle_this.js`, `views/toggle.js`) plus `shell/**` and `bridge.js`: their recorded readers are python or real-Chrome tests that read, serve or browser-run the files rather than executing them under happy-dom, so they stay without an area until a non-browser runner executes them.

#### Survivor disposition (2026-12-14)

Classification of the survivor clusters from the original mutation sweep, by reading the survivor site and its owning tests, plus reader probes with the committed harness (`plan_area` with a one-file area per file; records are the shared test-impact store).
No sweep was rerun and no assertions were added here; genuine gaps below are handed to the error-propagation task.

| Cluster | Label | Evidence | Next action |
|---|---|---|---|
| `harness/guard_probe_common.py` (161 killed / 143 survived of attributed under mutmut) | mutator artifact | The file is probe fixture code (141 lines): 105 of its 169 committed-harness mutants are `str_empty`, and the surviving surface is fixture data nothing pins - event-stream headers and chunk fields (`harness/guard_probe_common.py:28-29`, `:40-41`), timeouts (`:49`, `:114`, `:130`), and the isolated env dict (`:102-108`). | No assertions for fixture constants; only pin a contract-bearing subset if one is named (see `isolated_env` allowlist, `harness/guard_probe_common.py:87-88`). |
| `harness/codex.py` (915 of 929 mutants with no attributed tests under mutmut) | reader-selection artifact | mutmut attribution is in-process only, while `harness/codex.py` is imported by `harness/apply.py:44-46` in subprocess runs. | Committed probe: 12 distinct mutants planned, no `no reader` files; top readers `harness/tests/test_harness.py` (2.06 s), `test_harness_providers.py` (9.83 s), `test_harness_claude.py` (2.2 s), all `has_lines=False`. |
| `wezterm/lib/util.lua` `cwd_path` (`==` to `~=` on the userdata check) | reader-selection artifact | Mocks return tables (`wezterm/tests/logic_test.lua:916`, `:1020`, `:1081`; `wezterm/tests/windows_test.lua:380`), never userdata, while the string contract is pinned by `wezterm/tests/logic_test.lua:636` onward (T1-T7 labels). | Committed probe ranks `logic_test.lua` 7th for `util.lua` (13.44 s), outside the top 3 (`links_test.lua` 0.21 s, `palette_test.lua` 0.37 s, `broadcast_ids_test.sh` 1.84 s); a single-mutant probe (not a sweep) showed the mutant is killable - unmutated `logic_test.lua` exits 0 (564 passed), with `type(dir) ~= "userdata"` at `wezterm/lib/util.lua:7` it exits 1 - so reader ranking, not a new assertion, is what hid it. |
| `av/web/src/api.js` refusal-body parsing (`false` to `true` flip) | fixed | Fixed: `av/web/src/api.test.js` now asserts a 403 refusal body resolves to `{done: false, said: "not allowed here"}`; flipping `done: false` to `true` in the refusal branch (`av/web/src/api.js:61`) fails that test. |
| `av/attachlib/machine.py` (8/8 survived vs name-matched readers) | reader-selection artifact | `kind(platform, release)` is host-independent by signature (`av/attachlib/machine.py:19-29`) and pinned for mac/wsl/linux/win32/freebsd at `tests/av/attach_pick_test.py:83-90`, plus `HELPER`/`WINDOW` at `:95-96`. | Committed probe: 12 mutants, top readers are the wsl desktop/windows units and `attach_owner_only_test.py`. |
| `av/attachlib/launchers.py` (8/8 survived vs name-matched readers) | reader-selection artifact | `table(kind)`/`pick(kind, override)` take the kind as a parameter (`av/attachlib/launchers.py:117-141`) and the real `_run` contract is pinned at `tests/av/attach_pick_test.py:207-224` (stdout on success, stderr on failure, 127, 124 on timeout, `STAYS`). | Committed probe: 12 mutants; owning `attach_pick_test.py` ranks 4th usable, outside the top 3. |
| `av/av_attach.py` (8/8 survived vs name-matched readers) | reader-selection artifact | The exit-code contract (`av/av_attach.py:27-28`: 0 ran, 2 refused, 1 nothing ran) is pinned in-process at `tests/av/attach_cli_test.py:127-386` and `tests/av/attach_trust_test.py:45-185`. | Committed probe: 12 mutants; owning `attach_cli_test.py` ranks 10th, outside the top 3 (chosen: `attach_owner_only_test.py`, `attach_pick_test.py`, `attach_setup_test.py`). |
| `lib/tools` single-reader 12/12 survivors: `coupling.py`, `contention.py`, `hub_budget.py`, `import_closure.py`, `merge_queue.py`, `python_runtime.py` (`lib/`), `tailscale.py` (`lib/`) - grouped, evidence identical per file | reader-selection artifact | Each file has an owning suite that asserts it (`tests/repo/coupling_test.py`, `contention_test.py`, `hub_budget_test.py`, `import_closure_test.py`, `merge_queue_test.py`, `python_runtime_test.py`, `tailscale_test.py`), but the committed probe ranks every owner outside the top 3 usable readers (usable ranks 14, 4, 18, 15, 10, 74, 21 respectively; chosen readers are batch siblings sharing one record). | Retest each file against its owning suite under the committed harness before any assertion work; do not fix tests from the single-reader numbers. |
| `lib/tools/apply_prepush_guard.py` (12/12 single-reader survivors) | reader-selection artifact | Split out because its evidence differs: owning `tests/repo/apply_prepush_guard_test.py:94-148` asserts `main()` returns 0/2, refusals leave the hook byte-identical and write no backup, and it ranks 3rd usable in the committed probe (inside the top 3). | Confirm with a committed-harness run against `tests/repo/apply_prepush_guard_test.py`; the original 12/12 came from a single non-owner reader. |
| JS web custom run, 34.6% kill (single vitest reader) | mutator artifact | 180 of 426 mutants were invalid (42%) from regex mutators hitting `=>`, JSX tags and the middle of `===`; the committed JS mutators are still token regexes (`lib/tools/mutation.py:76-84`). | Use an AST mutator (Stryker) for JS rates, and never compare the single-reader 34.6% with multi-reader rates. |
| Python custom first pass, 214 inconclusive (bad baselines) | reader-selection artifact | Inconclusive means the reader command failed unmutated, so the mutant proves nothing; the committed harness baseline-gates every command and marks those mutants `inconclusive`, never survived (`lib/tools/mutation.py:441-452`, `:536-541`). | Discard that pass as evidence; rerun under the committed harness, whose shell-shaped commands are proven by `lib/tests/tools/mutation_test.py` (see Unfinished tracks above). |

Genuine gaps for the error-propagation work: none outstanding.
The one gap above (`av/web/src/api.js` refusal body) is fixed and pinned at `av/web/src/api.test.js:44-52`.

### Phase 3: Interpretation

For each mutant:

| Outcome | Meaning |
|---|---|
| Relevant assertion fails | The check detects this incorrect behavior |
| Test passes | **SURVIVOR** — investigate equivalence, reachability, and a possible coverage gap |
| Compilation, setup, or unrelated failure | Invalid or inconclusive experiment; repair it or report the gap |

Build `MUTATION_SURVIVORS.md`:

```markdown
| File | Fn | Mutation | Line | Test that should have caught it |
|---|---|---|---|---|
| src/cart.ts | totalPrice | boolean-flip `hasDiscount` | 42 | cart.test.ts::"applies discount" |
```

### Phase 4: Remediation guidance

For each meaningful survivor, suggest an assertion grounded in the contract.
A literal expected value can be strong evidence; relational assertions are not inherently better.

```markdown
Current test:
  expect(Number.isFinite(total)).toBe(true) // shape-only; passes with discount logic removed

Intent assertion:
  // "10% discount applies when hasDiscount is true"
  expect(withDiscount).toBeLessThan(withoutDiscount)
  expect(withDiscount / withoutDiscount).toBeCloseTo(0.9, 2)
```

## Integration points

- `pr-review` Test Analyzer: runs mutation-critic and incorporates
  survivors into its report.
- `pr-fix`: for every fixed comment, re-run mutation-critic on that
  function to confirm the fix is tested.
- `tdd` green-step: follow the invocation criteria above and the planned evidence obligations.
- `verify`: an unresolved meaningful survivor is an evidence gap for the affected claim, not an automatic failure based on a survivor percentage.

## Hard rules

- Never mutate files the user has flagged as no-mutate (add to
  `.claude/no-mutate.txt`).
- Never leave mutated code in the working tree. Always revert.
- Never count "takes forever, skipped" as a pass.
- If a test suite takes longer than 60s for a single mutant, reduce
  scope via `--findRelatedTests` / `pytest -k`.

## Output contract

```
MUTATION RESULT: F targets, M mutants applied, S survivors (K%)
<MUTATION_SURVIVORS.md written if S > 0>
```
