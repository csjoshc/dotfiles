---
tags: [test-impact, retain, gates]
---
# Test-impact operations

Operator semantics for the evidence store `lib/tools/impact.py` maintains: what `retain` drops, how the store is bounded, how catch-up capacity is kept host-wide, and how gate verdicts are pinned to one captured evidence basis.
The rules below are the code's current behaviour, not aspirations; where a limit is proven, the proof and its boundary are stated.

## Retain

`test-impact retain` is a dry run by default and reports every planned drop with its reason and byte size.
`test-impact retain --apply` archives the whole store first (through `archive`), then drops.
A dry run changes no bytes.

What a drop requires, beyond the plan:

- Orphan records (no current unit addresses the path, in any scope) are dropped only when their content digest still equals the plan-time digest under the record lock.
- A record republished to a planned orphan path after the archive copy therefore survives.
- Orphan lock files are left behind: unlinking a held lock file would let a concurrent opener mint a second lock inode for the same record.
- Addressed paths are recomputed from this checkout at apply time and unioned with the caller's set.
- Units of a foreign checkout cannot be recomputed from here; their protection is the digest recheck in the previous bullet.
- Name lists are dropped only when no record references them, rescanned under the names lock.
- `add()` holds that same names lock across a whole publication, so a publisher cannot reference a list between the scan and its unlink.
- Slot clones expire only when a non-blocking flock probe finds them unheld and the recorded holder pid is dead or absent.
- Empty cohorts, `.tmp-*` litter and broken entries are deleted only under a claim on every slot lock in the cohort, held through the delete, so a worker starting mid-retain is never deleted under.
- Records past the per-file kept count are trimmed under their lock; nothing expires by age, ever.

Run the dry run first and read it; `--apply` is safe to run concurrently with other branches publishing, because every deletion revalidates under its lock, but the archive it takes is whole-store and its cost is the operator's to choose.
The archive copy is part of the bound, not a way around it: the current fingerprint's archive is exempt from pruning (it is the one `restore` picks) and is counted in the store total. The owner accepted on 2026-12-15 that the pre-drop copy and a reported, not enforced, `apply peak:` are enough; free space is the operator's to check from that line, and an over-limit store is reported, never refused.
`retain --auto` applies only when the store is over `max_bytes`, and prints one line otherwise. The post-merge and push catch-up moments queue it automatically (`impact catch-up`), in the same serial class as the run, so the store bounds itself with no manual step; it archives first exactly as `--apply` does, and a held lock still skips its item.
The dry run ends with a `would reclaim:` line (bytes per category), an `after drops:` line projecting the total against the limit, and an `apply peak:` line: apply archives the kept records and name lists before dropping anything, so peak is the current total plus that copy.
Planned slots count the bytes their locks recorded; clones with no record are named rather than counted as zero, so the projected total is a lower bound like the current one.

## Store bounds

`[store]` in `test-impact.toml` carries two keys; both have code defaults for repos that set neither.

- `archive_generations` (default 3): archive fingerprint directories kept besides the current fingerprint's archive, which is exempt because it is the one `restore` picks.
- Only archives this store owns are pruned: the archives root is shared by every repository on the host, so each folder's manifest is checked against this store's path, and foreign or unidentifiable copies are kept.
- Older owned fingerprint directories beyond the bound are planned and dropped by retain; one directory exists per fingerprint, so config changes accumulate these, never generations within one.
- `max_bytes` (no default): a whole-store total limit for reporting.
- Records, names, logs and this store's archives are summed exactly by walking them; another repository's archives under the shared root are not counted.
- Slot bytes are the recorded clone sizes plus everything in a cohort that is not a numeric clone (lock files, `.tmp-*` litter, broken entries), walked exactly; the latter is small but no longer invisible to the total.
- Slot clones contribute the bytes their lock records at release: a holder writes its pid and its clone's measured bytes into the lock as it releases the slot, so retain reads sizes instead of walking every clone (measured 2026-12-11 on this store: 355 cohorts, 4.5M files, ~140s to walk).
- A slot lock records one pid and one byte count, both from the last release.
- A clone whose lock records no size (made before release recording existed, or by a holder that died before releasing) is counted and reported unmeasured; the total is then a lower bound and the summary says so.
- A crashed holder leaves the previous holder's record: its pid is dead, so the clone still expires under the slot rule above, at the previous release's size.
- Over-limit is reported as an explicit excess line; addressed records are never evicted by byte pressure, and slot expiry stays bound to the flock-and-pid rule, not to byte pressure.

Measured inventory at the bound's introduction (2026-12-11): records 0.40GB, names 0.01GB, logs 0.01GB, archives none yet, slots 281GB.
Measured again on 2026-12-14 (`du -sh`): 297G total, slots 297G, records 367M, logs 98M, names 12M; the retain dry run's recorded-slot lower bound was 1.62GB because most clones predate size recording.
This repo sets `archive_generations = 3` and `max_bytes = 2147483648` (2GiB whole store) in `tests/test-impact.toml`.

## Capacity

- Programmatic catch-up runs launch through `longrun.sh --serial impact:2`, so concurrent checkouts cannot stack unbounded worker pools on one host.
- The push gate's printed remedy command uses the same serial class.
- Per-host worker counts come from `jobs`/`max_processes` in config, overridable per invocation by the positive-integer environment variables `TEST_IMPACT_JOBS` and `TEST_IMPACT_MAX_PROCESSES`; unset or invalid values keep the configured defaults.
- No scheduler service exists or is needed: the serial classes and caps above are the whole host-wide bound, demonstrated by the longrun serial-class tests.

