# Panel reports: pullcheck, round 1

## minimal

- Verdict: ship.
- Blocking: none.
- Preferences: none.
- Would cut: nothing. Keep T2's single rule and do not add a second way to own a file.
  No user story names shared files, and every component already has its own directory.
  The smaller scope wins until a second shared directory exists.

## boundaries

- Verdict: ship.
- Blocking: none.
- Preferences: rename `components.toml` to `owners.toml`; the file maps owners to paths.
- Would cut: any parser for shell `source` lines. It pulls shell semantics into a git-diff tool, and a second ownership rule beside prefixes is speculative.

## failure

- Verdict: change.
- Blocking: `lib/` is owned by no component, and both `zsh/setup.sh` and `nvim/setup.sh` source `lib/paths.sh`.
  T2 skips unowned paths, so a pull that changes only `lib/paths.sh` prints nothing, `xargs` re-runs nothing, and two needed re-runs are skipped.
  Nothing errors; the miss is silent. It is not irreversible: re-running setup fixes it once someone notices.
  Plan text: T2 "skip paths that match no component"; the Tier 1 assumption in the ledger.
  Change: add T4, which reads each component's `setup.sh` for `source` lines and counts a changed sourced file as a change to that component.
- Preferences: none.
- Would cut: nothing.

## seams

- Verdict: ship.
- Blocking: none.
- Preferences: none.
- Would cut: nothing.
