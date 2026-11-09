# Hooks and command guards

**Summary:** Git hook installation, harness merge gate, and the cc-safety-net command guard. All are agent-facing safety layers.

## Harness hooks

Bootstrap writes agent hook registrations from `harness/managed.json`. Verification:

```sh
python3 harness/apply.py --check <hook-name>     # see if installed
python3 harness/apply.py                         # install or refresh
```

Bootstrap creates backups (`*.pre-bootstrap.<timestamp>`) before overwriting files. The hook keys that bootstrap writes map directly to entries in `harness/managed.json`.

## Merge gate

`~/dotfiles/skills/hooks/merge-gate.py` registers itself in each repository's hooks per the procedure at `skills/shared/HOOK_PRINCIPLES.md#sync-hooks`. It blocks merges while unreviewed changes exist. The `/sync hooks` command discovers, registers, and reports coverage for all harness hooks.

Install from the approved checkout after merge, not from a feature worktree. Use local disposable repositories and stubbed GitHub CLI to verify blocking behavior without contacting a real remote. Report configuration presence separately from demonstrated enforcement.

## Command guard: cc-safety-net

cc-safety-net blocks `rm -rf` on dangerous targets, `git reset --hard`, force pushes, `curl | bash` invocations, and reads of secret files. It runs in every agent (see `BOM.md#agent-status-and-hooks`).

It is static command analysis, not a sandbox. Shell globs like `cat ~/.ssh/*` or runtime-built paths bypass it.

A blocked command tells the agent why. When one blocks real work, add a rule to `utils/config/cc-safety-net/policy.json` or report upstream.

### Update and verify

```sh
npm update -g --prefix ~/.local cc-safety-net  # update guard; then run dt
python3 harness/apply.py --check               # reports DRIFT if hooks need refresh after Node move
```

Native Windows agents get neither this guard nor the merge gate. Run `wezterm/install.ps1 -AgentHooks` for notify hooks only; agents on Windows must operate inside WSL to use guards.

## Git integration summary

| Item | Owner | Config verify | Footgun doc |
|---|---|---|---|
| Pre-commit / pre-push post-merge | `git/` + `tools/push_gate.py` | `dt` output | `.agent-local/plans/cleanup-11-09-26.md#hooks-guards` |
| gh guard link, init.templateDir | `BOM.md#git-guards` + `harness/apply.py` | See above | `docs/hooks-guards.md` |
| Merge gate registrations | `skills/hooks/merge-gate.py` | `/sync hooks` report | `hooks-guards.md#merge-gate` |

---

*See also: [setup](./setup.md) · [agent status](./agent-status.md)*