## Pinned evidence basis

- A gate evaluation captures its basis once: candidate and base trees, config digest, and every addressed unit's record file (path, raw digest, status ok/missing/corrupt, parsed records) plus the name lists those records reference.
- One record identity is captured once per evaluation and shared by every tree that addresses it, so a publication landing between the candidate and base captures cannot tear one evaluation into two vintages.
- On the real store this halved capture memory and cut capture time roughly fivefold at the same basis digest (measured 2026-12-11).
- Pinned judging is the default at every gate entry point (push gate, managed merge, hub budget).
- `TEST_IMPACT_PINNED_BASIS=off` is the operator escape hatch to live reads; unknown values pin.
- The opt-out's retirement condition is stated on `push_gate.pinned_mode` and recorded on https://github.com/csjoshc/dotfiles/issues/1177.
- Corruption at capture refuses the hub-count leg by name for the affected tree; stale and work legs stay fail-closed as no usable record.

## Branch lock limit

- The push gate's per-(repository, branch) flock serializes judgment, one writer at a time, refusing a concurrent same-branch push at once naming its holder.
- It does not extend through the mutation: a flock cannot outlive the hook process, and git performs the ref update after the hook exits, so no hook-side primitive can hold ownership through the push itself.
- The mutation is guarded by the remote's non-fast-forward rejection, and on the merge path by the managed merge's lock, which is held through submission because that process lives to submit.
- A second push whose judgment starts after the first's but whose transport lands first is caught by the server's ref check, not by this lock.

## Staleness shape

- Staleness is whole-file plus listing sensitivity: a unit reruns when a file it read changed, or a listing it read is sensitive to the change.
- Line precision was retired 2026-12-11 (replay: 5 of 5753 selections avoided, median 0; see `lib/tests/tools/REPLAY.md`).
- Records written by older runs may carry executed-line maps; they are ignored, never trusted.
- Adopters should drop `COVERAGE_FILE`, `COVERAGE_PROCESS_START` and `VITEST_COVERAGE_FILE` and any coverage wrapper from their `test-impact.toml`; keeping them is harmless but wastes the instrumentation.

## Coupling gate

- The `coupling-against` hook checks the pushed tree against origin/main, including handoff refs.
  The managed merge checks the combined tree against its actual base.
  Both reject a production NCCD above 1 before rounding and prevent the candidate from raising the base ceilings.
- Package mode is the enforced ruler: it fails a prod, dev or shipped-internal cycle, prod or shipped-internal NCCD over its `[nccd_packages]` ceiling, and an undeclared or stale prod declaration.
- Undeclared dev edges and stale dev declarations are reported, not enforced.
- The retired folder ceilings (`max_nccd`, `[nccd_folders]`) measured textual path resemblance, not runtime loads.
- `coupling.py --against <base>` without `--budget` still reports the old CCD/NCCD measures, and `--against --budget` on a file with no folder ceilings exits 2.

## Publishing work in progress across machines

- Records live in the machine-local store and do not travel: `archive`/`restore` refuse a different host or interpreter by fingerprint, so a receiving machine recomputes them with a scoped run; a cold store on arrival is expected, not a failure.
- Work therefore publishes before it is green: push a handoff ref with `git push origin HEAD:refs/heads/wip/<slug>` whenever a session or machine stops.
- A `wip/` ref skips the test evidence and suite budget checks.
  Syntax and package checks still run.
- The exemption is push-only: `check()` is unchanged, so the managed merge still requires full passing records for the content whatever the branch is called, and a wip branch merged through the web UI bypasses the local gates exactly as any branch does.
- Push one branch at a time, as the gate already requires: under pre-commit only the first pushed ref is handed to the hooks, so a mixed push is judged on its first ref.
- On the receiving machine: fetch the wip ref, cut a worktree from it, warm the records with the scoped run for that tree, then continue; rename or push the real branch only once its evidence passes.
- The handoff itself must travel too: `.agent-local/` never leaves the checkout, so the stopping session records the wip branch, tip SHA, last check results and next command on the GitHub issue or PR (and in the notes store when linked), never only in a local file.

## What this replaces

Before `retain --auto`, bounding the store was a manual step: an operator noticed growth and ran `retain --apply` by hand (the 2026-12-14 cleanup reclaimed 7.29 GB that way, after the store had grown to hundreds of GB of slot clones). The catch-up moments now queue `retain --auto` themselves, so the manual run is the exception: for a store the owner wants cleaned beyond the limit's rules, or a dry run whose deletion set they approve.

## Commands

```sh
test-impact retain
test-impact retain --apply
```

## Editing the impact runner

Edit the chapters under `lib/tools/impact_src/` and run `python3 -B lib/tools/impact_packet.py` before staging.
This refreshes the standalone runner and its template copy together.
It checks both destinations before writing and refuses unexpected local changes.
Review both copies with the chapters and commit them together.

The merge queue checks affected parents and the prospective Git tree with its own generator.
Review generator changes separately outside the queue. Regenerating outputs cannot make two different parent generators identical.
If the queue refuses a pull, update that branch against its base and resolve the source decision there.
Inspect any conflicting generated changes before restoring the outputs to their committed versions and refreshing.
Push the updated branch through the normal checks and replan.
A scratch merge cannot repair a remote branch.
